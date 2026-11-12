from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, Mock

import pytest
from fastapi import HTTPException, status
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import app.services.subscriptions as svc
from app.schemas.me import SubscriptionStatusEnum, UserRoleEnum


NOW = datetime(2026, 4, 20, 12, 30, tzinfo=timezone.utc)


def make_user(*, user_id=42, role=UserRoleEnum.STUDENT, is_active=True):
    return NS(
        id=user_id,
        role_id=role.database_id,
        is_active=is_active,
    )


def make_plan(
    *,
    plan_id=2,
    name="Starter",
    billing_interval="month",
    interval_count=1,
    is_active=True,
    price=9.99,
    tier=1,
):
    return NS(
        id=plan_id,
        name=name,
        billing_interval=billing_interval,
        interval_count=interval_count,
        is_active=is_active,
        price=price,
        tier=tier,
    )


def make_subscription(
    *,
    subscription_id=100,
    user_id=42,
    plan_id=2,
    status_value=SubscriptionStatusEnum.ACTIVE,
    start_date=datetime(2026, 4, 6, 15, 45, tzinfo=timezone.utc),   # the term NOW falls in
    end_date=datetime(2026, 5, 6, 15, 45, tzinfo=timezone.utc),
    cancelled_at=None,
    scheduled_plan_id=None,
):
    return NS(
        id=subscription_id,
        user_id=user_id,
        plan_id=plan_id,
        status_id=status_value.database_id,
        start_date=start_date,
        end_date=end_date,
        cancelled_at=cancelled_at,
        scheduled_plan_id=scheduled_plan_id,
    )


FREE = dict(plan_id=1, name="Free", price=0, tier=0)
STANDARD_ANNUAL = dict(plan_id=4, name="Standard", billing_interval="year", price=99, tier=1)
PREMIUM_MONTHLY = dict(plan_id=3, name="Premium", price=29.99, tier=2)
PREMIUM_ANNUAL = dict(plan_id=5, name="Premium", billing_interval="year", price=299, tier=2)


def patch_current(monkeypatch, user, subscription, plan):
    monkeypatch.setattr(svc, "lock_user_for_subscription_management", lambda db, user_id: user)
    monkeypatch.setattr(
        svc,
        "find_active_subscription_with_plan",
        lambda db, user_id, for_update: (subscription, plan),
    )


def integrity_error():
    return IntegrityError("statement", {}, RuntimeError("constraint"))


@pytest.mark.parametrize(
    ("start_date", "months", "expected"),
    [
        (datetime(2026, 5, 5, 9, 30, tzinfo=timezone.utc), 1, datetime(2026, 6, 5, 9, 30, tzinfo=timezone.utc)),
        (datetime(2027, 1, 31, 9, 0, tzinfo=timezone.utc), 1, datetime(2027, 2, 28, 9, 0, tzinfo=timezone.utc)),
        (datetime(2028, 1, 31, 9, 0, tzinfo=timezone.utc), 1, datetime(2028, 2, 29, 9, 0, tzinfo=timezone.utc)),
        (datetime(2026, 12, 15, 23, 59, tzinfo=timezone.utc), 1, datetime(2027, 1, 15, 23, 59, tzinfo=timezone.utc)),
        (datetime(2026, 12, 31, 1, 0, tzinfo=timezone.utc), 2, datetime(2027, 2, 28, 1, 0, tzinfo=timezone.utc)),
        (datetime(2028, 2, 29, 8, 0, tzinfo=timezone.utc), 12, datetime(2029, 2, 28, 8, 0, tzinfo=timezone.utc)),
        (
            datetime(2026, 2, 6, 10, 0, tzinfo=timezone(timedelta(hours=10))),
            1,
            datetime(2026, 3, 6, 0, 0, tzinfo=timezone.utc),
        ),
    ],
)
def test_add_months_keeps_time_of_day_and_clamps_short_months(start_date, months, expected):
    assert svc.add_months(start_date, months) == expected


def test_add_months_rejects_naive_datetime():
    with pytest.raises(svc.SubscriptionConfigurationError):
        svc.add_months(datetime(2026, 5, 5, 9, 30), 1)


@pytest.mark.parametrize(
    ("billing_interval", "interval_count", "months"),
    [("month", 1, 1), ("month", 3, 3), ("year", 1, 12), ("year", 2, 24)],
)
def test_term_months(billing_interval, interval_count, months):
    plan = make_plan(billing_interval=billing_interval, interval_count=interval_count)

    assert svc.term_months(plan) == months


@pytest.mark.parametrize(
    ("billing_interval", "interval_count", "message"),
    [("once", 1, "Unsupported subscription billing interval"), ("month", 0, "interval_count must be positive")],
)
def test_term_months_rejects_invalid_configuration(billing_interval, interval_count, message):
    plan = make_plan(billing_interval=billing_interval, interval_count=interval_count)

    with pytest.raises(svc.SubscriptionConfigurationError, match=message):
        svc.term_months(plan)


@pytest.mark.parametrize(
    ("plan", "expected_end"),
    [
        (make_plan(), datetime(2027, 2, 28, 9, 0, tzinfo=timezone.utc)),
        (make_plan(**STANDARD_ANNUAL), datetime(2028, 1, 31, 9, 0, tzinfo=timezone.utc)),
    ],
)
def test_start_subscription_term_ends_one_term_later(plan, expected_end):
    db = MagicMock()

    row = svc.start_subscription_term(
        db,
        user_id=42,
        plan=plan,
        start_date=datetime(2027, 1, 31, 9, 0, tzinfo=timezone.utc),
    )

    assert row.plan_id == plan.id
    assert row.status_id == SubscriptionStatusEnum.ACTIVE.database_id
    assert row.start_date == datetime(2027, 1, 31, 9, 0, tzinfo=timezone.utc)
    assert row.end_date == expected_end
    db.add.assert_called_once_with(row)


def test_subscription_expires_at_is_end_date_except_for_free():
    end_date = datetime(2026, 2, 6, tzinfo=timezone.utc)

    assert svc.subscription_expires_at("Standard", end_date) == end_date
    assert svc.subscription_expires_at(svc.FREE_PLAN_NAME, end_date) is None


def test_build_subscription_response_maps_term():
    subscription = make_subscription()
    plan = make_plan()

    response = svc.build_subscription_response(subscription, plan)

    assert response.id == subscription.id
    assert response.plan_name == "Starter"
    assert response.expires_at == subscription.end_date
    assert response.cancels_at_period_end is False
    assert response.scheduled_plan_id is None
    assert response.status_name is SubscriptionStatusEnum.ACTIVE


def test_build_subscription_response_shows_pending_cancellation_and_scheduled_plan():
    cancelled = make_subscription(cancelled_at=NOW)
    scheduled = make_subscription(scheduled_plan_id=4)
    ended = make_subscription(status_value=SubscriptionStatusEnum.CANCELLED, cancelled_at=NOW)

    assert svc.build_subscription_response(cancelled, make_plan()).cancels_at_period_end is True
    assert svc.build_subscription_response(scheduled, make_plan()).scheduled_plan_id == 4
    # A term that has already ended isn't pending anything
    assert svc.build_subscription_response(ended, make_plan()).cancels_at_period_end is False


def test_build_subscription_response_rejects_unknown_status():
    subscription = make_subscription()
    subscription.status_id = 999

    with pytest.raises(HTTPException) as exc_info:
        svc.build_subscription_response(subscription, make_plan())

    assert exc_info.value.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR


def test_list_active_plans_filters_and_orders():
    db = MagicMock(spec=Session)
    plans = [make_plan(), make_plan(plan_id=3, name="Pro", price=19.99)]
    db.scalars.return_value.all.return_value = plans

    assert svc.list_active_subscription_plans(db) == plans

    sql = str(db.scalars.call_args.args[0])
    assert "subscription_plans.is_active IS true" in sql
    assert "subscription_plans.price ASC" in sql
    assert "subscription_plans.id ASC" in sql


def test_get_current_subscription_maps_active_row(monkeypatch):
    db = MagicMock(spec=Session)
    catch_up = Mock()
    monkeypatch.setattr(svc, "catch_up_ended_term", catch_up)
    subscription = make_subscription()
    plan = make_plan()
    monkeypatch.setattr(
        svc,
        "find_active_subscription_with_plan",
        lambda db, user_id, for_update: (subscription, plan),
    )

    response = svc.get_current_subscription_for_student(db, student_id=42)

    assert response.id == subscription.id
    assert response.expires_at == subscription.end_date
    catch_up.assert_called_once_with(db, user_id=42, now=None)


def test_get_current_subscription_rejects_missing_active_row(monkeypatch):
    db = MagicMock(spec=Session)
    catch_up = Mock()
    monkeypatch.setattr(svc, "catch_up_ended_term", catch_up)
    monkeypatch.setattr(
        svc,
        "find_active_subscription_with_plan",
        lambda db, user_id, for_update: None,
    )

    with pytest.raises(HTTPException) as exc_info:
        svc.get_current_subscription_for_student(db, student_id=42)

    assert exc_info.value.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR


def test_visible_history_maps_rows_and_filters_free_history(monkeypatch):
    db = MagicMock(spec=Session)
    catch_up = Mock()
    monkeypatch.setattr(svc, "catch_up_ended_term", catch_up)
    db.scalar.return_value = 42
    paid = make_subscription()
    paid_plan = make_plan()
    active_free = make_subscription(subscription_id=101, plan_id=1)
    free_plan = make_plan(plan_id=1, name="Free", price=0)
    db.execute.return_value.all.return_value = [
        (active_free, free_plan),
        (paid, paid_plan),
    ]

    responses = svc.list_visible_subscription_history(db, user_id=42)

    assert [response.id for response in responses] == [101, 100]
    assert responses[0].expires_at is None
    sql = str(db.execute.call_args.args[0])
    assert "subscription_plans.name" in sql
    assert "subscriptions.status_id" in sql
    assert "ORDER BY subscriptions.start_date DESC" in sql
    catch_up.assert_called_once_with(db, user_id=42)


def test_visible_history_returns_not_found_for_unknown_user():
    db = MagicMock(spec=Session)
    db.scalar.return_value = None

    with pytest.raises(HTTPException) as exc_info:
        svc.list_visible_subscription_history(db, user_id=999)

    assert exc_info.value.status_code == status.HTTP_404_NOT_FOUND
    db.execute.assert_not_called()


def test_change_plan_upgrade_ends_current_term_and_starts_new_one(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user()
    current = make_subscription(scheduled_plan_id=4)
    current_plan = make_plan()
    new_plan = make_plan(**PREMIUM_MONTHLY)
    replacement = make_subscription(
        subscription_id=200,
        plan_id=3,
        start_date=NOW,
    )
    create = Mock(return_value=replacement)

    patch_current(monkeypatch, user, current, current_plan)
    monkeypatch.setattr(svc, "_configured_plan", lambda db, plan_id: new_plan)
    monkeypatch.setattr(svc, "start_subscription_term", create)

    response = svc.change_subscription_plan(
        db,
        user_id=42,
        new_plan_id=3,
        now=NOW,
    )

    assert current.status_id == SubscriptionStatusEnum.CANCELLED.database_id
    assert current.cancelled_at == NOW
    assert current.end_date == NOW
    create.assert_called_once_with(
        db,
        user_id=42,
        plan=new_plan,
        start_date=NOW,
    )
    assert response.id == 200
    assert response.plan_name == "Premium"
    db.flush.assert_called_once_with()
    db.commit.assert_called_once_with()


@pytest.mark.parametrize(
    ("current_plan", "new_plan", "immediate"),
    [
        (FREE, dict(plan_id=2, name="Standard"), True),
        (dict(plan_id=2, name="Standard"), PREMIUM_MONTHLY, True),
        (dict(plan_id=2, name="Standard"), PREMIUM_ANNUAL, True),
        (STANDARD_ANNUAL, PREMIUM_ANNUAL, True),
        (STANDARD_ANNUAL, PREMIUM_MONTHLY, False),  # can't leave an annual term early for a monthly plan
        (PREMIUM_MONTHLY, dict(plan_id=2, name="Standard"), False),
        (dict(plan_id=2, name="Standard"), STANDARD_ANNUAL, False),
        (PREMIUM_ANNUAL, PREMIUM_MONTHLY, False),
        (PREMIUM_ANNUAL, STANDARD_ANNUAL, False),
    ],
)
def test_only_a_higher_tier_on_an_equal_or_longer_term_is_immediate(current_plan, new_plan, immediate):
    assert svc._is_upgrade(make_plan(**current_plan), make_plan(**new_plan)) is immediate


def test_change_plan_downgrade_waits_for_end_of_term(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user()
    current = make_subscription(plan_id=3, cancelled_at=NOW - timedelta(days=1))
    current_plan = make_plan(**PREMIUM_MONTHLY)
    new_plan = make_plan()
    create = Mock()

    patch_current(monkeypatch, user, current, current_plan)
    monkeypatch.setattr(svc, "_configured_plan", lambda db, plan_id: new_plan)
    monkeypatch.setattr(svc, "start_subscription_term", create)

    response = svc.change_subscription_plan(db, user_id=42, new_plan_id=2, now=NOW)

    assert current.scheduled_plan_id == 2
    assert current.cancelled_at is None  # the downgrade replaces the earlier cancellation
    assert current.status_id == SubscriptionStatusEnum.ACTIVE.database_id
    assert current.end_date == datetime(2026, 5, 6, 15, 45, tzinfo=timezone.utc)
    create.assert_not_called()
    assert (response.id, response.plan_name, response.scheduled_plan_id) == (100, "Premium", 2)
    db.commit.assert_called_once_with()


def test_change_plan_to_free_cancels_at_end_of_term(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user()
    current = make_subscription(scheduled_plan_id=4)
    free_plan = make_plan(**FREE)

    patch_current(monkeypatch, user, current, make_plan())
    monkeypatch.setattr(svc, "_configured_plan", lambda db, plan_id: free_plan)

    response = svc.change_subscription_plan(db, user_id=42, new_plan_id=1, now=NOW)

    assert (current.cancelled_at, current.scheduled_plan_id) == (NOW, None)
    assert current.status_id == SubscriptionStatusEnum.ACTIVE.database_id
    assert response.cancels_at_period_end is True
    db.commit.assert_called_once_with()


@pytest.mark.parametrize(
    "user",
    [
        make_user(role=UserRoleEnum.TEACHER),
        make_user(is_active=False),
    ],
)
def test_change_plan_rejects_ineligible_users(monkeypatch, user):
    db = MagicMock(spec=Session)
    monkeypatch.setattr(
        svc,
        "lock_user_for_subscription_management",
        lambda db, user_id: user,
    )

    with pytest.raises(HTTPException) as exc_info:
        svc.change_subscription_plan(
            db,
            user_id=42,
            new_plan_id=3,
        )

    assert exc_info.value.status_code == status.HTTP_409_CONFLICT


def test_change_plan_rejects_inactive_and_current_plan(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user()
    inactive = make_plan(plan_id=3, name="Pro", is_active=False)
    monkeypatch.setattr(
        svc,
        "lock_user_for_subscription_management",
        lambda db, user_id: user,
    )
    monkeypatch.setattr(svc, "_configured_plan", lambda db, plan_id: inactive)

    with pytest.raises(HTTPException) as inactive_error:
        svc.change_subscription_plan(
            db,
            user_id=42,
            new_plan_id=3,
        )

    assert inactive_error.value.status_code == status.HTTP_409_CONFLICT

    current_plan = make_plan()
    current = make_subscription()
    monkeypatch.setattr(svc, "_configured_plan", lambda db, plan_id: current_plan)
    monkeypatch.setattr(
        svc,
        "find_active_subscription_with_plan",
        lambda db, user_id, for_update: (current, current_plan),
    )

    with pytest.raises(HTTPException) as exc_info:
        svc.change_subscription_plan(
            db,
            user_id=42,
            new_plan_id=2,
        )

    assert exc_info.value.status_code == status.HTTP_409_CONFLICT


def test_change_plan_rolls_back_integrity_error(monkeypatch):
    db = MagicMock(spec=Session)
    db.commit.side_effect = integrity_error()
    user = make_user()
    current = make_subscription()
    current_plan = make_plan()
    new_plan = make_plan(**PREMIUM_MONTHLY)
    replacement = make_subscription(subscription_id=200, plan_id=3, start_date=NOW)

    monkeypatch.setattr(
        svc,
        "lock_user_for_subscription_management",
        lambda db, user_id: user,
    )
    monkeypatch.setattr(svc, "_configured_plan", lambda db, plan_id: new_plan)
    monkeypatch.setattr(
        svc,
        "find_active_subscription_with_plan",
        lambda db, user_id, for_update: (current, current_plan),
    )
    monkeypatch.setattr(
        svc,
        "start_subscription_term",
        lambda *args, **kwargs: replacement,
    )

    with pytest.raises(HTTPException) as exc_info:
        svc.change_subscription_plan(
            db,
            user_id=42,
            new_plan_id=3,
            now=NOW,
        )

    assert exc_info.value.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    db.rollback.assert_called_once_with()


def test_cancel_paid_subscription_runs_to_end_of_term(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user()
    current = make_subscription(scheduled_plan_id=4)
    create = Mock()

    patch_current(monkeypatch, user, current, make_plan())
    monkeypatch.setattr(svc, "start_subscription_term", create)

    response = svc.cancel_paid_subscription(
        db,
        user_id=42,
        subscription_id=100,
        now=NOW,
    )

    assert current.status_id == SubscriptionStatusEnum.ACTIVE.database_id
    assert current.cancelled_at == NOW
    assert current.scheduled_plan_id is None
    assert current.end_date == datetime(2026, 5, 6, 15, 45, tzinfo=timezone.utc)
    assert response.id == 100
    assert response.cancels_at_period_end is True
    create.assert_not_called()
    db.commit.assert_called_once_with()


def test_cancel_rejects_already_cancelled_subscription(monkeypatch):
    db = MagicMock(spec=Session)
    patch_current(monkeypatch, make_user(), make_subscription(cancelled_at=NOW), make_plan())

    with pytest.raises(HTTPException) as exc_info:
        svc.cancel_paid_subscription(db, user_id=42, subscription_id=100, now=NOW)

    assert exc_info.value.status_code == status.HTTP_409_CONFLICT
    db.commit.assert_not_called()


def test_cancel_rejects_free_subscription(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user()
    current = make_subscription(plan_id=1)
    free_plan = make_plan(plan_id=1, name="Free", price=0)
    monkeypatch.setattr(
        svc,
        "lock_user_for_subscription_management",
        lambda db, user_id: user,
    )
    monkeypatch.setattr(
        svc,
        "find_active_subscription_with_plan",
        lambda db, user_id, for_update: (current, free_plan),
    )

    with pytest.raises(HTTPException) as exc_info:
        svc.cancel_paid_subscription(
            db,
            user_id=42,
            subscription_id=100,
        )

    assert exc_info.value.status_code == status.HTTP_409_CONFLICT
    db.commit.assert_not_called()


@pytest.mark.parametrize(("requested_exists", "expected_status"), [(None, 404), (50, 409)])
def test_cancel_rejects_non_current_subscription(
    monkeypatch,
    requested_exists,
    expected_status,
):
    db = MagicMock(spec=Session)
    db.scalar.return_value = requested_exists
    user = make_user()
    current = make_subscription(subscription_id=100)
    plan = make_plan()
    monkeypatch.setattr(
        svc,
        "lock_user_for_subscription_management",
        lambda db, user_id: user,
    )
    monkeypatch.setattr(
        svc,
        "find_active_subscription_with_plan",
        lambda db, user_id, for_update: (current, plan),
    )

    with pytest.raises(HTTPException) as exc_info:
        svc.cancel_paid_subscription(
            db,
            user_id=42,
            subscription_id=50,
        )

    assert exc_info.value.status_code == expected_status


@pytest.mark.parametrize(
    "pending",
    [dict(cancelled_at=NOW), dict(scheduled_plan_id=4)],
)
def test_resume_clears_cancellation_and_scheduled_change(monkeypatch, pending):
    db = MagicMock(spec=Session)
    current = make_subscription(**pending)
    patch_current(monkeypatch, make_user(), current, make_plan())

    response = svc.resume_subscription(db, user_id=42, subscription_id=100, now=NOW)

    assert (current.cancelled_at, current.scheduled_plan_id) == (None, None)
    assert (response.cancels_at_period_end, response.scheduled_plan_id) == (False, None)
    db.commit.assert_called_once_with()


def test_resume_rejects_subscription_with_nothing_pending(monkeypatch):
    db = MagicMock(spec=Session)
    patch_current(monkeypatch, make_user(), make_subscription(), make_plan())

    with pytest.raises(HTTPException) as exc_info:
        svc.resume_subscription(db, user_id=42, subscription_id=100, now=NOW)

    assert exc_info.value.status_code == status.HTTP_409_CONFLICT
    db.commit.assert_not_called()


@pytest.mark.parametrize(("requested_exists", "expected_status"), [(None, 404), (50, 409)])
def test_resume_rejects_non_current_subscription(monkeypatch, requested_exists, expected_status):
    db = MagicMock(spec=Session)
    db.scalar.return_value = requested_exists
    patch_current(monkeypatch, make_user(), make_subscription(cancelled_at=NOW), make_plan())

    with pytest.raises(HTTPException) as exc_info:
        svc.resume_subscription(db, user_id=42, subscription_id=50, now=NOW)

    assert exc_info.value.status_code == expected_status


def test_reconcile_creates_free_for_active_student_without_subscription(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user()
    free_plan = make_plan(**FREE)
    create = Mock(return_value=make_subscription(plan_id=1, start_date=NOW))
    monkeypatch.setattr(
        svc,
        "lock_user_for_subscription_management",
        lambda db, user_id: user,
    )
    monkeypatch.setattr(
        svc,
        "find_active_subscription_with_plan",
        lambda db, user_id, for_update: None,
    )
    monkeypatch.setattr(svc, "_configured_free_plan", lambda db: free_plan)
    monkeypatch.setattr(svc, "start_subscription_term", create)

    result = svc.reconcile_user_subscription(db, user_id=42, now=NOW)

    assert result == svc.SubscriptionReconciliationResult(created_free=True)
    create.assert_called_once_with(
        db,
        user_id=42,
        plan=free_plan,
        start_date=NOW,
    )


@pytest.mark.parametrize(
    "user",
    [
        make_user(is_active=False),
        make_user(role=UserRoleEnum.TEACHER),
    ],
)
def test_reconcile_cancels_subscription_for_ineligible_user(monkeypatch, user):
    db = MagicMock(spec=Session)
    current = make_subscription()
    plan = make_plan()
    monkeypatch.setattr(
        svc,
        "lock_user_for_subscription_management",
        lambda db, user_id: user,
    )
    monkeypatch.setattr(
        svc,
        "find_active_subscription_with_plan",
        lambda db, user_id, for_update: (current, plan),
    )

    result = svc.reconcile_user_subscription(db, user_id=42, now=NOW)

    assert result.cancelled_ineligible_subscription
    assert current.status_id == SubscriptionStatusEnum.CANCELLED.database_id
    assert current.cancelled_at == NOW
    db.flush.assert_called_once_with()


def test_reconcile_preserves_every_missed_period(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user()
    plan = make_plan()
    original = make_subscription(
        start_date=datetime(2026, 1, 31, 10, 0, tzinfo=timezone.utc),
        end_date=datetime(2026, 2, 28, 10, 0, tzinfo=timezone.utc),
    )
    created = []

    def create_row(db, *, user_id, plan, start_date):
        row = make_subscription(
            subscription_id=200 + len(created),
            user_id=user_id,
            plan_id=plan.id,
            start_date=start_date,
            end_date=svc.calculate_term_end(start_date, plan),
        )
        created.append(row)
        return row

    monkeypatch.setattr(
        svc,
        "lock_user_for_subscription_management",
        lambda db, user_id: user,
    )
    monkeypatch.setattr(
        svc,
        "find_active_subscription_with_plan",
        lambda db, user_id, for_update: (original, plan),
    )
    monkeypatch.setattr(svc, "start_subscription_term", create_row)

    result = svc.reconcile_user_subscription(
        db,
        user_id=42,
        now=datetime(2026, 4, 28, 12, 0, tzinfo=timezone.utc),
    )

    assert result.renewed_periods == 3
    assert original.end_date == datetime(2026, 2, 28, 10, 0, tzinfo=timezone.utc)
    assert original.status_id == SubscriptionStatusEnum.EXPIRED.database_id
    assert [row.start_date for row in created] == [
        datetime(2026, 2, 28, 10, 0, tzinfo=timezone.utc),
        datetime(2026, 3, 28, 10, 0, tzinfo=timezone.utc),
        datetime(2026, 4, 28, 10, 0, tzinfo=timezone.utc),
    ]
    assert created[0].status_id == SubscriptionStatusEnum.EXPIRED.database_id
    assert created[1].status_id == SubscriptionStatusEnum.EXPIRED.database_id
    assert created[2].status_id == SubscriptionStatusEnum.ACTIVE.database_id
    assert created[2].end_date == datetime(2026, 5, 28, 10, 0, tzinfo=timezone.utc)

def test_reconcile_renews_free_the_same_way_as_paid(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user()
    free_plan = make_plan(**FREE)
    current = make_subscription(
        plan_id=1,
        start_date=datetime(2026, 3, 20, 12, 30, tzinfo=timezone.utc),
        end_date=NOW,
    )
    create = Mock(return_value=make_subscription(plan_id=1, start_date=NOW, end_date=svc.add_months(NOW, 1)))
    monkeypatch.setattr(svc, "lock_user_for_subscription_management", lambda db, user_id: user)
    monkeypatch.setattr(svc, "find_active_subscription_with_plan", lambda db, user_id, for_update: (current, free_plan))
    monkeypatch.setattr(svc, "start_subscription_term", create)

    result = svc.reconcile_user_subscription(db, user_id=42, now=NOW)

    assert result == svc.SubscriptionReconciliationResult(renewed_periods=1)
    assert current.status_id == SubscriptionStatusEnum.EXPIRED.database_id
    assert current.end_date == NOW
    create.assert_called_once_with(db, user_id=42, plan=free_plan, start_date=NOW)


def test_reconcile_moves_cancelled_term_to_free_when_it_ends(monkeypatch):
    db = MagicMock(spec=Session)
    free_plan = make_plan(**FREE)
    current = make_subscription(end_date=NOW, cancelled_at=NOW - timedelta(days=10))
    create = Mock(return_value=make_subscription(plan_id=1, start_date=NOW, end_date=svc.add_months(NOW, 1)))
    patch_current(monkeypatch, make_user(), current, make_plan())
    monkeypatch.setattr(svc, "_configured_free_plan", lambda db: free_plan)
    monkeypatch.setattr(svc, "start_subscription_term", create)

    result = svc.reconcile_user_subscription(db, user_id=42, now=NOW)

    assert result.renewed_periods == 1
    assert current.status_id == SubscriptionStatusEnum.CANCELLED.database_id
    assert current.cancelled_at == NOW - timedelta(days=10)
    assert current.end_date == NOW
    create.assert_called_once_with(db, user_id=42, plan=free_plan, start_date=NOW)


def test_reconcile_starts_scheduled_plan_when_term_ends(monkeypatch):
    db = MagicMock(spec=Session)
    annual = make_plan(**STANDARD_ANNUAL)
    db.get.return_value = annual
    current = make_subscription(end_date=NOW, scheduled_plan_id=4)
    created = []

    def create_row(db, *, user_id, plan, start_date):
        row = make_subscription(subscription_id=200, plan_id=plan.id, start_date=start_date,
                                end_date=svc.calculate_term_end(start_date, plan))
        created.append(row)
        return row

    patch_current(monkeypatch, make_user(), current, make_plan())
    monkeypatch.setattr(svc, "start_subscription_term", create_row)

    result = svc.reconcile_user_subscription(db, user_id=42, now=NOW)

    assert result.renewed_periods == 1
    assert current.status_id == SubscriptionStatusEnum.EXPIRED.database_id
    [term] = created
    assert (term.plan_id, term.start_date, term.end_date) == (4, NOW, svc.add_months(NOW, 12))
    assert term.scheduled_plan_id is None


def test_reconcile_leaves_annual_term_alone_until_it_ends(monkeypatch):
    db = MagicMock(spec=Session)
    annual = make_plan(**STANDARD_ANNUAL)
    current = make_subscription(plan_id=4, start_date=NOW - timedelta(days=200), end_date=NOW + timedelta(days=165))
    create = Mock()
    patch_current(monkeypatch, make_user(), current, annual)
    monkeypatch.setattr(svc, "start_subscription_term", create)

    assert svc.reconcile_user_subscription(db, user_id=42, now=NOW) == svc.SubscriptionReconciliationResult()
    create.assert_not_called()


def test_reconcile_leaves_current_free_and_not_yet_due_paid_unchanged(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user()
    current = make_subscription(start_date=NOW, end_date=svc.add_months(NOW, 1))
    pair = [
        (current, make_plan(plan_id=1, name="Free", price=0)),
        (current, make_plan()),
    ]
    monkeypatch.setattr(
        svc,
        "lock_user_for_subscription_management",
        lambda db, user_id: user,
    )

    for current_pair in pair:
        monkeypatch.setattr(
            svc,
            "find_active_subscription_with_plan",
            lambda db, user_id, for_update, pair=current_pair: pair,
        )
        assert svc.reconcile_user_subscription(
            db,
            user_id=42,
            now=NOW,
        ) == svc.SubscriptionReconciliationResult()


def test_create_free_subscription_uses_requested_start_time(monkeypatch):
    db = MagicMock(spec=Session)
    free_plan = make_plan(**FREE)
    expected = make_subscription(plan_id=1, start_date=NOW)
    create = Mock(return_value=expected)
    monkeypatch.setattr(
        svc,
        "find_active_subscription_with_plan",
        lambda db, user_id, for_update: None,
    )
    monkeypatch.setattr(svc, "_configured_free_plan", lambda db: free_plan)
    monkeypatch.setattr(svc, "start_subscription_term", create)

    assert svc.create_free_subscription(
        db,
        user_id=42,
        start_date=NOW,
    ) is expected
    create.assert_called_once_with(
        db,
        user_id=42,
        plan=free_plan,
        start_date=NOW,
    )


def test_find_active_subscription_locks_and_detects_duplicates():
    db = MagicMock(spec=Session)
    subscription = make_subscription()
    plan = make_plan()
    db.execute.return_value.all.return_value = [(subscription, plan)]

    assert svc.find_active_subscription_with_plan(
        db,
        user_id=42,
        for_update=True,
    ) == (subscription, plan)

    sql = str(
        db.execute.call_args.args[0].compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )
    assert "subscriptions.user_id = 42" in sql
    assert "subscriptions.status_id = 1" in sql
    assert "FOR UPDATE OF subscriptions" in sql

    db.execute.return_value.all.return_value = [
        (subscription, plan),
        (make_subscription(subscription_id=101), plan),
    ]
    with pytest.raises(HTTPException) as exc_info:
        svc.find_active_subscription_with_plan(
            db,
            user_id=42,
            for_update=True,
        )
    assert exc_info.value.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR


def test_row_state_helpers_preserve_database_date_constraint():
    subscription = make_subscription(start_date=NOW)
    before_start = NOW - timedelta(seconds=1)

    svc.cancel_subscription_row(subscription, cancelled_at=before_start)

    assert subscription.status_id == SubscriptionStatusEnum.CANCELLED.database_id
    assert subscription.cancelled_at == before_start
    assert subscription.end_date == NOW + timedelta(microseconds=1)

    renewed = make_subscription(start_date=NOW, end_date=datetime(2026, 5, 20, tzinfo=timezone.utc))
    svc.end_subscription_term(renewed)
    assert renewed.status_id == SubscriptionStatusEnum.EXPIRED.database_id
    assert renewed.end_date == datetime(2026, 5, 20, tzinfo=timezone.utc)

    cancelled = make_subscription(start_date=NOW, cancelled_at=NOW)
    svc.end_subscription_term(cancelled)
    assert cancelled.status_id == SubscriptionStatusEnum.CANCELLED.database_id
    assert cancelled.cancelled_at == NOW


def test_lock_user_uses_select_for_update_and_returns_not_found():
    db = MagicMock(spec=Session)
    user = make_user()
    db.scalar.return_value = user

    assert svc.lock_user_for_subscription_management(db, user_id=42) is user
    sql = str(db.scalar.call_args.args[0])
    assert "users.id" in sql
    assert "FOR UPDATE" in sql

    db.scalar.return_value = None
    with pytest.raises(HTTPException) as exc_info:
        svc.lock_user_for_subscription_management(db, user_id=999)
    assert exc_info.value.status_code == status.HTTP_404_NOT_FOUND


# TERMS THAT HAVE ENDED BUT THE RENEWAL WORKER HASN'T CAUGHT UP WITH YET
# The worker runs every 30 seconds at best. Until it does, the ended term is still Active, so every change works out the
# current term first (find_current_term).

ENDED = datetime(2026, 4, 20, 9, 0, tzinfo=timezone.utc)   # three and a half hours before NOW


def ended_term(**overrides):
    return make_subscription(start_date=datetime(2026, 3, 20, 9, 0, tzinfo=timezone.utc), end_date=ENDED, **overrides)


def patch_rollover(monkeypatch, user, subscription, plan, *, plans=()):
    # What the database would do: find the active row, and start each new term as a new row
    patch_current(monkeypatch, user, subscription, plan)
    created = []

    def create_row(db, *, user_id, plan, start_date):
        row = make_subscription(subscription_id=200 + len(created), user_id=user_id, plan_id=plan.id,
                                start_date=start_date, end_date=svc.calculate_term_end(start_date, plan))
        created.append(row)
        return row

    monkeypatch.setattr(svc, "start_subscription_term", create_row)
    monkeypatch.setattr(svc, "_configured_free_plan", lambda db: make_plan(**FREE))
    by_id = {p.id: p for p in plans}
    monkeypatch.setattr(svc, "_configured_plan", lambda db, plan_id: by_id[plan_id])
    return created


def audit_settings(db):
    return [call.args[0].text for call in db.connection.return_value.execute.call_args_list]


def test_find_current_term_rolls_over_an_ended_term_as_the_system(monkeypatch):
    db = MagicMock(spec=Session)
    db.info = {"audit_user_id": 42}
    old = ended_term()
    created = patch_rollover(monkeypatch, make_user(), old, make_plan())

    current, plan = svc.find_current_term(db, user_id=42, now=NOW)

    assert old.status_id == SubscriptionStatusEnum.EXPIRED.database_id
    assert old.end_date == ENDED
    assert current is created[0]
    assert (current.start_date, current.end_date, current.plan_id) == (ENDED, svc.add_months(ENDED, 1), 2)
    # Logged as the renewal, not as whatever the student was doing: app.user_id cleared, then put back
    assert audit_settings(db) == [
        "SELECT set_config('app.user_id', '', true)",
        "SELECT set_config('app.user_id', :user_id, true)",
    ]


def test_find_current_term_leaves_a_current_term_alone(monkeypatch):
    db = MagicMock(spec=Session)
    current = make_subscription()
    created = patch_rollover(monkeypatch, make_user(), current, make_plan())

    assert svc.find_current_term(db, user_id=42, now=NOW) == (current, make_plan())
    assert created == []
    db.connection.assert_not_called()


def test_cancel_after_the_term_ended_cancels_the_renewed_term(monkeypatch):
    db = MagicMock(spec=Session)
    old = ended_term()
    created = patch_rollover(monkeypatch, make_user(), old, make_plan())
    db.scalar.return_value = ENDED   # the page still had the old term's id

    with pytest.raises(HTTPException) as exc_info:
        svc.cancel_paid_subscription(db, user_id=42, subscription_id=100, now=NOW)

    # The old term renewed rather than being cancelled, and the student is told to refresh
    assert exc_info.value.status_code == status.HTTP_409_CONFLICT
    assert "moved to a new term since this page was loaded" in exc_info.value.detail
    assert (old.status_id, old.cancelled_at) == (SubscriptionStatusEnum.EXPIRED.database_id, None)
    db.commit.assert_not_called()

    # With the renewed term's id, the cancellation lands on it and it runs to its own end
    [renewed] = created
    monkeypatch.setattr(svc, "find_active_subscription_with_plan", lambda db, user_id, for_update: (renewed, make_plan()))
    response = svc.cancel_paid_subscription(db, user_id=42, subscription_id=renewed.id, now=NOW)

    assert (renewed.cancelled_at, renewed.end_date) == (NOW, svc.add_months(ENDED, 1))
    assert (response.id, response.cancels_at_period_end) == (renewed.id, True)


def test_downgrade_after_the_term_ended_waits_for_the_renewed_term(monkeypatch):
    db = MagicMock(spec=Session)
    premium, standard = make_plan(**PREMIUM_MONTHLY), make_plan()
    old = ended_term(plan_id=3)
    created = patch_rollover(monkeypatch, make_user(), old, premium, plans=[standard])

    response = svc.change_subscription_plan(db, user_id=42, new_plan_id=2, now=NOW)

    [renewed] = created
    assert old.scheduled_plan_id is None
    assert (renewed.plan_id, renewed.scheduled_plan_id) == (3, 2)
    assert (response.id, response.plan_name, response.scheduled_plan_id) == (renewed.id, "Premium", 2)
    db.commit.assert_called_once_with()


def test_upgrade_after_the_term_ended_does_not_stretch_the_old_term(monkeypatch):
    db = MagicMock(spec=Session)
    standard, premium = make_plan(), make_plan(**PREMIUM_ANNUAL)
    old = ended_term(scheduled_plan_id=4)   # a change to annual Standard was waiting
    db.get.return_value = make_plan(**STANDARD_ANNUAL)
    created = patch_rollover(monkeypatch, make_user(), old, standard, plans=[premium])

    response = svc.change_subscription_plan(db, user_id=42, new_plan_id=5, now=NOW)

    renewed, upgraded = created
    assert (old.status_id, old.end_date) == (SubscriptionStatusEnum.EXPIRED.database_id, ENDED)
    # The scheduled change took effect when the old term ended; the upgrade then replaces that term
    assert (renewed.plan_id, renewed.start_date) == (4, ENDED)
    assert (renewed.status_id, renewed.end_date) == (SubscriptionStatusEnum.CANCELLED.database_id, NOW)
    assert (upgraded.plan_id, upgraded.start_date, response.id) == (5, NOW, upgraded.id)


def test_resume_after_a_cancelled_term_ended_is_too_late(monkeypatch):
    db = MagicMock(spec=Session)
    old = ended_term(cancelled_at=ENDED - timedelta(days=3))
    created = patch_rollover(monkeypatch, make_user(), old, make_plan())
    db.scalar.return_value = ENDED

    with pytest.raises(HTTPException) as exc_info:
        svc.resume_subscription(db, user_id=42, subscription_id=100, now=NOW)

    # The cancellation already took effect: the student is on Free, and the cancelled term stays cancelled
    assert exc_info.value.status_code == status.HTTP_409_CONFLICT
    assert "moved to a new term" in exc_info.value.detail
    [free] = created
    assert free.plan_id == 1
    assert (old.status_id, old.cancelled_at) == (SubscriptionStatusEnum.CANCELLED.database_id, ENDED - timedelta(days=3))


@pytest.mark.parametrize(("cancelled_at", "ended_as"), [
    (None, SubscriptionStatusEnum.EXPIRED),
    (ENDED - timedelta(days=3), SubscriptionStatusEnum.CANCELLED),
])
def test_ending_a_term_that_already_ran_out_keeps_its_end_date(cancelled_at, ended_as):
    # e.g. an admin deactivates the account before the worker has closed the term
    term = ended_term(cancelled_at=cancelled_at)

    svc.cancel_subscription_row(term, cancelled_at=NOW)

    assert (term.status_id, term.end_date, term.cancelled_at) == (ended_as.database_id, ENDED, cancelled_at)


def test_catch_up_does_nothing_while_the_term_is_current(monkeypatch):
    db = MagicMock(spec=Session)
    lock = Mock()
    monkeypatch.setattr(svc, "find_active_subscription_with_plan", lambda db, user_id, for_update: (make_subscription(), make_plan()))
    monkeypatch.setattr(svc, "lock_user_for_subscription_management", lock)

    svc.catch_up_ended_term(db, user_id=42, now=NOW)

    lock.assert_not_called()
    db.commit.assert_not_called()


def test_catch_up_rolls_over_an_ended_term_and_commits(monkeypatch):
    db = MagicMock(spec=Session)
    db.info = {}
    old = ended_term()
    created = patch_rollover(monkeypatch, make_user(), old, make_plan())

    svc.catch_up_ended_term(db, user_id=42, now=NOW)

    assert old.status_id == SubscriptionStatusEnum.EXPIRED.database_id
    assert len(created) == 1
    db.commit.assert_called_once_with()


@pytest.mark.parametrize("user", [make_user(is_active=False), make_user(role=UserRoleEnum.TEACHER)])
def test_catch_up_leaves_ineligible_users_to_the_worker(monkeypatch, user):
    # The worker ends their subscription; it must not be renewed
    db = MagicMock(spec=Session)
    old = ended_term()
    created = patch_rollover(monkeypatch, user, old, make_plan())

    svc.catch_up_ended_term(db, user_id=42, now=NOW)

    assert created == []
    assert old.status_id == SubscriptionStatusEnum.ACTIVE.database_id


def test_locked_active_subscription_is_reloaded():
    db = MagicMock(spec=Session)
    db.execute.return_value.all.return_value = []

    svc.find_active_subscription_with_plan(db, user_id=42, for_update=True)
    assert db.execute.call_args.args[0].get_execution_options()["populate_existing"] is True

    svc.find_active_subscription_with_plan(db, user_id=42, for_update=False)
    assert "populate_existing" not in db.execute.call_args.args[0].get_execution_options()