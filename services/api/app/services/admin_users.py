from dataclasses import dataclass
from datetime import datetime

from fastapi import HTTPException, status
from sqlalchemy import and_, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.tables import (
    SubscriptionStatuses,
    Subscriptions,
    UserIdentities,
    UserRoles,
    Users
)
from app.schemas.admin_users import (
    PreregisterUserRequest,
    PrivilegedUserRole,
    FetchedUserRole
)

ROLE_DATABASE_IDS = {
    PrivilegedUserRole.TEACHER: 2,
    PrivilegedUserRole.ADMIN: 3
}

ROLE_SLUGS_BY_DATABASE_NAME = {
    "Student": FetchedUserRole.STUDENT,
    "Teacher": FetchedUserRole.TEACHER,
    "Administrator": FetchedUserRole.ADMIN
}

MICROSOFT_IDENTITY_PROVIDER = "microsoft"

@dataclass(frozen=True)
class FetchedSubscriptionSummary:
    started_at: datetime
    ended_at: datetime | None
    cancelled_at: datetime | None
    status_name: str

@dataclass(frozen=True)
class FetchedUserSummary:
    id: int
    email: str
    first_name: str
    last_name: str
    role_id: int
    role: FetchedUserRole
    is_active: bool
    entra_identity_linked: bool
    created_at: datetime
    updated_at: datetime
    subscription: FetchedSubscriptionSummary | None

def preregister_user (
        db: Session,
        request: PreregisterUserRequest,
        created_by_user_id: int
) -> Users:
    email = str(request.email).strip().lower()

    existing_user_id = db.scalar(
        select(Users.id).where(Users.email == email)
    )

    if existing_user_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email already exists"
        )

    database_role_id = ROLE_DATABASE_IDS[request.role]
    role = db.scalar(
        select(UserRoles).where(UserRoles.id == database_role_id)
    )

    if role is None:
        # TODO: Log this event, an attempt was made to create a user with an unknown role id
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database role ID " + str(database_role_id) + " is not configured"
        )

    user = Users(
        email=email,
        first_name=request.first_name,
        last_name=request.last_name,
        role_id=role.id,
        is_active=True,
        created_by=created_by_user_id,
        updated_by=created_by_user_id
    )

    try:
        # Supply creating admin user id for the audit trigger on the users table
        db.execute(
            text("SELECT set_config('app.user_id', :actor_id, true)"),
            {"actor_id": str(created_by_user_id)}
        )

        db.add(user)
        db.commit()

    except IntegrityError as exc:
        db.rollback()

        constraint_name = getattr(
            getattr(exc.orig, "diag", None),
            "constraint_name",
            None
        )

        if constraint_name == "users_email_key":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A user with this email already exists"
            ) from exc

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to preregister user"
        ) from exc

    db.refresh(user)
    return user

def list_users_for_admin(db: Session) -> list[FetchedUserSummary]:
    entra_identity_exists = (
        select(UserIdentities.id)
        .where(
            UserIdentities.user_id == Users.id,
            UserIdentities.provider == MICROSOFT_IDENTITY_PROVIDER
        ).exists()
    )

    latest_subscriptions = (
        select(
            Subscriptions.user_id.label("subscription_user_id"),
            Subscriptions.started_at.label("subscription_started_at"),
            Subscriptions.ended_at.label("subscription_ended_at"),
            Subscriptions.cancelled_at.label("subscription_cancelled_at"),
            SubscriptionStatuses.name.label("subscription_status_name"),
            func.row_number()
            .over(
                partition_by=Subscriptions.user_id,
                order_by=(
                    Subscriptions.started_at.desc(),
                    Subscriptions.id.desc()
                )
            )
            .label("subscription_rank")
        )
        .join(
            SubscriptionStatuses,
            SubscriptionStatuses.id == Subscriptions.status_id
        )
        .subquery()
    )

    rows = (
        db.execute(
            select(
                Users.id,
                Users.email,
                Users.first_name,
                Users.last_name,
                Users.role_id,
                UserRoles.name.label("role_name"),
                Users.is_active,
                entra_identity_exists.label("entra_identity_linked"),
                Users.created_at,
                Users.updated_at,
                latest_subscriptions.c.subscription_started_at,
                latest_subscriptions.c.subscription_ended_at,
                latest_subscriptions.c.subscription_cancelled_at,
                latest_subscriptions.c.subscription_status_name
            )
            .join(UserRoles, UserRoles.id == Users.role_id)
            .outerjoin(
                latest_subscriptions,
                and_(
                    latest_subscriptions.c.subscription_user_id == Users.id,
                    latest_subscriptions.c.subscription_rank == 1
                )
            )
            .order_by(
                Users.last_name.asc(),
                Users.first_name.asc(),
                Users.id.asc()
            )
        )
        .mappings()
        .all()
    )

    users: list[FetchedUserSummary] = []

    for row in rows:
        role = ROLE_SLUGS_BY_DATABASE_NAME.get(row["role_name"])

        if role is None:
            # TODO: Log this event - a new role has been added but not yet implemented here
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="A user has an unsupported role configuration"
            )

        subscription = None

        if (
            role is FetchedUserRole.STUDENT
            and row["subscription_started_at"] is not None
        ):
            subscription = FetchedSubscriptionSummary(
                started_at=row["subscription_started_at"],
                ended_at=row["subscription_ended_at"],
                cancelled_at=row["subscription_cancelled_at"],
                status_name=row["subscription_status_name"]
            )

        users.append(
            FetchedUserSummary(
                id=row["id"],
                email=row["email"],
                first_name=row["first_name"],
                last_name=row["last_name"],
                role_id=row["role_id"],
                role=role,
                is_active=row["is_active"],
                entra_identity_linked=row["entra_identity_linked"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                subscription=subscription
            )
        )

    return users