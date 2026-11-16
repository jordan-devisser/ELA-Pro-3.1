"""
The purpose of this file is to enforce the limits of a Student's subscription plan, and to report how much of them they have
used.

Every plan's limits are monthly, whatever its billing term. The usage month is counted in calendar months from the start of the
current term (see services/subscriptions.py): a term that starts on 5 March has usage months 5 Mar - 5 Apr, 5 Apr - 5 May, and so
on, and the last one ends with the term. A monthly term is exactly one usage month. Nothing is stored per month: usage is
counted from the Student's exams and review requests in that window. A plan change starts a new term, so it also starts a new
usage month.

The limits (a null limit means unlimited):
- submissions_per_month: exams started in the usage month, unless the Student abandoned them. Like a cancelled review request,
  an abandoned exam gives its place back. Exams that time out are submitted, so they still count.
- reviews_per_month: exams with a teacher review requested in the usage month. A cancelled request gives its review back.
  Extra reviews bought in the usage month are added on top (see extra_review_purchases). When a Student has none left, they can
  buy an extra one as part of the request, if their plan has an extra_review_price.
- submission_history_limit and submission_history_months: which finished exams a Student can still see: their most recent N,
  and only those from the last N months. Teachers always see every exam.
- detailed_feedback: whether the Student sees the per-criterion breakdown (bands, comments and highlighted quotes). Without it
  they see each task's overall band and feedback summary.

Over-limit actions raise QuotaExceededError, which the routes turn into 403 quota_exceeded.

Exam starts are already serialised per Student (services/submissions.py). Review requests take lock_student_quotas() so two
requests for different exams cannot both take the last review.

Limits always come from the term that applies now (current_term). If the Student's term has ended and the renewal worker
hasn't caught up yet, it is rolled over first, in the caller's transaction, so an ended term's plan and usage month are
never used.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.tables import (
    ExtraReviewPurchases,
    ReviewRequests,
    SubmissionResponses,
    Submissions,
    SubscriptionPlans,
    Subscriptions
)
from app.schemas.review_requests import ReviewRequestStatus
from app.schemas.submission import SubmissionStatusEnum
from app.schemas.subscription_usage import (
    HistoryAllowanceResponse,
    QuotaExceededResponse,
    QuotaUsageResponse,
    ReviewUsageResponse,
    SubscriptionUsageResponse
)
from app.services.subscriptions import (
    add_months,
    find_active_subscription_with_plan,
    find_current_term,
    is_pending_cancellation,
    lock_user_for_subscription_management
)

# Namespace for pg_advisory_xact_lock(namespace, user_id), so it can't collide with other per-user locks
QUOTA_LOCK_NAMESPACE = 3013


class NoActiveSubscriptionError(Exception):
    pass


class QuotaExceededError(Exception):
    def __init__(self, *, quota: str, used: int, limit: int, resets_at: datetime, extra_price: Decimal | None = None):
        super().__init__(quota)
        self.quota = quota
        self.used = used
        self.limit = limit
        self.resets_at = resets_at
        # Only for reviews: the price of an extra one, or None if the plan can't buy extras
        self.extra_price = extra_price

    def detail(self) -> dict:
        # The detail of the 403 the routes return
        noun = "exams" if self.quota == "submissions" else "teacher reviews"
        if self.limit == 0:
            message = f"Your plan doesn't include {noun}."
        else:
            message = f"You've used all {self.limit} {noun} on your plan this month."

        return QuotaExceededResponse(
            quota=self.quota,
            message=message,
            used=self.used,
            limit=self.limit,
            resets_at=self.resets_at,
            can_buy_extra=self.extra_price is not None,
            extra_price=self.extra_price
        ).model_dump(mode="json")


@dataclass(frozen=True)
class UsagePeriod:
    start: datetime
    end: datetime


@dataclass(frozen=True)
class PlanUsage:
    subscription: Subscriptions
    plan: SubscriptionPlans
    period: UsagePeriod
    submissions_used: int
    reviews_used: int
    extra_reviews_purchased: int

    @property
    def review_limit(self) -> int | None:
        if self.plan.reviews_per_month is None:
            return None
        return self.plan.reviews_per_month + self.extra_reviews_purchased


@dataclass(frozen=True)
class HistoryRules:
    limit: int | None
    months: int | None
    detailed_feedback: bool


# USAGE MONTH

def usage_period(subscription: Subscriptions, now: datetime) -> UsagePeriod:
    # The usage month of the term that contains now. Each month is counted from the term start (not from the previous
    # month's end), so a term starting on the 31st has months ending on the 28th/29th, 31st, 30th, ... and never drifts.
    term_start = subscription.start_date.astimezone(timezone.utc)
    now = now.astimezone(timezone.utc)
    months = (now.year - term_start.year) * 12 + (now.month - term_start.month)
    months = max(months, 0)

    if months > 0 and add_months(term_start, months) > now:
        months -= 1

    start = add_months(term_start, months)
    end = min(add_months(term_start, months + 1), subscription.end_date)

    return UsagePeriod(start=start, end=end)


def current_term(db: Session, *, student_id: int, now: datetime) -> tuple[Subscriptions, SubscriptionPlans] | None:
    # The Student's term that applies now. If it has ended and the renewal worker hasn't run yet, rolls it over first (see
    # subscriptions.find_current_term) in the caller's transaction, so it is saved with whatever the caller saves. Only
    # waits for the user lock in that case. Only called for signed-in Students, who are always active.
    current = find_active_subscription_with_plan(db, user_id=student_id, for_update=False)

    if current is None or now < current[0].end_date:
        return current

    lock_user_for_subscription_management(db, user_id=student_id)
    return find_current_term(db, user_id=student_id, now=now)


def get_plan_usage(db: Session, *, student_id: int, now: datetime | None = None) -> PlanUsage:
    now = now or datetime.now(timezone.utc)
    current = current_term(db, student_id=student_id, now=now)

    if current is None:
        raise NoActiveSubscriptionError()

    subscription, plan = current
    period = usage_period(subscription, now)

    return PlanUsage(
        subscription=subscription,
        plan=plan,
        period=period,
        submissions_used=_count_exams_started(db, student_id, period),
        reviews_used=_count_reviews_requested(db, student_id, period),
        extra_reviews_purchased=_count_extra_reviews(db, student_id, period)
    )


def build_usage_response(usage: PlanUsage) -> SubscriptionUsageResponse:
    plan = usage.plan
    subscription = usage.subscription

    return SubscriptionUsageResponse(
        subscription_id=subscription.id,
        plan_id=plan.id,
        plan_name=plan.name,
        billing_interval=plan.billing_interval,
        term_start=subscription.start_date,
        term_end=subscription.end_date,
        cancels_at_period_end=is_pending_cancellation(subscription),
        scheduled_plan_id=subscription.scheduled_plan_id,
        usage_period_start=usage.period.start,
        usage_period_end=usage.period.end,
        submissions=QuotaUsageResponse(used=usage.submissions_used, limit=plan.submissions_per_month),
        reviews=ReviewUsageResponse(
            used=usage.reviews_used,
            limit=usage.review_limit,
            included=plan.reviews_per_month,
            extra_purchased=usage.extra_reviews_purchased,
            can_buy_extra=plan.reviews_per_month is not None and plan.extra_review_price is not None,
            extra_price=plan.extra_review_price
        ),
        history=HistoryAllowanceResponse(
            visible_exams=plan.submission_history_limit,
            visible_months=plan.submission_history_months
        ),
        detailed_feedback=plan.detailed_feedback
    )


# ENFORCEMENT

def check_exam_allowance(db: Session, *, student_id: int, now: datetime | None = None) -> None:
    usage = get_plan_usage(db, student_id=student_id, now=now)
    limit = usage.plan.submissions_per_month

    if limit is not None and usage.submissions_used >= limit:
        raise QuotaExceededError(
            quota="submissions",
            used=usage.submissions_used,
            limit=limit,
            resets_at=usage.period.end
        )


def use_review_allowance(
        db: Session,
        *,
        student_id: int,
        submission_id: int,
        buy_extra: bool,
        now: datetime | None = None
) -> ExtraReviewPurchases | None:
    # Call before creating the review request, in the same transaction. Returns the extra review bought for it, if one was
    # needed and the Student asked to buy it. Nothing is bought while the Student still has reviews left.
    lock_student_quotas(db, student_id)
    now = now or datetime.now(timezone.utc)
    usage = get_plan_usage(db, student_id=student_id, now=now)
    limit = usage.review_limit

    if limit is None or usage.reviews_used < limit:
        return None

    extra_price = usage.plan.extra_review_price

    if not buy_extra or extra_price is None:
        raise QuotaExceededError(
            quota="reviews",
            used=usage.reviews_used,
            limit=limit,
            resets_at=usage.period.end,
            extra_price=extra_price
        )

    purchase = ExtraReviewPurchases(
        user_id=student_id,
        subscription_id=usage.subscription.id,
        submission_id=submission_id,
        price=extra_price,
        purchased_at=now
    )
    db.add(purchase)
    db.flush()

    return purchase


def lock_student_quotas(db: Session, student_id: int) -> None:
    db.execute(
        text("SELECT pg_advisory_xact_lock(:namespace, :student_id)"),
        {"namespace": QUOTA_LOCK_NAMESPACE, "student_id": student_id}
    )


# HISTORY AND FEEDBACK

def get_history_rules(db: Session, *, student_id: int, now: datetime | None = None) -> HistoryRules:
    current = current_term(db, student_id=student_id, now=now or datetime.now(timezone.utc))

    if current is None:
        raise NoActiveSubscriptionError()

    _subscription, plan = current
    return HistoryRules(
        limit=plan.submission_history_limit,
        months=plan.submission_history_months,
        detailed_feedback=plan.detailed_feedback
    )


def history_cutoff(rules: HistoryRules, now: datetime | None = None) -> datetime | None:
    # Exams submitted before this are hidden, or None if the plan has no time limit
    if rules.months is None:
        return None
    return add_months(now or datetime.now(timezone.utc), -rules.months)


# COUNTING

def _count_exams_started(db: Session, student_id: int, period: UsagePeriod) -> int:
    # Open and submitted exams; an abandoned exam gives its place back
    return db.scalar(
        select(func.count(Submissions.id))
        .where(
            Submissions.user_id == student_id,
            Submissions.status != SubmissionStatusEnum.ABANDONED,
            Submissions.started_at >= period.start,
            Submissions.started_at < period.end
        )
    ) or 0


def _count_reviews_requested(db: Session, student_id: int, period: UsagePeriod) -> int:
    # One review per exam: each request is a row per task, so count the exams
    return db.scalar(
        select(func.count(Submissions.id.distinct()))
        .select_from(ReviewRequests)
        .join(SubmissionResponses, SubmissionResponses.id == ReviewRequests.response_id)
        .join(Submissions, Submissions.id == SubmissionResponses.submission_id)
        .where(
            Submissions.user_id == student_id,
            ReviewRequests.status != ReviewRequestStatus.cancelled.value,
            ReviewRequests.requested_at >= period.start,
            ReviewRequests.requested_at < period.end
        )
    ) or 0


def _count_extra_reviews(db: Session, student_id: int, period: UsagePeriod) -> int:
    return db.scalar(
        select(func.count(ExtraReviewPurchases.id))
        .where(
            ExtraReviewPurchases.user_id == student_id,
            ExtraReviewPurchases.purchased_at >= period.start,
            ExtraReviewPurchases.purchased_at < period.end
        )
    ) or 0