from datetime import datetime, timezone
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
from app.services.subscriptions import (
    add_subscription_month,
    build_subscription_response,
    calculate_subscription_expires_at,
    cancel_paid_subscription,
    cancel_subscription_row,
    change_subscription_plan as change_plan_for_user,
    create_free_subscription,
    find_active_subscription_with_plan,
    list_active_subscription_plans as list_configured_active_plans,
    list_visible_subscription_history,
    lock_user_for_subscription_management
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
        # Internal Detail: User already exists with this email.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Unable to create a user with the provided details. (f127b1)"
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
            # Internal Detail: User already exists with this email.
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Unable to create a user with the provided details. (dcc882)"
            ) from exc

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to preregister user. (21d3c7)"
        ) from exc

    db.refresh(user)
    return user

def list_users_for_admin(db: Session) -> list[FetchedUserSummaryResponse]:
    rows = (
        db.execute(
            _user_summary_statement()
            .order_by(
                Users.last_name.asc(),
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
    return list_visible_subscription_history(
        db,
        user_id=user_id
    )

def set_user_active_state(
        db: Session,
        *,
        user_id: int,
        is_active: bool,
        updated_by_user_id: int,
        now: datetime | None = None
) -> FetchedUserSummaryResponse:
    user = lock_user_for_subscription_management(db, user_id=user_id)

    changed_at = now or datetime.now(timezone.utc)
    user_changed = user.is_active != is_active

    current = find_active_subscription_with_plan(
        db,
        user_id=user.id,
        for_update=True
    )

    should_cancel_subscription = (
        not is_active
        and current is not None
    )
    should_create_free = (
        is_active
        and user.role_id == UserRoleEnum.STUDENT.database_id
        and current is None
    )

    if (
        not user_changed
        and not should_cancel_subscription
        and not should_create_free
    ):
        return get_user_for_admin(db, user_id)

    try:
        _set_audit_actor(db, updated_by_user_id)

        if should_cancel_subscription:
            current_subscription, _current_plan = current
            cancel_subscription_row(
                current_subscription,
                cancelled_at=changed_at
            )

        if user_changed:
            user.is_active = is_active
            user.updated_at = changed_at
            user.updated_by = updated_by_user_id

        if should_create_free:
            create_free_subscription(
                db,
                user_id=user.id,
                start_date=changed_at
            )

        db.commit()

    except IntegrityError as exc:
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
    user = lock_user_for_subscription_management(db, user_id=user_id)
    current_role = _user_role(user)

    if current_role is UserRoleEnum.ADMIN:
        raise _conflict("Administrator users cannot have their role changed")

    requested_role = _configured_role(db, new_role)

    current = find_active_subscription_with_plan(
        db,
        user_id=user.id,
        for_update=True
    )

    role_changed = user.role_id != requested_role.id

    # Discard a subscription when changing a user away from the Student role
    # Also repairs invalid states in which a non-Student may have a subscription
    should_cancel_subscription = (
        new_role is not UserRoleEnum.STUDENT
        and current is not None
    )

    # Active Student users must always have a Free subscription at minimum
    # Also repairs missing subscriptions when requested role is already Student
    should_create_free = (
        new_role is UserRoleEnum.STUDENT
        and user.is_active
        and current is None
    )

    if (
        not role_changed
        and not should_cancel_subscription
        and not should_create_free
    ):
        return get_user_for_admin(db, user_id)

    changed_at = now or datetime.now(timezone.utc)

    try:
        _set_audit_actor(db, updated_by_user_id)

        if should_cancel_subscription:
            current_subscription, _current_plan = current

            # Delibarately bypasses the ordinary rule that Free subscriptions are not cancellable
            cancel_subscription_row(
                current_subscription,
                cancelled_at=changed_at
            )

        if role_changed:
            user.role_id = requested_role.id
            user.updated_at = changed_at
            user.updated_by = updated_by_user_id

        if should_create_free:
            create_free_subscription(
                db,
                user_id=user.id,
                start_date=changed_at
            )

        db.commit()

    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to change user role"
        ) from exc

    return get_user_for_admin(db, user_id)

def create_subscription(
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

    start_date = now or datetime.now(timezone.utc)

    subscription = Subscriptions(
        user_id=user.id,
        plan_id=plan.id,
        status_id=(SubscriptionStatusEnum.ACTIVE.database_id),
        start_date=start_date,
        end_date=add_subscription_month(start_date),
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

def cancel_subscription(
        db: Session,
        *,
        user_id: int,
        subscription_id: int,
        cancelled_by_user_id: int,
        now: datetime | None = None
) -> FetchedSubscriptionSummaryResponse:
    return cancel_paid_subscription(
        db,
        user_id=user_id,
        subscription_id=subscription_id,
        actor_user_id=cancelled_by_user_id,
        now=now
    )

def change_subscription_plan(
        db: Session,
        *,
        user_id: int,
        new_plan_id: int,
        changed_by_user_id: int,
        now: datetime | None = None
) -> FetchedSubscriptionSummaryResponse:
    return change_plan_for_user(
        db,
        user_id=user_id,
        new_plan_id=new_plan_id,
        actor_user_id=changed_by_user_id,
        now=now
    )

def list_active_subscription_plans(db: Session) -> list[SubscriptionPlans]:
    return list_configured_active_plans(db)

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
        # Internal Detail: Found an unrecognised role ID
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to process the requested role. Please contact an administrator. (1c380e)"
        )

    return role_row

def _user_role(user: Users) -> UserRoleEnum:
    try:
        return UserRoleEnum.from_database_id(user.role_id)
    except ValueError as exc:
        raise HTTPException(
            # Internal Detail: Found an unrecognised role ID
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to process this user account. Please contact an administrator. (45bbb7)"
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
        # Internal Detail: Found an unrecognised subscription status
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to process the subscription. Please contact an administrator. (73317e)"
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
        # Internal Detail: Found an unrecognised subscription plan ID
        raise _not_found("Subscription plan not found. (60cc65)")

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
        # Internal Detail: Attempted to lock a user row for a user ID that does not exist
        raise _not_found("User not found. (d9ed82)")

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
                Subscriptions.start_date.desc(),
                Subscriptions.id.desc()
            )
            .limit(2)
            .with_for_update()
        ).all()
    )

    if len(subscriptions) > 1:
        # Internal Detail: Multiple active subscriptions found for this user
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to update this subscription. Please contact an administrator."
        )

    if not subscriptions: return None

    return subscriptions[0]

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

    active_subscriptions = (
        select(
            Subscriptions.id.label("subscription_id"),
            Subscriptions.user_id.label("subscription_user_id"),
            Subscriptions.plan_id.label("subscription_plan_id"),
            SubscriptionPlans.name.label("subscription_plan_name"),
            SubscriptionPlans.billing_interval.label("subscription_billing_interval"),
            SubscriptionPlans.interval_count.label("subscription_interval_count"),
            Subscriptions.status_id.label("subscription_status_id"),
            Subscriptions.start_date.label("subscription_start_date"),
            Subscriptions.end_date.label("subscription_end_date"),
            Subscriptions.cancelled_at.label("subscription_cancelled_at"),
            func.row_number()
            .over(
                partition_by=Subscriptions.user_id,
                order_by=(
                    Subscriptions.start_date.desc(),
                    Subscriptions.id.desc()
                )
            )
            .label("subscription_rank")
        )
        .join(
            SubscriptionPlans,
            SubscriptionPlans.id == Subscriptions.plan_id
        )
        .where(
            Subscriptions.status_id == SubscriptionStatusEnum.ACTIVE.database_id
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
            active_subscriptions.c.subscription_id,
            active_subscriptions.c.subscription_plan_id,
            active_subscriptions.c.subscription_plan_name,
            active_subscriptions.c.subscription_billing_interval,
            active_subscriptions.c.subscription_interval_count,
            active_subscriptions.c.subscription_status_id,
            active_subscriptions.c.subscription_start_date,
            active_subscriptions.c.subscription_end_date,
            active_subscriptions.c.subscription_cancelled_at
        )
        .outerjoin(
            active_subscriptions,
            and_(
                active_subscriptions.c.subscription_user_id == Users.id,
                active_subscriptions.c.subscription_rank == 1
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
        # Internal Detail: Attempted to create a summary for a user with an unrecognised role
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to load this user. Please contact an administrator. (747575)"
        ) from exc

    subscription = None

    if row["subscription_id"] is not None:
        try:
            subscription_status = SubscriptionStatusEnum.from_database_id(row["subscription_status_id"])
        except ValueError as exc:
            # Internal Detail: Attempted to create a summary for a user with an unrecognised subscription status ID
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Unable to load this subscription. Please contact an administrator. (88c2ff)"
            ) from exc

        expires_at = calculate_subscription_expires_at(
            row["subscription_start_date"],
            plan_name=row["subscription_plan_name"],
            billing_interval=row["subscription_billing_interval"],
            interval_count=row["subscription_interval_count"]
        )

        subscription = (
            FetchedSubscriptionSummaryResponse(
                id=row["subscription_id"],
                plan_id=row["subscription_plan_id"],
                plan_name=row["subscription_plan_name"],
                start_date=row["subscription_start_date"],
                expires_at=expires_at,
                end_date=row["subscription_end_date"],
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
    plan = db.scalar(
        select(SubscriptionPlans).where(
            SubscriptionPlans.id == subscription.plan_id
        )
    )

    if plan is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The subscription plan was not recognised. (5a5eff)"
        )

    return build_subscription_response(subscription, plan)
