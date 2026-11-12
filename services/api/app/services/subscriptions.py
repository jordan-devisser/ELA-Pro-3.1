from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import as_system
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

# Each subscriptions row is one billing term: a month for monthly plans (and Free), a year for annual plans.
# - Moving up a tier (Free < Standard < Premium) starts a new term straight away. Any other change waits for the end
#   of the term: the term's scheduled_plan_id is the plan the next term starts on.
# - Cancelling sets cancelled_at and the term runs to its end_date. The next term is on Free.
# - Quotas are monthly whatever the term length, counted in months from the term's start_date.
# - The renewal worker starts the next term when one ends, but it runs every 30 seconds at best and can be down for
#   longer. Until it runs, the ended term is still Active. So anything that needs the term that applies now calls
#   find_current_term(), which first does the worker's job for this user (logged as the system, like the worker).
MONTHS_PER_BILLING_INTERVAL = {"month": 1, "year": 12}

@dataclass(frozen=True)
class SubscriptionReconciliationResult:
    created_free: bool = False
    renewed_periods: int = 0
    cancelled_ineligible_subscription: bool = False

class SubscriptionConfigurationError(RuntimeError):
    pass

def add_months(start_date: datetime, months: int) -> datetime:
    # The same date and time a number of calendar months later, in UTC. A day the target month doesn't have is clamped
    # to its last day (31 Jan + 1 month -> 28 Feb).
    if start_date.tzinfo is None or start_date.utcoffset() is None:
        raise SubscriptionConfigurationError("Subscription start_date must be timezone-aware")

    start_date_utc = start_date.astimezone(timezone.utc)
    target_year, zero_based_target_month = divmod((start_date_utc.year * 12) + (start_date_utc.month - 1) + months, 12)
    target_month = zero_based_target_month + 1
    target_day = min(start_date_utc.day, monthrange(target_year, target_month)[1])

    return start_date_utc.replace(year=target_year, month=target_month, day=target_day)

def term_months(plan: SubscriptionPlans) -> int:
    months_per_interval = MONTHS_PER_BILLING_INTERVAL.get(plan.billing_interval)

    if months_per_interval is None:
        raise SubscriptionConfigurationError("Unsupported subscription billing interval: " + plan.billing_interval)

    if plan.interval_count <= 0:
        raise SubscriptionConfigurationError("Subscription interval_count must be positive")

    return months_per_interval * plan.interval_count

def calculate_term_end(start_date: datetime, plan: SubscriptionPlans) -> datetime:
    return add_months(start_date, term_months(plan))

def subscription_expires_at(plan_name: str, end_date: datetime) -> datetime | None:
    # Free never expires: it renews until the student moves to a paid plan
    return None if plan_name == FREE_PLAN_NAME else end_date

def is_pending_cancellation(subscription: Subscriptions) -> bool:
    return (
        subscription.status_id == SubscriptionStatusEnum.ACTIVE.database_id
        and subscription.cancelled_at is not None
    )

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

    return FetchedSubscriptionSummaryResponse(
        id=subscription.id,
        plan_id=subscription.plan_id,
        plan_name=plan.name,
        start_date=subscription.start_date,
        expires_at=subscription_expires_at(plan.name, subscription.end_date),
        end_date=subscription.end_date,
        cancelled_at=subscription.cancelled_at,
        cancels_at_period_end=is_pending_cancellation(subscription),
        scheduled_plan_id=subscription.scheduled_plan_id,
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
        student_id: int,
        now: datetime | None = None
) -> FetchedSubscriptionSummaryResponse:
    catch_up_ended_term(db, user_id=student_id, now=now)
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

    catch_up_ended_term(db, user_id=user_id)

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
        now: datetime | None = None
) -> FetchedSubscriptionSummaryResponse:
    user = lock_user_for_subscription_management(db, user_id=user_id)
    _require_active_student(user)

    new_plan = _configured_plan(db, plan_id=new_plan_id)

    if not new_plan.is_active:
        raise _conflict("The selected subscription plan is inactive")

    _validate_supported_plan(new_plan)

    changed_at = _utc_now(now)
    current = find_current_term(db, user_id=user.id, now=changed_at)

    if current is None:
        # Internal Detail: Active Student does not have a current Subscription.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to change your subscription plan. Please contact an administrator. (21a940)"
        )

    current_subscription, current_plan = current

    if current_subscription.plan_id == new_plan.id:
        raise _conflict("The user is already subscribed to that plan")

    try:
        if new_plan.name == FREE_PLAN_NAME:
            # Moving to Free is the same as cancelling: the term runs to its end, then Free starts
            _request_cancellation(current_subscription, cancelled_at=changed_at)
            response = build_subscription_response(current_subscription, current_plan)

        elif _is_upgrade(current_plan, new_plan):
            cancel_subscription_row(current_subscription, cancelled_at=changed_at)

            # Cease active row before inserting replacement
            db.flush()

            replacement = start_subscription_term(
                db,
                user_id=user.id,
                plan=new_plan,
                start_date=changed_at
            )
            response = build_subscription_response(replacement, new_plan)

        else:
            # Waits for the end of the term. Replaces any earlier scheduled change or cancellation.
            current_subscription.scheduled_plan_id = new_plan.id
            current_subscription.cancelled_at = None
            db.flush()
            response = build_subscription_response(current_subscription, current_plan)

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
        now: datetime | None = None
) -> FetchedSubscriptionSummaryResponse:
    cancelled_at = _utc_now(now)
    user = lock_user_for_subscription_management(db, user_id=user_id)
    _require_active_student(user)

    current_subscription, current_plan = _current_subscription_matching(
        db,
        user=user,
        subscription_id=subscription_id,
        now=cancelled_at,
        action="cancelled",
        missing_error_code="993751"
    )

    if current_plan.name == FREE_PLAN_NAME:
        raise _conflict("A Free subscription cannot be cancelled")

    if is_pending_cancellation(current_subscription):
        raise _conflict("This subscription is already cancelled and ends at the end of its term")

    try:
        _request_cancellation(current_subscription, cancelled_at=cancelled_at)
        db.flush()

        response = build_subscription_response(current_subscription, current_plan)

        db.commit()

    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to cancel subscription"
        ) from exc

    return response

def resume_subscription(
        db: Session,
        *,
        user_id: int,
        subscription_id: int,
        now: datetime | None = None
) -> FetchedSubscriptionSummaryResponse:
    # Undoes a cancellation or a scheduled plan change, so the term renews on the same plan
    resumed_at = _utc_now(now)
    user = lock_user_for_subscription_management(db, user_id=user_id)
    _require_active_student(user)

    current_subscription, current_plan = _current_subscription_matching(
        db,
        user=user,
        subscription_id=subscription_id,
        now=resumed_at,
        action="resumed",
        missing_error_code="5c1e07"
    )

    if current_subscription.cancelled_at is None and current_subscription.scheduled_plan_id is None:
        raise _conflict("This subscription has no cancellation or plan change to undo")

    try:
        current_subscription.cancelled_at = None
        current_subscription.scheduled_plan_id = None
        db.flush()

        response = build_subscription_response(current_subscription, current_plan)

        db.commit()

    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to resume subscription"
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

        start_subscription_term(
            db,
            user_id=user.id,
            plan=free_plan,
            start_date=reconciliation_time
        )

        return SubscriptionReconciliationResult(created_free=True)

    current_subscription, current_plan = current
    _subscription, _plan, renewed_periods = _roll_over_ended_terms(
        db,
        subscription=current_subscription,
        plan=current_plan,
        now=reconciliation_time
    )

    return SubscriptionReconciliationResult(renewed_periods=renewed_periods)

def find_current_term(
        db: Session,
        *,
        user_id: int,
        now: datetime
) -> tuple[Subscriptions, SubscriptionPlans] | None:
    # The user's active term with start_date <= now < end_date, rolling over any terms that have ended first (in case the
    # renewal worker hasn't run yet). The caller must hold lock_user_for_subscription_management, and should only call
    # this for an active Student: anyone else's subscription is ended by the worker, not renewed.
    current = find_active_subscription_with_plan(db, user_id=user_id, for_update=True)

    if current is None:
        return None

    subscription, plan = current
    subscription, plan, _renewed_periods = _roll_over_ended_terms(db, subscription=subscription, plan=plan, now=now)

    return subscription, plan

def catch_up_ended_term(
        db: Session,
        *,
        user_id: int,
        now: datetime | None = None
) -> None:
    # For reads: makes sure the user's active row is the term that applies now, so a page never shows a term that has
    # already ended (or its id, which cancel and resume would then reject). Only writes, and commits, when a term has ended
    # and the renewal worker hasn't caught up yet.
    now = _utc_now(now)
    current = find_active_subscription_with_plan(db, user_id=user_id, for_update=False)

    if current is None or now < current[0].end_date:
        return

    user = lock_user_for_subscription_management(db, user_id=user_id)

    if user.is_active and user.role_id == UserRoleEnum.STUDENT.database_id:
        find_current_term(db, user_id=user.id, now=now)

    db.commit()

def _roll_over_ended_terms(
        db: Session,
        *,
        subscription: Subscriptions,
        plan: SubscriptionPlans,
        now: datetime
) -> tuple[Subscriptions, SubscriptionPlans, int]:
    # When a term ends, the next one starts exactly where it ended: on Free if the term was cancelled, on the scheduled
    # plan if a change is waiting, otherwise on the same plan. Catches up on every missed term if the worker hasn't run
    # for a while. Logged as the system: it's the renewal, not whatever the user was doing when it happened.
    _validate_supported_plan(plan)

    if now < subscription.end_date:
        return subscription, plan, 0

    renewed_periods = 0

    with as_system(db):
        while now >= subscription.end_date:
            renewal_start = subscription.end_date
            next_plan = _next_term_plan(db, subscription, plan)

            end_subscription_term(subscription)

            db.flush()

            subscription = start_subscription_term(
                db,
                user_id=subscription.user_id,
                plan=next_plan,
                start_date=renewal_start
            )
            plan = next_plan
            renewed_periods += 1

    return subscription, plan, renewed_periods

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

    return start_subscription_term(
        db,
        user_id=user_id,
        plan=free_plan,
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
        # populate_existing: the locked row may have changed since this session last loaded it
        statement = statement.with_for_update(of=Subscriptions).execution_options(populate_existing=True)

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

    if cancelled_at >= subscription.end_date:
        # The term had already run its course; the renewal worker just hadn't closed it yet. End it where it ended,
        # rather than stretching it to now.
        end_subscription_term(subscription)
        return

    subscription.status_id = SubscriptionStatusEnum.CANCELLED.database_id
    subscription.cancelled_at = cancelled_at
    subscription.end_date = max(cancelled_at, subscription.start_date + timedelta(microseconds=1))

def end_subscription_term(subscription: Subscriptions) -> None:
    # The term ran to its end_date: Cancelled if the student cancelled it, otherwise Expired
    if subscription.cancelled_at is not None:
        subscription.status_id = SubscriptionStatusEnum.CANCELLED.database_id
    else:
        subscription.status_id = SubscriptionStatusEnum.EXPIRED.database_id

def start_subscription_term(
        db: Session,
        *,
        user_id: int,
        plan: SubscriptionPlans,
        start_date: datetime
) -> Subscriptions:
    start_date = _utc_now(start_date)

    subscription = Subscriptions(
        user_id=user_id,
        plan_id=plan.id,
        status_id=SubscriptionStatusEnum.ACTIVE.database_id,
        start_date=start_date,
        end_date=calculate_term_end(start_date, plan),
        cancelled_at=None
    )

    db.add(subscription)
    db.flush()

    return subscription

def _request_cancellation(subscription: Subscriptions, *, cancelled_at: datetime) -> None:
    # The term keeps running to its end_date; the renewal worker then moves the student to Free
    subscription.cancelled_at = _utc_now(cancelled_at)
    subscription.scheduled_plan_id = None

def _is_upgrade(current_plan: SubscriptionPlans, new_plan: SubscriptionPlans) -> bool:
    # An upgrade is a higher tier on a term at least as long. An annual Standard subscriber can move straight to annual
    # Premium, but monthly Premium has to wait for the year to end.
    return new_plan.tier > current_plan.tier and term_months(new_plan) >= term_months(current_plan)

def _next_term_plan(
        db: Session,
        subscription: Subscriptions,
        plan: SubscriptionPlans
) -> SubscriptionPlans:
    if subscription.cancelled_at is not None:
        return _configured_free_plan(db)

    if subscription.scheduled_plan_id is not None:
        scheduled_plan = db.get(SubscriptionPlans, subscription.scheduled_plan_id)

        if scheduled_plan is None:
            raise SubscriptionConfigurationError(
                "Scheduled subscription plan not found: " + str(subscription.scheduled_plan_id)
            )

        _validate_supported_plan(scheduled_plan)
        return scheduled_plan

    return plan

def _current_subscription_matching(
        db: Session,
        *,
        user: Users,
        subscription_id: int,
        now: datetime,
        action: str,
        missing_error_code: str
) -> tuple[Subscriptions, SubscriptionPlans]:
    current = find_current_term(db, user_id=user.id, now=now)

    if current is None:
        # Internal Detail: Active Student does not have a current Subscription.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Unable to update your subscription. Please contact an administrator. ({missing_error_code})"
        )

    current_subscription, current_plan = current

    if current_subscription.id != subscription_id:
        requested_end = db.scalar(
            select(Subscriptions.end_date).where(
                Subscriptions.id == subscription_id,
                Subscriptions.user_id == user.id
            )
        )

        if requested_end is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Subscription not found"
            )

        if requested_end == current_subscription.start_date:
            # The page was loaded before the term ended: the request was meant for the term just before this one
            raise _conflict("Your subscription has moved to a new term since this page was loaded. Refresh and try again.")

        raise _conflict(f"Only the current active subscription can be {action}")

    return current_subscription, current_plan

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
    try:
        term_months(plan)

    except SubscriptionConfigurationError as exc:
        # Internal Detail: Selected plan uses an unsupported billing interval or an invalid interval count.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="This subscription plan is temporarily unavailable. Please select another plan. (40c082)"
        ) from exc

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