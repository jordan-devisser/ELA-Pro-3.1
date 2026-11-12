from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import and_, case, distinct, func, select
from sqlalchemy.orm import Session

from app.models.tables import (
    ResultsOverall,
    ReviewRequests,
    SubmissionResponses,
    Submissions,
    SubscriptionPlans,
    Subscriptions,
    Users,
)
from app.schemas.admin_metrics import (
    AdminDashboardMetricsResponse,
    AdminKeyMetricsResponse,
    AdminMetricsOverviewResponse,
    AdminMetricsSeriesPointResponse,
    MetricsPeriodResponse,
)
from app.schemas.me import (
    SubscriptionStatusEnum,
    UserRoleEnum,
)
from app.schemas.review_requests import ReviewRequestStatus


MONEY_QUANTUM = Decimal("0.01")
RECURRING_INTERVALS = ("month", "year")


def build_admin_dashboard_metrics(
    db: Session,
    *,
    months: int = 6,
    window_days: int = 30,
    now: datetime | None = None,
) -> AdminDashboardMetricsResponse:
    as_of = _as_utc(now or datetime.now(timezone.utc))
    window_start = as_of - timedelta(days=window_days)
    previous_window_start = (
        window_start - timedelta(days=window_days)
    )

    churn = _churn_rate(
        db,
        start=window_start,
        end=as_of,
    )

    previous_churn = _churn_rate(
        db,
        start=previous_window_start,
        end=window_start,
    )

    churn_change = None
    if churn is not None and previous_churn is not None:
        churn_change = round(churn - previous_churn, 1)

    return AdminDashboardMetricsResponse(
        generated_at=as_of,
        period=MetricsPeriodResponse(
            months=months,
            window_days=window_days,
            window_start=window_start,
            window_end=as_of,
        ),
        overview=AdminMetricsOverviewResponse(
            total_students=_count_role(
                db,
                UserRoleEnum.STUDENT,
            ),
            total_teachers=_count_role(
                db,
                UserRoleEnum.TEACHER,
            ),
            active_subscriptions=_count_active_subscriptions(
                db,
                as_of=as_of,
            ),
            mrr_aud=_mrr_at(
                db,
                moment=as_of,
            ),
            new_signups=_count_new_signups(
                db,
                start=window_start,
                end=as_of,
            ),
            churn_rate_percent=churn,
            churn_change_percentage_points=churn_change,
        ),
        series=_monthly_series(
            db,
            months=months,
            as_of=as_of,
        ),
        key_metrics=_key_metrics(
            db,
            start=window_start,
            end=as_of,
            window_days=window_days,
        ),
        unavailable_metrics=["nps_score"],
    )


def _count_role(
    db: Session,
    role: UserRoleEnum,
) -> int:
    return _count(
        db,
        select(func.count(Users.id)).where(
            Users.role_id == role.database_id
        ),
    )


def _count_active_subscriptions(
    db: Session,
    *,
    as_of: datetime,
) -> int:
    return _count(
        db,
        select(func.count(Subscriptions.id)).where(
            Subscriptions.status_id
            == SubscriptionStatusEnum.ACTIVE.database_id,
            Subscriptions.start_date <= as_of,
            Subscriptions.end_date > as_of,
        ),
    )


def _count_new_signups(
    db: Session,
    *,
    start: datetime,
    end: datetime,
) -> int:
    return _count(
        db,
        select(func.count(Users.id)).where(
            Users.role_id
            == UserRoleEnum.STUDENT.database_id,
            Users.created_at >= start,
            Users.created_at < end,
        ),
    )


def _monthly_price_expression():
    return case(
        (
            SubscriptionPlans.billing_interval == "month",
            SubscriptionPlans.price
            / SubscriptionPlans.interval_count,
        ),
        (
            SubscriptionPlans.billing_interval == "year",
            SubscriptionPlans.price
            / (SubscriptionPlans.interval_count * 12),
        ),
        else_=Decimal("0"),
    )


def _mrr_at(
    db: Session,
    *,
    moment: datetime,
) -> Decimal:
    statement = (
        select(
            func.coalesce(
                func.sum(_monthly_price_expression()),
                Decimal("0"),
            )
        )
        .select_from(Subscriptions)
        .join(
            SubscriptionPlans,
            SubscriptionPlans.id == Subscriptions.plan_id,
        )
        .where(
            Subscriptions.start_date <= moment,
            Subscriptions.end_date > moment,
            SubscriptionPlans.billing_interval.in_(
                RECURRING_INTERVALS
            ),
            SubscriptionPlans.price > 0,
        )
    )

    return _money(db.scalar(statement))


def _paid_users_at(moment: datetime):
    return (
        select(
            Subscriptions.user_id.label("user_id")
        )
        .join(
            SubscriptionPlans,
            SubscriptionPlans.id == Subscriptions.plan_id,
        )
        .where(
            Subscriptions.start_date <= moment,
            Subscriptions.end_date > moment,
            SubscriptionPlans.billing_interval.in_(
                RECURRING_INTERVALS
            ),
            SubscriptionPlans.price > 0,
        )
        .distinct()
    )


def _churn_rate(
    db: Session,
    *,
    start: datetime,
    end: datetime,
) -> float | None:
    paid_at_start = _paid_users_at(start).subquery()
    paid_at_end = _paid_users_at(end).subquery()

    starting_customers = _count(
        db,
        select(func.count()).select_from(paid_at_start),
    )

    if starting_customers == 0:
        return None

    still_paid = (
        select(1)
        .select_from(paid_at_end)
        .where(
            paid_at_end.c.user_id
            == paid_at_start.c.user_id
        )
        .exists()
    )

    lost_customers = _count(
        db,
        select(func.count())
        .select_from(paid_at_start)
        .where(~still_paid),
    )

    return _percentage(
        lost_customers,
        starting_customers,
    )


def _monthly_series(
    db: Session,
    *,
    months: int,
    as_of: datetime,
) -> list[AdminMetricsSeriesPointResponse]:
    current_month = _month_start(as_of)
    first_month = _shift_month(
        current_month,
        -(months - 1),
    )

    points: list[AdminMetricsSeriesPointResponse] = []

    for offset in range(months):
        start = _shift_month(first_month, offset)
        next_month = _shift_month(start, 1)
        end = min(next_month, as_of)

        snapshot = (
            as_of
            if end == as_of
            else end - timedelta(microseconds=1)
        )

        points.append(
            AdminMetricsSeriesPointResponse(
                month=start.date(),
                exam_active_students=(
                    _count_exam_active_students(
                        db,
                        start=start,
                        end=end,
                    )
                ),
                mrr_aud=_mrr_at(
                    db,
                    moment=snapshot,
                ),
                disputed_responses=(
                    _count_disputed_responses(
                        db,
                        start=start,
                        end=end,
                    )
                ),
            )
        )

    return points


def _count_exam_active_students(
    db: Session,
    *,
    start: datetime,
    end: datetime,
) -> int:
    return _count(
        db,
        (
            select(
                func.count(
                    distinct(Submissions.user_id)
                )
            )
            .select_from(Submissions)
            .join(
                Users,
                Users.id == Submissions.user_id,
            )
            .where(
                Users.role_id
                == UserRoleEnum.STUDENT.database_id,
                Submissions.started_at >= start,
                Submissions.started_at < end,
            )
        ),
    )


def _count_disputed_responses(
    db: Session,
    *,
    start: datetime,
    end: datetime,
) -> int:
    return _count(
        db,
        select(func.count(ReviewRequests.id)).where(
            ReviewRequests.requested_at >= start,
            ReviewRequests.requested_at < end,
        ),
    )


def _key_metrics(
    db: Session,
    *,
    start: datetime,
    end: datetime,
    window_days: int,
) -> AdminKeyMetricsResponse:
    submitted_exams = _count_submitted_exams(
        db,
        start=start,
        end=end,
    )

    submitting_students = _count_submitting_students(
        db,
        start=start,
        end=end,
    )

    submissions_per_student = None
    if submitting_students > 0:
        weeks = Decimal(window_days) / Decimal("7")

        submissions_per_student = round(
            float(
                Decimal(submitted_exams)
                / Decimal(submitting_students)
                / weeks
            ),
            1,
        )

    disputed_responses = _count_disputed_responses(
        db,
        start=start,
        end=end,
    )

    submitted_responses = _count_submitted_responses(
        db,
        start=start,
        end=end,
    )

    dispute_rate = None
    if submitted_responses > 0:
        dispute_rate = _percentage(
            disputed_responses,
            submitted_responses,
        )

    return AdminKeyMetricsResponse(
        average_exam_completion_seconds=(
            _average_exam_completion_seconds(
                db,
                start=start,
                end=end,
            )
        ),
        submissions_per_active_student_per_week=(
            submissions_per_student
        ),
        average_band_score=_average_latest_band(
            db,
            start=start,
            end=end,
        ),
        dispute_rate_percent=dispute_rate,
        resolution_rate_percent=_resolution_rate(
            db,
            start=start,
            end=end,
        ),
        nps_score=None,
    )


def _average_exam_completion_seconds(
    db: Session,
    *,
    start: datetime,
    end: datetime,
) -> int | None:
    duration = func.extract(
        "epoch",
        Submissions.submitted_at - Submissions.started_at,
    )

    value = db.scalar(
        select(func.avg(duration)).where(
            Submissions.status == "submitted",
            Submissions.submitted_at.is_not(None),
            Submissions.submitted_at >= start,
            Submissions.submitted_at < end,
            Submissions.submitted_at
            >= Submissions.started_at,
        )
    )

    if value is None:
        return None

    return max(0, round(float(value)))


def _count_submitted_exams(
    db: Session,
    *,
    start: datetime,
    end: datetime,
) -> int:
    return _count(
        db,
        select(func.count(Submissions.id)).where(
            Submissions.status == "submitted",
            Submissions.submitted_at >= start,
            Submissions.submitted_at < end,
        ),
    )


def _count_submitting_students(
    db: Session,
    *,
    start: datetime,
    end: datetime,
) -> int:
    return _count(
        db,
        select(
            func.count(
                distinct(Submissions.user_id)
            )
        ).where(
            Submissions.status == "submitted",
            Submissions.submitted_at >= start,
            Submissions.submitted_at < end,
        ),
    )


def _count_submitted_responses(
    db: Session,
    *,
    start: datetime,
    end: datetime,
) -> int:
    return _count(
        db,
        (
            select(
                func.count(SubmissionResponses.id)
            )
            .select_from(SubmissionResponses)
            .join(
                Submissions,
                Submissions.id
                == SubmissionResponses.submission_id,
            )
            .where(
                Submissions.status == "submitted",
                Submissions.submitted_at >= start,
                Submissions.submitted_at < end,
            )
        ),
    )


def _average_latest_band(
    db: Session,
    *,
    start: datetime,
    end: datetime,
) -> float | None:
    latest_revision = (
        select(
            ResultsOverall.response_id.label(
                "response_id"
            ),
            func.max(
                ResultsOverall.revision
            ).label("revision"),
        )
        .group_by(ResultsOverall.response_id)
        .subquery()
    )

    value = db.scalar(
        (
            select(
                func.avg(ResultsOverall.overall_band)
            )
            .select_from(ResultsOverall)
            .join(
                latest_revision,
                and_(
                    latest_revision.c.response_id
                    == ResultsOverall.response_id,
                    latest_revision.c.revision
                    == ResultsOverall.revision,
                ),
            )
            .where(
                ResultsOverall.graded_at >= start,
                ResultsOverall.graded_at < end,
            )
        )
    )

    if value is None:
        return None

    return round(float(value), 1)


def _resolution_rate(
    db: Session,
    *,
    start: datetime,
    end: datetime,
) -> float | None:
    common_filters = (
        ReviewRequests.requested_at >= start,
        ReviewRequests.requested_at < end,
        ReviewRequests.status
        != ReviewRequestStatus.cancelled.value,
    )

    eligible = _count(
        db,
        select(func.count(ReviewRequests.id)).where(
            *common_filters
        ),
    )

    if eligible == 0:
        return None

    completed = _count(
        db,
        select(func.count(ReviewRequests.id)).where(
            *common_filters,
            ReviewRequests.status
            == ReviewRequestStatus.completed.value,
        ),
    )

    return _percentage(completed, eligible)


def _month_start(value: datetime) -> datetime:
    return datetime(
        value.year,
        value.month,
        1,
        tzinfo=timezone.utc,
    )


def _shift_month(
    value: datetime,
    offset: int,
) -> datetime:
    zero_based_month = value.month - 1 + offset
    year = value.year + zero_based_month // 12
    month = zero_based_month % 12 + 1

    return datetime(
        year,
        month,
        1,
        tzinfo=timezone.utc,
    )


def _count(
    db: Session,
    statement,
) -> int:
    return int(db.scalar(statement) or 0)


def _percentage(
    numerator: int,
    denominator: int,
) -> float:
    return round(
        numerator / denominator * 100,
        1,
    )


def _money(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(
        MONEY_QUANTUM,
        rounding=ROUND_HALF_UP,
    )


def _as_utc(value: datetime) -> datetime:
    if (
        value.tzinfo is None
        or value.utcoffset() is None
    ):
        raise ValueError(
            "Metric timestamps must be timezone-aware"
        )

    return value.astimezone(timezone.utc)