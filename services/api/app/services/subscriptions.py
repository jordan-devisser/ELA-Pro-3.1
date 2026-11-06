from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.tables import (
    SubscriptionPlans,
    Subscriptions,
    Users
)
from app.schemas.admin_users import FetchedSubscriptionSummaryResponse
from app.schemas.me import (
    SubscriptionStatusEnum,
    UserRoleEnum
)

FREE_PLAN_NAME = "Free"

@dataclass(frozen=True)
class SubscriptionReconciliationResult:
    created_free: bool = False
    renewed_periods: int = 0
    cancelled_ineligible_subscription: bool = False

class SubscriptionConfigurationError(RuntimeError):
    pass

def calculate_subscription_expires_at(
        start_date: datetime,
        *,
        plan_name: str,
        billing_interval: str,
        interval_count: int
) -> datetime | None:
    if plan_name == FREE_PLAN_NAME:
        return None

    if start_date.tzinfo is None or start_date.utcoffset() is None:
        raise SubscriptionConfigurationError("Subscription start_date must be timezone-aware")

    if billing_interval != "month":
        raise SubscriptionConfigurationError("Unsupported subscription billing interval: " + billing_interval)

    if interval_count <= 0:
        raise SubscriptionConfigurationError("Subscription interval_count must be positive")

    start_date_utc = start_date.astimezone(timezone.utc)

    target_month_index = (start_date_utc.year * 12) + (start_date_utc.month - 1) + interval_count
    target_year, zero_based_target_month = divmod(target_month_index, 12)

    target_month = zero_based_target_month + 1
    target_day = min(start_date_utc.day, monthrange(target_year, target_month)[1])

    expires_at = datetime(
        target_year,
        target_month,
        target_day,
        tzinfo=timezone.utc
    )

    if expires_at <= start_date_utc:
        raise SubscriptionConfigurationError("Calculated subscription expiry must follow start_date")

    return expires_at

def add_subscription_month(start_date: datetime) -> datetime:
    # The same date and time one calendar month later, in UTC. A day the next month doesn't have is clamped to its
    # last day (31 Jan -> 28 Feb).
    if start_date.tzinfo is None or start_date.utcoffset() is None:
        raise SubscriptionConfigurationError("Subscription start_date must be timezone-aware")

    start_date_utc = start_date.astimezone(timezone.utc)
    target_year, zero_based_target_month = divmod((start_date_utc.year * 12) + start_date_utc.month, 12)
    target_month = zero_based_target_month + 1
    target_day = min(start_date_utc.day, monthrange(target_year, target_month)[1])

    return start_date_utc.replace(year=target_year, month=target_month, day=target_day)

def build_subscription_response(
        subscription: Subscriptions,
        plan: SubscriptionPlans
) -> FetchedSubscriptionSummaryResponse:
    try:
        subscription_status = SubscriptionStatusEnum.from_database_id(subscription.status_id)

    except ValueError as exc:
        # Internal Detail: Found unrecognised subscription status.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to load your subscription. Please contact an administrator. (9d99d5)"
        ) from exc

    expires_at = calculate_subscription_expires_at(
        subscription.start_date,
        plan_name=plan.name,
        billing_interval=plan.billing_interval,
        interval_count=plan.interval_count
    )

    return FetchedSubscriptionSummaryResponse(
        id=subscription.id,
        plan_id=subscription.plan_id,
        plan_name=plan.name,
        start_date=subscription.start_date,
        expires_at=expires_at,
        end_date=subscription.end_date,
        cancelled_at=subscription.cancelled_at,
        status_name=subscription_status
    )

def list_active_subscription_plans(
        db: Session
) -> list[SubscriptionPlans]:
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

def get_current_subscription_for_student(
        db: Session,
        *,
        student_id: int
) -> FetchedSubscriptionSummaryResponse:
    current = find_active_subscription_with_plan(
        db,
        user_id=student_id,
        for_update=False
    )

    if current is None:
        # Internal Detail: Active Student does not have a current Subscription.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to load your subscription. Please contact support. (a034b3)"
        )

    subscription, plan = current
    return build_subscription_response(subscription, plan)

def list_visible_subscription_history(
        db: Session,
        *,
        user_id: int
) -> list[FetchedSubscriptionSummaryResponse]:
    user_exists = db.scalar(
        select(Users.id).where(Users.id == user_id)
    )

    if user_exists is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    rows = db.execute(
        select(
            Subscriptions,
            SubscriptionPlans
        )
        .join(
            SubscriptionPlans,
            SubscriptionPlans.id == Subscriptions.plan_id
        )
        .where(
            Subscriptions.user_id == user_id,
            or_(
                SubscriptionPlans.name != FREE_PLAN_NAME,
                Subscriptions.status_id == SubscriptionStatusEnum.ACTIVE.database_id
            )
        )
        .order_by(
            Subscriptions.start_date.desc(),
            Subscriptions.id.desc()
        )
    ).all()

    return [
        build_subscription_response(subscription, plan)
        for subscription, plan in rows
    ]

def change_subscription_plan(
        db: Session,
        *,
        user_id: int,
        new_plan_id: int,
        actor_user_id: int,
        now: datetime | None = None
) -> FetchedSubscriptionSummaryResponse:
    user = lock_user_for_subscription_management(db, user_id=user_id)
    _require_active_student(user)

    new_plan = _configured_plan(db, plan_id=new_plan_id)

    if not new_plan.is_active:
        raise _conflict("The selected subscription plan is inactive")

    _validate_supported_plan(new_plan)

    current = find_active_subscription_with_plan(db, user_id=user.id, for_update=True)

    if current is None:
        # Internal Detail: Active Student does not have a current Subscription.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to change your subscription plan. Please contact an administrator. (21a940)"
        )

    current_subscription, _current_plan = current

    if current_subscription.plan_id == new_plan.id:
        raise _conflict("The user is already subscribed to that plan")

    changed_at = _utc_now(now)

    try:
        _set_audit_actor(db, actor_user_id)

        cancel_subscription_row(current_subscription, cancelled_at=changed_at)

        # Cease active row before inserting replacement
        db.flush()

        replacement = _create_subscription_row(
            db,
            user_id=user.id,
            plan_id=new_plan.id,
            start_date=changed_at
        )

        response = build_subscription_response(replacement, new_plan)

        db.commit()

    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to change subscription plan"
        ) from exc

    return response

def cancel_paid_subscription(
        db: Session,
        *,
        user_id: int,
        subscription_id: int,
        actor_user_id: int,
        now: datetime | None = None
) -> FetchedSubscriptionSummaryResponse:
    user = lock_user_for_subscription_management(db, user_id=user_id)
    _require_active_student(user)

    current = find_active_subscription_with_plan(db, user_id=user.id, for_update=True)

    if current is None:
        # Internal Detail: Active Student does not have a current Subscription.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to cancel your subscription. Please contact an administrator. (993751)"
        )

    current_subscription, current_plan = current

    if current_subscription.id != subscription_id:
        requested_exists = db.scalar(
            select(Subscriptions.id).where(
                Subscriptions.id == subscription_id,
                Subscriptions.user_id == user.id
            )
        )

        if requested_exists is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Subscription not found"
            )

        raise _conflict("Only the current active subscription can be cancelled")

    if current_plan.name == FREE_PLAN_NAME:
        raise _conflict("A Free subscription cannot be cancelled")

    free_plan = _configured_free_plan(db)
    cancelled_at = _utc_now(now)

    try:
        _set_audit_actor(db, actor_user_id)

        cancel_subscription_row(
            current_subscription,
            cancelled_at=cancelled_at
        )
        db.flush()

        replacement = _create_subscription_row(
            db,
            user_id=user.id,
            plan_id=free_plan.id,
            start_date=cancelled_at
        )

        response = build_subscription_response(replacement, free_plan)

        db.commit()

    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to cancel subscription"
        ) from exc

    return response

def reconcile_user_subscription(
        db: Session,
        *,
        user_id: int,
        now: datetime | None = None
) -> SubscriptionReconciliationResult:
    reconciliation_time = _utc_now(now)
    user = lock_user_for_subscription_management(db, user_id=user_id)

    current = find_active_subscription_with_plan(db, user_id=user.id, for_update=True)
    is_active_student = user.is_active and user.role_id == UserRoleEnum.STUDENT.database_id

    if not is_active_student:
        if current is None:
            return SubscriptionReconciliationResult()

        current_subscription, _current_plan = current
        cancel_subscription_row(
            current_subscription,
            cancelled_at=reconciliation_time
        )

        db.flush()

        return SubscriptionReconciliationResult(
            cancelled_ineligible_subscription=True
        )

    if current is None:
        free_plan = _configured_free_plan(db)

        _create_subscription_row(
            db,
            user_id=user.id,
            plan_id=free_plan.id,
            start_date=reconciliation_time
        )

        return SubscriptionReconciliationResult(created_free=True)

    current_subscription, current_plan = current

    if current_plan.name == FREE_PLAN_NAME:
        return SubscriptionReconciliationResult()

    _validate_supported_plan(current_plan)

    renewed_periods = 0

    while True:
        expires_at = calculate_subscription_expires_at(
            current_subscription.start_date,
            plan_name=current_plan.name,
            billing_interval=current_plan.billing_interval,
            interval_count=current_plan.interval_count
        )

        if expires_at is None:
            break

        if reconciliation_time < expires_at:
            break

        expire_subscription_row(
            current_subscription,
            expired_at=expires_at
        )

        db.flush()

        current_subscription = _create_subscription_row(
            db,
            user_id=user.id,
            plan_id=current_plan.id,
            start_date=expires_at
        )
        renewed_periods += 1

    return SubscriptionReconciliationResult(renewed_periods=renewed_periods)

def create_free_subscription(
        db: Session,
        *,
        user_id: int,
        start_date: datetime | None = None
) -> Subscriptions:
    current = find_active_subscription_with_plan(
        db,
        user_id=user_id,
        for_update=True
    )

    if current is not None:
        raise _conflict("The user already has an active subscription")

    free_plan = _configured_free_plan(db)

    return _create_subscription_row(
        db,
        user_id=user_id,
        plan_id=free_plan.id,
        start_date=_utc_now(start_date)
    )

def lock_user_for_subscription_management(
        db: Session,
        *,
        user_id: int
) -> Users:
    user = db.scalar(
        select(Users)
        .where(Users.id == user_id)
        .with_for_update()
    )

    if user is None:
        # Internal Detail: User not found for a given user ID.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found."
        )

    return user

def find_active_subscription_with_plan(
        db: Session,
        *,
        user_id: int,
        for_update: bool
) -> tuple[Subscriptions, SubscriptionPlans] | None:
    statement = (
        select(
            Subscriptions,
            SubscriptionPlans
        )
        .join(
            SubscriptionPlans,
            SubscriptionPlans.id == Subscriptions.plan_id
        )
        .where(
            Subscriptions.user_id == user_id,
            Subscriptions.status_id == SubscriptionStatusEnum.ACTIVE.database_id
        )
        .order_by(
            Subscriptions.start_date.desc(),
            Subscriptions.id.desc()
        )
        .limit(2)
    )

    if for_update:
        statement = statement.with_for_update(of=Subscriptions)

    rows = db.execute(statement).all()

    if len(rows) > 1:
        # Internal Detail: User has multiple active Subscriptions. Requires manual repair.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to load this subscription. Please contact an administrator. (bae8f0)"
        )

    if not rows:
        return None

    subscription, plan = rows[0]
    return subscription, plan

def cancel_subscription_row(
        subscription: Subscriptions,
        *,
        cancelled_at: datetime
) -> None:
    cancelled_at = _utc_now(cancelled_at)

    subscription.status_id = SubscriptionStatusEnum.CANCELLED.database_id
    subscription.cancelled_at = cancelled_at
    subscription.end_date = max(cancelled_at, subscription.start_date + timedelta(microseconds=1))

def expire_subscription_row(
        subscription: Subscriptions,
        *,
        expired_at: datetime
) -> None:
    expired_at = _utc_now(expired_at)

    if expired_at <= subscription.start_date:
        raise SubscriptionConfigurationError("Subscription expiry must follow start_date")

    subscription.status_id = SubscriptionStatusEnum.EXPIRED.database_id
    subscription.end_date = expired_at
    subscription.cancelled_at = None

def _create_subscription_row(
        db: Session,
        *,
        user_id: int,
        plan_id: int,
        start_date: datetime
) -> Subscriptions:
    start_date = _utc_now(start_date)
    
    subscription = Subscriptions(
        user_id=user_id,
        plan_id=plan_id,
        status_id=SubscriptionStatusEnum.ACTIVE.database_id,
        start_date=start_date,
        end_date=add_subscription_month(start_date),
        cancelled_at=None
    )

    db.add(subscription)
    db.flush()

    return subscription

def _configured_plan(
        db: Session,
        *,
        plan_id: int
) -> SubscriptionPlans:
    plan = db.scalar(
        select(SubscriptionPlans).where(SubscriptionPlans.id == plan_id)
    )

    if plan is None:
        # Internal Detail: Subscription plan not found for a given plan ID
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Subscription plan not found."
        )

    return plan

def _configured_free_plan(
        db: Session
) -> SubscriptionPlans:
    free_plan = db.scalar(
        select(SubscriptionPlans).where(SubscriptionPlans.name == FREE_PLAN_NAME)
    )

    if free_plan is None:
        # Internal Detail: Free subscription plan has not been configured.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Subscription changes are temporarily unavailable. Please try again later. (0cccde)"
        )

    if not free_plan.is_active:
        # Internal Detail: Free subscription plan is inactive.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Subscription changes are temporarily unavailable. Please try again later. (d549b6)"
        )

    return free_plan

def _require_active_student(user: Users) -> None:
    if user.role_id != UserRoleEnum.STUDENT.database_id:
        raise _conflict("Only Student users can hold subscriptions")

    if not user.is_active:
        raise _conflict("Inactive users may not hold subscriptions")

def _validate_supported_plan(
        plan: SubscriptionPlans
) -> None:
    if plan.name == FREE_PLAN_NAME:
        return

    if plan.billing_interval != "month":
        # Internal Detail: Selected plan uses an unsupported billing interval.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="This subscription plan is temporarily unavailable. Please select another plan. (40c082)"
        )

    if plan.interval_count <= 0:
        # Internal Detail: Selected plan has an invalid interval count.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="This subscription plan is temporarily unavailable. Please select another plan. (e09ea1)"
        )

def _set_audit_actor(
        db: Session,
        actor_user_id: int
) -> None:
    db.execute(
        text(
            "SELECT set_config('app.user_id', :actor_id, true)"
        ),
        {"actor_id": str(actor_user_id)}
    )

def _utc_now(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)

    if value.tzinfo is None or value.utcoffset() is None:
        raise SubscriptionConfigurationError("Subscription timestamps must be timezone-aware")

    return value.astimezone(timezone.utc)

def _conflict(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=detail
    )
