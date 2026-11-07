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
):
    return NS(
        id=plan_id,
        name=name,
        billing_interval=billing_interval,
        interval_count=interval_count,
        is_active=is_active,
        price=price,
    )


def make_subscription(
    *,
    subscription_id=100,
    user_id=42,
    plan_id=2,
    status_value=SubscriptionStatusEnum.ACTIVE,
    start_date=datetime(2026, 1, 6, 15, 45, tzinfo=timezone.utc),
    end_date=datetime(2026, 2, 6, 15, 45, tzinfo=timezone.utc),
    cancelled_at=None,
):
    return NS(
        id=subscription_id,
        user_id=user_id,
        plan_id=plan_id,
        status_id=status_value.database_id,
        start_date=start_date,
        end_date=end_date,
        cancelled_at=cancelled_at,
    )


def integrity_error():
    return IntegrityError("statement", {}, RuntimeError("constraint"))


@pytest.mark.parametrize(
    ("start_date", "interval_count", "expected"),
    [
        (
            datetime(2026, 2, 6, 23, 59, tzinfo=timezone.utc),
            1,
            datetime(2026, 3, 6, tzinfo=timezone.utc),
        ),
        (
            datetime(2027, 1, 31, 9, 0, tzinfo=timezone.utc),
            1,
            datetime(2027, 2, 28, tzinfo=timezone.utc),
        ),
        (
            datetime(2028, 1, 31, 9, 0, tzinfo=timezone.utc),
            1,
            datetime(2028, 2, 29, tzinfo=timezone.utc),
        ),
        (
            datetime(2026, 2, 28, tzinfo=timezone.utc),
            1,
            datetime(2026, 3, 28, tzinfo=timezone.utc),
        ),
        (
            datetime(2026, 12, 31, 1, 0, tzinfo=timezone.utc),
            2,
            datetime(2027, 2, 28, tzinfo=timezone.utc),
        ),
        (
            datetime(
                2026,
                2,
                6,
                10,
                0,
                tzinfo=timezone(timedelta(hours=10)),
            ),
            1,
            datetime(2026, 3, 6, tzinfo=timezone.utc),
        ),
    ],
)
def test_calculate_subscription_expiry_uses_calendar_months(
    start_date,
    interval_count,
    expected,
):
    assert svc.calculate_subscription_expires_at(
        start_date,
        plan_name="Starter",
        billing_interval="month",
        interval_count=interval_count,
    ) == expected

@pytest.mark.parametrize(
    ("start_date", "expected"),
    [
        (datetime(2026, 5, 5, 9, 30, tzinfo=timezone.utc), datetime(2026, 6, 5, 9, 30, tzinfo=timezone.utc)),
        (datetime(2027, 1, 31, 9, 0, tzinfo=timezone.utc), datetime(2027, 2, 28, 9, 0, tzinfo=timezone.utc)),
        (datetime(2028, 1, 31, 9, 0, tzinfo=timezone.utc), datetime(2028, 2, 29, 9, 0, tzinfo=timezone.utc)),
        (datetime(2026, 12, 15, 23, 59, tzinfo=timezone.utc), datetime(2027, 1, 15, 23, 59, tzinfo=timezone.utc)),
        (
            datetime(2026, 2, 6, 10, 0, tzinfo=timezone(timedelta(hours=10))),
            datetime(2026, 3, 6, 0, 0, tzinfo=timezone.utc),
        ),
    ],
)
def test_add_subscription_month_keeps_time_of_day_and_clamps_short_months(start_date, expected):
    assert svc.add_subscription_month(start_date) == expected


def test_add_subscription_month_rejects_naive_datetime():
    with pytest.raises(svc.SubscriptionConfigurationError):
        svc.add_subscription_month(datetime(2026, 5, 5, 9, 30))


def test_create_subscription_row_ends_one_subscription_month_later():
    db = MagicMock()

    row = svc._create_subscription_row(
        db,
        user_id=42,
        plan_id=2,
        start_date=datetime(2027, 1, 31, 9, 0, tzinfo=timezone.utc),
    )

    assert row.start_date == datetime(2027, 1, 31, 9, 0, tzinfo=timezone.utc)
    assert row.end_date == datetime(2027, 2, 28, 9, 0, tzinfo=timezone.utc)
    db.add.assert_called_once_with(row)

def test_calculate_subscription_expiry_returns_none_for_free():
    assert svc.calculate_subscription_expires_at(
        datetime(2026, 1, 1),
        plan_name=svc.FREE_PLAN_NAME,
        billing_interval="month",
        interval_count=1,
    ) is None


@pytest.mark.parametrize(
    ("start_date", "billing_interval", "interval_count", "message"),
    [
        (
            datetime(2026, 1, 1),
            "month",
            1,
            "timezone-aware",
        ),
        (
            datetime(2026, 1, 1, tzinfo=timezone.utc),
            "year",
            1,
            "Unsupported subscription billing interval",
        ),
        (
            datetime(2026, 1, 1, tzinfo=timezone.utc),
            "month",
            0,
            "interval_count must be positive",
        ),
    ],
)
def test_calculate_subscription_expiry_rejects_invalid_configuration(
    start_date,
    billing_interval,
    interval_count,
    message,
):
    with pytest.raises(svc.SubscriptionConfigurationError, match=message):
        svc.calculate_subscription_expires_at(
            start_date,
            plan_name="Starter",
            billing_interval=billing_interval,
            interval_count=interval_count,
        )


def test_build_subscription_response_includes_runtime_expiry():
    subscription = make_subscription()
    plan = make_plan()

    response = svc.build_subscription_response(subscription, plan)

    assert response.id == subscription.id
    assert response.plan_name == "Starter"
    assert response.expires_at == datetime(
        2026,
        2,
        6,
        tzinfo=timezone.utc,
    )
    assert response.status_name is SubscriptionStatusEnum.ACTIVE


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
    subscription = make_subscription()
    plan = make_plan()
    monkeypatch.setattr(
        svc,
        "find_active_subscription_with_plan",
        lambda db, user_id, for_update: (subscription, plan),
    )

    response = svc.get_current_subscription_for_student(db, student_id=42)

    assert response.id == subscription.id
    assert response.expires_at == datetime(2026, 2, 6, tzinfo=timezone.utc)


def test_get_current_subscription_rejects_missing_active_row(monkeypatch):
    db = MagicMock(spec=Session)
    monkeypatch.setattr(
        svc,
        "find_active_subscription_with_plan",
        lambda db, user_id, for_update: None,
    )

    with pytest.raises(HTTPException) as exc_info:
        svc.get_current_subscription_for_student(db, student_id=42)

    assert exc_info.value.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR


def test_visible_history_maps_rows_and_filters_free_history():
    db = MagicMock(spec=Session)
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


def test_visible_history_returns_not_found_for_unknown_user():
    db = MagicMock(spec=Session)
    db.scalar.return_value = None

    with pytest.raises(HTTPException) as exc_info:
        svc.list_visible_subscription_history(db, user_id=999)

    assert exc_info.value.status_code == status.HTTP_404_NOT_FOUND
    db.execute.assert_not_called()


def test_change_plan_cancels_old_and_creates_new_atomically(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user()
    current = make_subscription()
    current_plan = make_plan()
    new_plan = make_plan(plan_id=3, name="Pro", price=19.99)
    replacement = make_subscription(
        subscription_id=200,
        plan_id=3,
        start_date=NOW,
    )
    create = Mock(return_value=replacement)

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
    monkeypatch.setattr(svc, "_create_subscription_row", create)

    response = svc.change_subscription_plan(
        db,
        user_id=42,
        new_plan_id=3,
        actor_user_id=99,
        now=NOW,
    )

    assert current.status_id == SubscriptionStatusEnum.CANCELLED.database_id
    assert current.cancelled_at == NOW
    assert current.end_date == NOW
    create.assert_called_once_with(
        db,
        user_id=42,
        plan_id=3,
        start_date=NOW,
    )
    assert response.id == 200
    assert response.plan_name == "Pro"
    db.flush.assert_called_once_with()
    db.commit.assert_called_once_with()
    statement, params = db.execute.call_args.args
    assert "set_config" in str(statement)
    assert params == {"actor_id": "99"}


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
            actor_user_id=99,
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
            actor_user_id=99,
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
            actor_user_id=99,
        )

    assert exc_info.value.status_code == status.HTTP_409_CONFLICT


def test_change_plan_rolls_back_integrity_error(monkeypatch):
    db = MagicMock(spec=Session)
    db.commit.side_effect = integrity_error()
    user = make_user()
    current = make_subscription()
    current_plan = make_plan()
    new_plan = make_plan(plan_id=3, name="Pro")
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
        "_create_subscription_row",
        lambda *args, **kwargs: replacement,
    )

    with pytest.raises(HTTPException) as exc_info:
        svc.change_subscription_plan(
            db,
            user_id=42,
            new_plan_id=3,
            actor_user_id=99,
            now=NOW,
        )

    assert exc_info.value.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    db.rollback.assert_called_once_with()


def test_cancel_paid_subscription_replaces_it_with_free(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user()
    current = make_subscription()
    paid_plan = make_plan()
    free_plan = make_plan(plan_id=1, name="Free", price=0)
    replacement = make_subscription(
        subscription_id=201,
        plan_id=1,
        start_date=NOW,
    )
    create = Mock(return_value=replacement)

    monkeypatch.setattr(
        svc,
        "lock_user_for_subscription_management",
        lambda db, user_id: user,
    )
    monkeypatch.setattr(
        svc,
        "find_active_subscription_with_plan",
        lambda db, user_id, for_update: (current, paid_plan),
    )
    monkeypatch.setattr(svc, "_configured_free_plan", lambda db: free_plan)
    monkeypatch.setattr(svc, "_create_subscription_row", create)

    response = svc.cancel_paid_subscription(
        db,
        user_id=42,
        subscription_id=100,
        actor_user_id=42,
        now=NOW,
    )

    assert current.status_id == SubscriptionStatusEnum.CANCELLED.database_id
    assert current.cancelled_at == NOW
    assert response.id == 201
    assert response.plan_name == "Free"
    assert response.expires_at is None
    create.assert_called_once_with(
        db,
        user_id=42,
        plan_id=1,
        start_date=NOW,
    )
    db.commit.assert_called_once_with()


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
            actor_user_id=42,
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
            actor_user_id=42,
        )

    assert exc_info.value.status_code == expected_status


def test_reconcile_creates_free_for_active_student_without_subscription(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user()
    free_plan = make_plan(plan_id=1, name="Free", price=0)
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
    monkeypatch.setattr(svc, "_create_subscription_row", create)

    result = svc.reconcile_user_subscription(db, user_id=42, now=NOW)

    assert result == svc.SubscriptionReconciliationResult(created_free=True)
    create.assert_called_once_with(
        db,
        user_id=42,
        plan_id=1,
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

    def create_row(db, *, user_id, plan_id, start_date):
        row = make_subscription(
            subscription_id=200 + len(created),
            user_id=user_id,
            plan_id=plan_id,
            start_date=start_date,
            end_date=svc.add_subscription_month(start_date),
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
    monkeypatch.setattr(svc, "_create_subscription_row", create_row)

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
    free_plan = make_plan(plan_id=1, name="Free", price=0)
    current = make_subscription(
        plan_id=1,
        start_date=datetime(2026, 3, 20, 12, 30, tzinfo=timezone.utc),
        end_date=NOW,
    )
    create = Mock(return_value=make_subscription(plan_id=1, start_date=NOW, end_date=svc.add_subscription_month(NOW)))
    monkeypatch.setattr(svc, "lock_user_for_subscription_management", lambda db, user_id: user)
    monkeypatch.setattr(svc, "find_active_subscription_with_plan", lambda db, user_id, for_update: (current, free_plan))
    monkeypatch.setattr(svc, "_create_subscription_row", create)

    result = svc.reconcile_user_subscription(db, user_id=42, now=NOW)

    assert result == svc.SubscriptionReconciliationResult(renewed_periods=1)
    assert current.status_id == SubscriptionStatusEnum.EXPIRED.database_id
    assert current.end_date == NOW
    create.assert_called_once_with(db, user_id=42, plan_id=1, start_date=NOW)

def test_reconcile_leaves_current_free_and_not_yet_due_paid_unchanged(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user()
    current = make_subscription(start_date=NOW, end_date=svc.add_subscription_month(NOW))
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
    free_plan = make_plan(plan_id=1, name="Free", price=0)
    expected = make_subscription(plan_id=1, start_date=NOW)
    create = Mock(return_value=expected)
    monkeypatch.setattr(
        svc,
        "find_active_subscription_with_plan",
        lambda db, user_id, for_update: None,
    )
    monkeypatch.setattr(svc, "_configured_free_plan", lambda db: free_plan)
    monkeypatch.setattr(svc, "_create_subscription_row", create)

    assert svc.create_free_subscription(
        db,
        user_id=42,
        start_date=NOW,
    ) is expected
    create.assert_called_once_with(
        db,
        user_id=42,
        plan_id=1,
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

    renewed = make_subscription(start_date=NOW)
    expiry = datetime(2026, 5, 20, tzinfo=timezone.utc)
    svc.expire_subscription_row(renewed, expired_at=expiry)
    assert renewed.status_id == SubscriptionStatusEnum.EXPIRED.database_id
    assert renewed.end_date == expiry
    assert renewed.cancelled_at is None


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
