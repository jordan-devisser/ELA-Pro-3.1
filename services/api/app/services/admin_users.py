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

    role = _configured_role(db, request.role)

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
        _set_audit_actor(db, created_by_user_id)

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

def list_users_for_admin(db: Session) -> list[FetchedUserSummaryResponse]:
    rows = (
        db.execute(
            _user_summary_statement()
            .order_by(
                Users.las_name.asc(),
                Users.first_name.asc(),
                Users.id.asc()
            )
        )
        .mappings()
        .all()
    )

    return [
        _user_summary_from_row(row)
        for row in rows
    ]

def get_user_for_admin(db: Session, user_id: int) -> FetchedUserSummaryResponse:
    row = (
        db.execute(
            _user_summary_statement(user_id=user_id)
        )
        .mappings()
        .one_or_none()
    )

    if row is None:
        # TODO: Log this event? Attempted to get summary for a user, but ID does not exist
        raise _not_found("User not found")

    return _user_summary_from_row(row)

def list_user_subscriptions_for_admin(db: Session, user_id: int) -> list[FetchedSubscriptionSummaryResponse]:
    user_exists = db.scalar(
        select(Users.id).where(Users.id == user_id)
    )

    if user_exists is None:
        raise _not_found("User not found")

    rows = db.execute(
        select(
            Subscriptions,
            SubscriptionPlans.name.label("plan_name")
        )
        .join(
            SubscriptionPlans,
            SubscriptionPlans.id == Subscriptions.plan_id
        )
        .where(Subscriptions.user_id == user_id)
        .order_by(
            Subscriptions.started_at.desc(),
            Subscriptions.id.desc()
        )
    ).all()

    responses = []

    for subscription, plan_name in rows:
        try:
            subscription_status = SubscriptionStatusEnum.from_database_id(subscription.status_id)
        except ValueError as exc:
            # TODO: Tried to summarise a subscription with an unrecognised status
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="The subscription has an unrecognised status"
            ) from exc

        responses.append(
            FetchedSubscriptionSummaryResponse(
                id=subscription.id,
                plan_id=subscription.plan_id,
                plan_name=plan_name,
                started_at=subscription.started_at,
                ended_at=subscription.ended_at,
                cancelled_at=subscription.cancelled_at,
                status_name=subscription_status
            )
        )

    return responses

def set_user_active_state(
        db: Session,
        *,
        user_id: int,
        is_active: bool,
        updated_by_user_id: int,
        now: datetime | None = None
) -> FetchedUserSummaryResponse:
    user = _lock_user_for_management(db, user_id)

    changed_at = now or datetime.now(timezone.utc)
    user_changed = user.is_active != is_active
    subscription_changed = False

    if not is_active:
        # The user account is being set to inactive, and an active subscription will be cancelled if one exists.
        # First, confirm that active / cancelled statuses exist in the DB.
        _configured_subscription_status(db, SubscriptionStatusEnum.ACTIVE)
        _configured_subscription_status(db, SubscriptionStatusEnum.CANCELLED)

        active_subscription = _find_active_subscription(db, user_id=user.id)

        if active_subscription is not None:
            _cancel_subscription_row(active_subscription, cancelled_at=changed_at)
            subscription_changed = True

    if user_changed:
        user.is_active = is_active
        user.updated_at = changed_at
        user.updated_by = updated_by_user_id

    if not user_changed and not subscription_changed:
        return get_user_for_admin(db, user_id)

    try:
        _set_audit_actor(db, updated_by_user_id)
        db.commit()

    except IntegrityError as exc:
        # TODO: Log this event: integrity error when attempting to activate / deactivate a user account
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to update user active state"
        ) from exc

    return get_user_for_admin(db, user_id)

def change_user_role(
        db: Session,
        *,
        user_id: int,
        new_role: UserRoleEnum,
        updated_by_user_id: int,
        now: datetime | None = None
) -> FetchedUserSummaryResponse:
    user = _lock_user_for_management(db, user_id)
    current_role = _user_role(user)

    if current_role is UserRoleEnum.ADMIN:
        raise _conflict("Administrator users cannot have their role changed")

    requested_role = _configured_role(db, new_role)

    if user.role_id == requested_role.id:
        return get_user_for_admin(db, user_id)

    if new_role is not UserRoleEnum.STUDENT:
        _configured_subscription_status(db, SubscriptionStatusEnum.ACTIVE)

        active_subscription = _find_active_subscription(db, user_id=user.id)

        if active_subscription is not None:
            raise _conflict("Cancel the user's active subscription before modifying their role")

    changed_at = now or datetime.now(timezone.utc)

    user.role_id = requested_role.id
    user.updated_at = changed_at
    user.updated_by = updated_by_user_id

    try:
        _set_audit_actor(db, updated_by_user_id)
        db.commit()

    except IntegrityError as exc:
        # TODO: Log this event - integrity error while attempting to change a user's role
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to change user role"
        ) from exc

    return get_user_for_admin(db, user_id)

def create_subscription_for_user(
        db: Session,
        *,
        user_id: int,
        plan_id: int,
        created_by_user_id: int,
        now: datetime | None = None
) -> FetchedSubscriptionSummaryResponse:
    user = _lock_user_for_management(db, user_id)

    if _user_role(user) is not UserRoleEnum.STUDENT:
        raise _conflict("Only Student users can hold subscriptions")

    if not user.is_active:
        raise _conflict("Inactive users may not hold subscriptions")

    plan = _configured_plan(db, plan_id)

    if not plan.is_active:
        raise _conflict("This subscription plan is inactive")

    _configured_subscription_status(db, SubscriptionStatusEnum.ACTIVE)

    existing_subscription = _find_active_subscription(db, user_id=user.id)

    if existing_subscription is not None:
        raise _conflict("The user already has an active subscription")

    subscription = Subscriptions(
        user_id=user.id,
        plan_id=plan.id,
        status_id=(SubscriptionStatusEnum.ACTIVE.database_id),
        started_at=now or datetime.now(timezone.utc),
        ended_at=None,
        cancelled_at=None
    )

    try:
        _set_audit_actor(db, created_by_user_id)

        db.add(subscription)
        db.commit()

    except IntegrityError as exc:
        # TODO: Log this event, integrity error while trying to create a new subscription"
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to create subscription"
        ) from exc

    return _subscription_response(db, subscription)

def cancel_user_subscription(
        db: Session,
        *,
        user_id: int,
        subscription_id: int,
        cancelled_by_user_id: int,
        now: datetime | None = None
) -> FetchedSubscriptionSummaryResponse:
    _lock_user_for_management(db, user_id)

    subscription = db.scalar(
        select(Subscriptions)
        .where(
            Subscriptions.id == subscription_id,
            Subscriptions.user_id == user_id
        )
        .with_for_update()
    )

    if subscription is None:
        raise _not_found("Subscription not found")

    _configured_subscription_status(db, SubscriptionStatusEnum.ACTIVE)
    _configured_subscription_status(db, SubscriptionStatusEnum.CANCELLED)

    if subscription.status_id == SubscriptionStatusEnum.CANCELLED.database_id:
        return _subscription_response(db, subscription)

    if subscription.status_id == SubscriptionStatusEnum.ACTIVE.database_id:
        raise _conflict("Only an active subscription can be force-cancelled")

    _cancel_subscription_row(subscription, cancelled_at=now or datetime.now(timezone.utc))

    try:
        _set_audit_actor(db, cancelled_by_user_id)
        db.commit()

    except IntegrityError as exc:
        # TODO: Log this event - integrity error while attempting to force-cancel a subscription
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to cancel subscription"
        ) from exc

    return _subscription_response(db, subscription)

def change_subscription_plan(
        db: Session,
        *,
        user_id: int,
        new_plan_id: int,
        changed_by_user_id: int,
        now: datetime | None = None
) -> FetchedSubscriptionSummaryResponse:
    user = _lock_user_for_management(db, user_id)

    if _user_role(user) is not UserRoleEnum.STUDENT:
        raise _conflict("Only Student users can hold subscriptions")

    if not user.is_active:
        raise _conflict("Only active users can hold subscriptions")

    new_plan = _configured_plan(db, new_plan_id)

    if not new_plan.is_active:
        raise _conflict("The selected subscription plan is inactive")

    _configured_subscription_status(db, SubscriptionStatusEnum.ACTIVE)
    _configured_subscription_status(db, SubscriptionStatusEnum.CANCELLED)

    current_subscription = _find_active_subscription(db, user_id=user.id)

    if current_subscription is None:
        raise _conflict("The user does not have an active subscription to be modified")

    if current_subscription.plan_id == new_plan.id:
        raise _conflict("The user is already subscribed to that plan")

    changed_at = now or datetime.now(timezone.utc)

    try:
        _set_audit_actor(db, changed_by_user_id)

        _cancel_subscription_row(current_subscription, cancelled_at=changed_at)

        # Critical: the cancellation must be flushed before inserting the replacement
        db.flush()

        replacement = Subscriptions(
            user_id=user.id,
            plan_id=new_plan.id,
            status_id=SubscriptionStatusEnum.ACTIVE.database_id,
            started_at=changed_at,
            ended_at=None,
            cancelled_at=None
        )

        db.add(replacement)
        db.commit()

    except IntegrityError as exc:
        # TODO: Log this event - integrity error while attempting to atomically cancel a user's subscription and create a new one
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to change subscription plan"
        ) from exc

    return _subscription_response(db, replacement)

def list_active_subscription_plans(db: Session) -> list[SubscriptionPlans]:
    return list(
        db.scalars(
            select(SubscriptionPlans)
            .where(SubscriptionPlans.is_active.is_(True))
            .order_by(
                SubscriptionPlans.price.asc(),
                SubscriptionPlans.id.asc()
            )
        ).all()
    )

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
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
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

def _user_summary_statement(
        *,
        user_id: int | None = None
):
    entra_identity_exists = (
        select(UserIdentities.id)
        .where(
            UserIdentities.user_id == Users.id,
            UserIdentities.provider == MICROSOFT_IDENTITY_PROVIDER
        )
        .exists()
    )

    latest_subscriptions = (
        select(
            Subscriptions.id.label("subscription_id"),
            Subscriptions.user_id.label("subscription_user_id"),
            Subscriptions.plan_id.label("subscription_plan_id"),
            SubscriptionPlans.name.label("subscription_plan_name"),
            Subscriptions.status_id.label("subscription_status_id"),
            Subscriptions.started_at.label("subscription_started_at"),
            Subscriptions.ended_at.label("subscription_ended_at"),
            Subscriptions.cancelled_at.label("subscription_cancelled_at"),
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
            SubscriptionPlans,
            SubscriptionPlans.id == Subscriptions.plan_id
        )
        .subquery()
    )

    statement = (
        select(
            Users.id,
            Users.email,
            Users.first_name,
            Users.last_name,
            Users.role_id,
            Users.is_active,
            entra_identity_exists.label("entra_identity_linked"),
            Users.created_at,
            Users.updated_at,
            latest_subscriptions.c.subscription_id,
            latest_subscriptions.c.subscription_plan_id,
            latest_subscriptions.c.subscription_plan_name,
            latest_subscriptions.c.subscription_status_id,
            latest_subscriptions.c.subscription_started_at,
            latest_subscriptions.c.subscription_ended_at,
            latest_subscriptions.c.subscription_cancelled_at
        )
        .outerjoin(
            latest_subscriptions,
            and_(
                latest_subscriptions.c.subscription_user_id == Users.id,
                latest_subscriptions.c.subscription_rank == 1
            )
        )
    )

    if user_id is not None:
        statement = statement.where(Users.id == user_id)

    return statement

def _user_summary_from_row(row: Mapping[str, Any]) -> FetchedUserSummaryResponse:
    try:
        role = UserRoleEnum.from_database_id(row["role_id"])
    except ValueError as exc:
        # TODO: Log this event? Attempted to summarise a user with an unrecognised role
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="A user has an unsupported role configuration"
        ) from exc

    subscription = None

    if row["subscription_id"] is not None:
        try:
            subscription_status = SubscriptionStatusEnum.from_database_id(row["subscription_status_id"])
        except ValueError as exc:
            # TODO: Log this event? Attempted to summarise a user with an unrecognised subscription status id
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="A subscription has an unrecognised status ID"
            ) from exc

        subscription = (
            FetchedSubscriptionSummaryResponse(
                id=row["subscription_id"],
                plan_id=row["subscription_plan_id"],
                plan_name=row["subscription_plan_name"],
                started_at=row["subscription_started_at"],
                ended_at=row["subscription_ended_at"],
                cancelled_at=row["subscription_cancelled_at"],
                status_name=subscription_status
            )
        )

    return FetchedUserSummaryResponse(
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

def _subscription_response(
        db: Session,
        subscription: Subscriptions
) -> FetchedSubscriptionSummaryResponse:
    plan_name = db.scalar(
        select(SubscriptionPlans.name).where(
            SubscriptionPlans.id == subscription.plan_id
        )
    )

    if plan_name is None:
        # TODO: Log this event, a subscription could not be found for a given plan_id
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The subscription plan was not recognised"
        )

    try:
        subscription_status = SubscriptionStatusEnum.from_database_id(subscription.status_id)
    except ValueError as exc:
        # TODO: Log this event, did not recognise the status of a subscription
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The subscription status was not recognised"
        ) from exc

    return FetchedSubscriptionSummaryResponse(
        id=subscription.id,
        plan_id=subscription.plan_id,
        plan_name=plan_name,
        started_at=subscription.started_at,
        ended_at=subscription.ended_at,
        cancelled_at=subscription.cancelled_at,
        status_name=subscription_status
    )