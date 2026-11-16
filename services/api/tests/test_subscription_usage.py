from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, Mock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

import app.services.subscription_usage as svc
from app.models.tables import ExtraReviewPurchases
from app.schemas.me import SubscriptionStatusEnum

NOW = datetime(2026, 11, 11, 9, 0, tzinfo=timezone.utc)


def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


def compiled(statement):
    return " ".join(str(statement.compile(
        dialect=postgresql.dialect(),
        compile_kwargs={"literal_binds": True},
    )).split())


def plan(**overrides):
    values = dict(
        id=2, name="Standard", billing_interval="month", submissions_per_month=30, reviews_per_month=0,
        extra_review_price=Decimal("9.99"), submission_history_limit=None, submission_history_months=12,
        detailed_feedback=True,
    )
    return NS(**{**values, **overrides})


def term(start=utc(2026, 11, 5, 9, 30), end=utc(2026, 12, 5, 9, 30), **overrides):
    values = dict(
        id=100, start_date=start, end_date=end, status_id=SubscriptionStatusEnum.ACTIVE.database_id,
        cancelled_at=None, scheduled_plan_id=None,
    )
    return NS(**{**values, **overrides})


def usage(sub=None, plan_row=None, submissions_used=0, reviews_used=0, extras=0):
    sub = sub or term()
    return svc.PlanUsage(
        subscription=sub, plan=plan_row or plan(), period=svc.usage_period(sub, NOW),
        submissions_used=submissions_used, reviews_used=reviews_used, extra_reviews_purchased=extras,
    )


@pytest.fixture
def db():
    return MagicMock(spec=Session)


# USAGE MONTH

@pytest.mark.parametrize("start, end, now, expected", [
    # monthly term: one usage month, the term itself
    (utc(2026, 11, 5, 9, 30), utc(2026, 12, 5, 9, 30), NOW, (utc(2026, 11, 5, 9, 30), utc(2026, 12, 5, 9, 30))),
    # annual term, month 3
    (utc(2026, 8, 16), utc(2027, 8, 16), NOW, (utc(2026, 10, 16), utc(2026, 11, 16))),
    # exactly on a boundary: the new month has started
    (utc(2026, 8, 16), utc(2027, 8, 16), utc(2026, 11, 16), (utc(2026, 11, 16), utc(2026, 12, 16))),
    # one second before the boundary: still the previous month
    (utc(2026, 8, 16), utc(2027, 8, 16), utc(2026, 11, 15, 23, 59, 59), (utc(2026, 10, 16), utc(2026, 11, 16))),
    # a term starting on the 31st: months end on the 28th, then the 31st again (no drift)
    (utc(2027, 1, 31), utc(2028, 1, 31), utc(2027, 3, 1), (utc(2027, 2, 28), utc(2027, 3, 31))),
    (utc(2027, 1, 31), utc(2028, 1, 31), utc(2027, 4, 2), (utc(2027, 3, 31), utc(2027, 4, 30))),
    # the last usage month ends with the term, even if the term was cut short
    (utc(2026, 8, 16), utc(2026, 11, 20), NOW, (utc(2026, 10, 16), utc(2026, 11, 16))),
    (utc(2026, 8, 16), utc(2026, 11, 20), utc(2026, 11, 18), (utc(2026, 11, 16), utc(2026, 11, 20))),
    # now given in another time zone
    (utc(2026, 8, 16), utc(2027, 8, 16), datetime(2026, 11, 16, 9, 0, tzinfo=timezone(timedelta(hours=10, minutes=30))),
     (utc(2026, 10, 16), utc(2026, 11, 16))),
])
def test_usage_period(start, end, now, expected):
    period = svc.usage_period(term(start, end), now)

    assert (period.start, period.end) == expected


def test_get_plan_usage_counts_this_months_exams_reviews_and_extras(db, monkeypatch):
    sub, plan_row = term(), plan()
    monkeypatch.setattr(svc, "find_active_subscription_with_plan", lambda db, user_id, for_update: (sub, plan_row))
    db.scalar.side_effect = [3, 1, 2]

    result = svc.get_plan_usage(db, student_id=42, now=NOW)

    assert (result.submissions_used, result.reviews_used, result.extra_reviews_purchased) == (3, 1, 2)
    assert (result.period.start, result.period.end) == (sub.start_date, sub.end_date)

    exams, reviews, extras = (compiled(call.args[0]) for call in db.scalar.call_args_list)
    window = "'2026-11-05 09:30:00+00:00' AND {col} < '2026-12-05 09:30:00+00:00'"
    assert "submissions.user_id = 42" in exams
    assert "submissions.started_at >= " + window.format(col="submissions.started_at") in exams
    assert "submissions.status != 'abandoned'" in exams   # an abandoned exam gives its place back
    assert "count(DISTINCT submissions.id)" in reviews
    assert "review_requests.status != 'cancelled'" in reviews
    assert "review_requests.requested_at >= " + window.format(col="review_requests.requested_at") in reviews
    assert "extra_review_purchases.user_id = 42" in extras
    assert "extra_review_purchases.purchased_at >= " + window.format(col="extra_review_purchases.purchased_at") in extras


def test_get_plan_usage_without_active_subscription(db, monkeypatch):
    monkeypatch.setattr(svc, "find_active_subscription_with_plan", lambda db, user_id, for_update: None)

    with pytest.raises(svc.NoActiveSubscriptionError):
        svc.get_plan_usage(db, student_id=42, now=NOW)


def test_current_term_is_read_without_the_user_lock_while_it_runs(db, monkeypatch):
    sub, plan_row = term(), plan()
    lock, roll = Mock(), Mock()
    monkeypatch.setattr(svc, "find_active_subscription_with_plan", lambda db, user_id, for_update: (sub, plan_row))
    monkeypatch.setattr(svc, "lock_user_for_subscription_management", lock)
    monkeypatch.setattr(svc, "find_current_term", roll)

    assert svc.current_term(db, student_id=42, now=NOW) == (sub, plan_row)
    lock.assert_not_called()
    roll.assert_not_called()


def test_current_term_rolls_over_a_term_the_worker_hasnt_ended_yet(db, monkeypatch):
    ended = term(utc(2026, 10, 5, 9, 30), utc(2026, 11, 5, 9, 30))   # ended six days before NOW
    renewed = (term(id=101), plan())
    lock, roll = Mock(), Mock(return_value=renewed)
    monkeypatch.setattr(svc, "find_active_subscription_with_plan", lambda db, user_id, for_update: (ended, plan()))
    monkeypatch.setattr(svc, "lock_user_for_subscription_management", lock)
    monkeypatch.setattr(svc, "find_current_term", roll)

    assert svc.current_term(db, student_id=42, now=NOW) is renewed
    lock.assert_called_once_with(db, user_id=42)
    roll.assert_called_once_with(db, user_id=42, now=NOW)
    db.commit.assert_not_called()   # saved with the caller's transaction


def test_usage_after_the_term_ended_counts_the_renewed_terms_month(db, monkeypatch):
    # Without the roll-over, the ended term's usage month would be empty and the old plan's limits would apply
    renewed = term(id=101)
    monkeypatch.setattr(svc, "current_term", lambda db, student_id, now: (renewed, plan(name="Free", submissions_per_month=2)))
    db.scalar.side_effect = [1, 0, 0]

    usage = svc.get_plan_usage(db, student_id=42, now=NOW)

    assert (usage.subscription.id, usage.plan.name, usage.submissions_used) == (101, "Free", 1)
    assert (usage.period.start, usage.period.end) == (renewed.start_date, renewed.end_date)


@pytest.mark.parametrize("included, extras, expected", [(0, 0, 0), (3, 2, 5), (None, 4, None)])
def test_review_limit_is_included_plus_extras(included, extras, expected):
    assert usage(plan_row=plan(reviews_per_month=included), extras=extras).review_limit == expected


# EXAMS

@pytest.mark.parametrize("limit, used", [(30, 29), (None, 500)])
def test_exam_allowance_left(db, monkeypatch, limit, used):
    monkeypatch.setattr(svc, "get_plan_usage", lambda db, student_id, now=None: usage(plan_row=plan(submissions_per_month=limit), submissions_used=used))

    svc.check_exam_allowance(db, student_id=42)


def test_exam_allowance_used_up(db, monkeypatch):
    monkeypatch.setattr(svc, "get_plan_usage", lambda db, student_id, now=None: usage(plan_row=plan(submissions_per_month=2), submissions_used=2))

    with pytest.raises(svc.QuotaExceededError) as exc:
        svc.check_exam_allowance(db, student_id=42)

    assert (exc.value.quota, exc.value.used, exc.value.limit, exc.value.resets_at) == ("submissions", 2, 2, utc(2026, 12, 5, 9, 30))
    assert exc.value.extra_price is None


# REVIEWS

def patch_usage(monkeypatch, result):
    monkeypatch.setattr(svc, "get_plan_usage", lambda db, student_id, now=None: result)


@pytest.mark.parametrize("plan_row, used, extras", [
    (plan(reviews_per_month=3), 2, 0),       # included reviews left
    (plan(reviews_per_month=0), 0, 1),       # a bought extra left
    (plan(reviews_per_month=None), 50, 0),   # unlimited
])
def test_review_allowance_left_buys_nothing(db, monkeypatch, plan_row, used, extras):
    patch_usage(monkeypatch, usage(plan_row=plan_row, reviews_used=used, extras=extras))

    assert svc.use_review_allowance(db, student_id=42, submission_id=7, buy_extra=True, now=NOW) is None
    db.add.assert_not_called()


def test_review_allowance_takes_the_quota_lock(db, monkeypatch):
    patch_usage(monkeypatch, usage(plan_row=plan(reviews_per_month=3)))

    svc.use_review_allowance(db, student_id=42, submission_id=7, buy_extra=False, now=NOW)

    statement, params = db.execute.call_args.args
    assert "pg_advisory_xact_lock(:namespace, :student_id)" in str(statement)
    assert params == {"namespace": svc.QUOTA_LOCK_NAMESPACE, "student_id": 42}


def test_review_allowance_used_up_without_buying(db, monkeypatch):
    patch_usage(monkeypatch, usage(reviews_used=1, extras=1))

    with pytest.raises(svc.QuotaExceededError) as exc:
        svc.use_review_allowance(db, student_id=42, submission_id=7, buy_extra=False, now=NOW)

    assert (exc.value.quota, exc.value.used, exc.value.limit, exc.value.extra_price) == ("reviews", 1, 1, Decimal("9.99"))
    db.add.assert_not_called()


def test_review_allowance_used_up_buys_an_extra(db, monkeypatch):
    patch_usage(monkeypatch, usage(reviews_used=0))

    purchase = svc.use_review_allowance(db, student_id=42, submission_id=7, buy_extra=True, now=NOW)

    assert isinstance(purchase, ExtraReviewPurchases)
    assert (purchase.user_id, purchase.subscription_id, purchase.submission_id, purchase.price, purchase.purchased_at) == (
        42, 100, 7, Decimal("9.99"), NOW,
    )
    db.add.assert_called_once_with(purchase)
    db.flush.assert_called_once()


def test_review_allowance_used_up_on_plan_without_extras(db, monkeypatch):
    patch_usage(monkeypatch, usage(plan_row=plan(name="Free", extra_review_price=None), reviews_used=0))

    with pytest.raises(svc.QuotaExceededError) as exc:
        svc.use_review_allowance(db, student_id=42, submission_id=7, buy_extra=True, now=NOW)

    assert exc.value.extra_price is None
    detail = exc.value.detail()
    assert (detail["can_buy_extra"], detail["message"]) == (False, "Your plan doesn't include teacher reviews.")
    db.add.assert_not_called()


def test_quota_exceeded_detail():
    error = svc.QuotaExceededError(quota="reviews", used=3, limit=3, resets_at=utc(2026, 12, 5, 9, 30), extra_price=Decimal("7.99"))

    assert error.detail() == {
        "code": "quota_exceeded", "quota": "reviews",
        "message": "You've used all 3 teacher reviews on your plan this month.",
        "used": 3, "limit": 3, "resets_at": "2026-12-05T09:30:00Z", "can_buy_extra": True, "extra_price": "7.99",
    }


# HISTORY AND FEEDBACK

def test_history_rules_come_from_the_current_plan(db, monkeypatch):
    plan_row = plan(name="Free", submission_history_limit=5, submission_history_months=None, detailed_feedback=False)
    monkeypatch.setattr(svc, "find_active_subscription_with_plan", lambda db, user_id, for_update: (term(), plan_row))

    assert svc.get_history_rules(db, student_id=42, now=NOW) == svc.HistoryRules(limit=5, months=None, detailed_feedback=False)


def test_history_rules_without_active_subscription(db, monkeypatch):
    monkeypatch.setattr(svc, "find_active_subscription_with_plan", lambda db, user_id, for_update: None)

    with pytest.raises(svc.NoActiveSubscriptionError):
        svc.get_history_rules(db, student_id=42, now=NOW)


def test_history_rules_come_from_the_current_term(db, monkeypatch):
    # e.g. a cancelled Standard term ended and the student is now on Free
    calls = []
    free = plan(name="Free", submission_history_limit=5, submission_history_months=None, detailed_feedback=False)
    monkeypatch.setattr(svc, "current_term", lambda db, student_id, now: calls.append(now) or (term(id=101), free))

    assert svc.get_history_rules(db, student_id=42, now=NOW) == svc.HistoryRules(limit=5, months=None, detailed_feedback=False)
    assert calls == [NOW]


def test_history_cutoff():
    assert svc.history_cutoff(svc.HistoryRules(None, 12, True), NOW) == utc(2025, 11, 11, 9, 0)
    assert svc.history_cutoff(svc.HistoryRules(5, None, False), NOW) is None


# USAGE RESPONSE

def test_build_usage_response():
    sub = term(utc(2026, 8, 16), utc(2027, 8, 16), cancelled_at=utc(2026, 9, 1))
    plan_row = plan(id=5, name="Premium", billing_interval="year", submissions_per_month=100, reviews_per_month=3,
                    extra_review_price=Decimal("7.99"), submission_history_months=None, detailed_feedback=True)

    response = svc.build_usage_response(usage(sub, plan_row, submissions_used=4, reviews_used=3, extras=1))

    assert response.model_dump(mode="json") == {
        "subscription_id": 100, "plan_id": 5, "plan_name": "Premium", "billing_interval": "year",
        "term_start": "2026-08-16T00:00:00Z", "term_end": "2027-08-16T00:00:00Z",
        "cancels_at_period_end": True, "scheduled_plan_id": None,
        "usage_period_start": "2026-10-16T00:00:00Z", "usage_period_end": "2026-11-16T00:00:00Z",
        "submissions": {"used": 4, "limit": 100},
        "reviews": {"used": 3, "limit": 4, "included": 3, "extra_purchased": 1, "can_buy_extra": True, "extra_price": "7.99"},
        "history": {"visible_exams": None, "visible_months": None},
        "detailed_feedback": True,
    }


def test_build_usage_response_for_free_plan():
    plan_row = plan(id=1, name="Free", submissions_per_month=2, reviews_per_month=0, extra_review_price=None,
                    submission_history_limit=5, submission_history_months=None, detailed_feedback=False)

    body = svc.build_usage_response(usage(plan_row=plan_row, submissions_used=2)).model_dump(mode="json")

    assert body["submissions"] == {"used": 2, "limit": 2}
    assert (body["reviews"]["limit"], body["reviews"]["can_buy_extra"], body["reviews"]["extra_price"]) == (0, False, None)
    assert body["history"] == {"visible_exams": 5, "visible_months": None}
    assert body["detailed_feedback"] is False