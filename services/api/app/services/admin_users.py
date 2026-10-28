from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

from fastapi import HTTPException, status
from sqlalchemy import and_, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.tables import (
    SubscriptionPlans,
    SubscriptionStatuses,
    Subscriptions,
    UserIdentities,
    UserRoles,
    Users
)
from app.schemas.admin_users import (
    FetchedSubscriptionSummaryResponse,
    FetchedUserSummaryResponse,
    PreregisterUserRequest,
)
from app.schemas.me import (
    SubscriptionStatusEnum,
    UserRoleEnum
)

MICROSOFT_IDENTITY_PROVIDER = "microsoft"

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

def _not_found(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=detail
    )

def _conflict(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=detail
    )

def _set_audit_actor(db: Session, actor_user_id: int) -> None:
    db.execute(
        text(
            "SELECT set_config('app.user_id', :actor_id, true)"
        ),
        {"actor_id": str(actor_user_id)}
    )

def _configured_role(db: Session, role: UserRoleEnum) -> UserRoles:
    role_row = db.scalar(
        select(UserRoles).where(UserRoles.id == role.database_id)
    )

    if role_row is None:
        # TODO: Log this event, an unrecognised role ID was found
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database role ID not configured: " + str(role.database_id)
        )

    return role_row

def _user_role(user: Users) -> UserRoleEnum:
    try:
        return UserRoleEnum.from_database_id(user.role_id)
    except ValueError as exc:
        raise HTTPException(
            # TODO: Log this event, the backend has not configured this role
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The user has an unsupported role configuration"
        ) from exc

def _configured_subscription_status(
        db: Session,
        subscription_status: SubscriptionStatusEnum
) -> SubscriptionStatuses:
    status_row = db.scalar(
        select(SubscriptionStatuses).where(
            SubscriptionStatuses.id == subscription_status.database_id
        )
    )

    if status_row is None:
        # TODO: Log this event, an unrecognised subscription status was found
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database subscription status ID is not configured: " + str(subscription_status.database_id)
        )

    return status_row

def _configured_plan(
        db: Session,
        plan_id: int
) -> SubscriptionPlans:
    plan = db.scalar(
        select(SubscriptionPlans).where(
            SubscriptionPlans.id == plan_id
        )
    )

    if plan is None:
        # TODO: Log this event, an unknown subscription plan ID was encountered
        raise _not_found("Subscription plan not found with ID: " + str(plan_id))

    return plan

def _lock_user_for_management(
        db: Session,
        user_id: int
) -> Users:
    # All code paths that create, cancel, expire, replace etc. a subscription must lock the owning user row first
    user = db.scalar(
        select(Users).where(Users.id == user_id).with_for_update()
    )

    if user is None:
        # TODO: Log this event? Attempted to lock a user row for a user ID that does not exist
        raise _not_found("User not found with id: " + str(user_id))

    return user

def _find_active_subscription(
        db: Session,
        *,
        user_id: int
) -> Subscriptions | None:
    subscriptions = list(
        db.scalars(
            select(Subscriptions)
            .where(
                Subscriptions.user_id == user_id,
                Subscriptions.status_id == SubscriptionStatusEnum.ACTIVE.database_id
            )
            .order_by(
                Subscriptions.started_at.desc(),
                Subscriptions.id.desc()
            )
            .limit(2)
            .with_for_update()
        ).all()
    )

    if len(subscriptions) > 1:
        # TODO: Critical! Log this event: multiple active subs found for a user
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR
            detail="The user has multiple active subscriptions. Requires manual repair"
        )

    if not subscriptions: return None

    return subscriptions[0]

def _cancel_subscription_row(
        subscription: Subscriptions,
        *,
        cancelled_at: datetime
) -> None:
    subscription_status_id = SubscriptionStatusEnum.CANCELLED.database_id
    subscription.cancelled_at = cancelled_at

    # Ensure that ended_at > started_at per DB constraint
    subscription.ended_at = max(cancelled_at, subscription.started_at + timedelta(microseconds=1))