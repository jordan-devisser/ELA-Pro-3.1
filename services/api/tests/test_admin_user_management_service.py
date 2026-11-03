from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, Mock

import pytest
from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import app.services.admin_users as service
from app.models.tables import Subscriptions
from app.schemas.admin_users import (
    FetchedSubscriptionSummaryResponse,
    FetchedUserSummaryResponse,
)
from app.schemas.me import (
    SubscriptionStatusEnum,
    UserRoleEnum,
)


NOW = datetime(2026, 10, 28, 6, 0, tzinfo=timezone.utc)
STARTED = NOW - timedelta(days=10)


def integrity_error(constraint_name=None):
    return IntegrityError(
        statement="UPDATE ...",
        params={},
        orig=NS(diag=NS(constraint_name=constraint_name)),
    )


def make_user(
    *,
    user_id=123,
    role=UserRoleEnum.STUDENT,
    is_active=True,
):
    return NS(
        id=user_id,
        email="student@example.com",
        first_name="Ada",
        last_name="Lovelace",
        role_id=role.database_id,
        is_active=is_active,
        created_at=STARTED,
        updated_at=STARTED,
        updated_by=None,
    )


def make_subscription(
    *,
    subscription_id=456,
    user_id=123,
    plan_id=2,
    subscription_status=SubscriptionStatusEnum.ACTIVE,
    started_at=STARTED,
):
    return NS(
        id=subscription_id,
        user_id=user_id,
        plan_id=plan_id,
        status_id=subscription_status.database_id,
        started_at=started_at,
        ended_at=None,
        cancelled_at=None,
    )


def make_user_response(
    *,
    is_active=True,
    role=UserRoleEnum.STUDENT,
    subscription=None,
):
    return FetchedUserSummaryResponse(
        id=123,
        email="student@example.com",
        first_name="Ada",
        last_name="Lovelace",
        role_id=role.database_id,
        role=role,
        is_active=is_active,
        entra_identity_linked=True,
        created_at=STARTED,
        updated_at=NOW,
        subscription=subscription,
    )


def make_subscription_response(
    *,
    subscription_id=456,
    plan_id=2,
    plan_name="Starter",
    subscription_status=SubscriptionStatusEnum.ACTIVE,
):
    expires_at = (
        None
        if plan_name == "Free"
        else datetime(2026, 11, 18, tzinfo=timezone.utc)
    )
    return FetchedSubscriptionSummaryResponse(
        id=subscription_id,
        plan_id=plan_id,
        plan_name=plan_name,
        started_at=STARTED,
        expires_at=expires_at,
        ended_at=None,
        cancelled_at=None,
        status_name=subscription_status,
    )


def make_summary_row(
    *,
    role_id=UserRoleEnum.STUDENT.database_id,
    subscription_status_id=(
        SubscriptionStatusEnum.ACTIVE.database_id
    ),
    include_subscription=True,
):
    return {
        "id": 123,
        "email": "student@example.com",
        "first_name": "Ada",
        "last_name": "Lovelace",
        "role_id": role_id,
        "is_active": True,
        "entra_identity_linked": True,
        "created_at": STARTED,
        "updated_at": NOW,
        "subscription_id": 456 if include_subscription else None,
        "subscription_plan_id": 2,
        "subscription_plan_name": "Starter",
        "subscription_billing_interval": "month",
        "subscription_interval_count": 1,
        "subscription_status_id": subscription_status_id,
        "subscription_started_at": STARTED,
        "subscription_ended_at": None,
        "subscription_cancelled_at": None,
    }


def patch_status_configuration(monkeypatch):
    monkeypatch.setattr(
        service,
        "_configured_subscription_status",
        lambda db, subscription_status: NS(
            id=subscription_status.database_id
        ),
    )


def assert_audit_actor(db, actor_id):
    statement, params = db.execute.call_args.args
    assert str(statement) == (
        "SELECT set_config('app.user_id', :actor_id, true)"
    )
    assert params == {"actor_id": str(actor_id)}


def patch_subscription_lifecycle(monkeypatch, *, user, current):
    monkeypatch.setattr(
        service,
        "lock_user_for_subscription_management",
        lambda db, user_id: user,
    )
    monkeypatch.setattr(
        service,
        "find_active_subscription_with_plan",
        lambda db, user_id, for_update: current,
    )


def test_set_active_state_deactivates_user_and_subscription(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user()
    subscription = make_subscription()
    plan = NS(id=2, name="Starter")
    expected = make_user_response(is_active=False)
    patch_subscription_lifecycle(
        monkeypatch,
        user=user,
        current=(subscription, plan),
    )
    monkeypatch.setattr(
        service,
        "get_user_for_admin",
        lambda db, user_id: expected,
    )

    result = service.set_user_active_state(
        db=db,
        user_id=user.id,
        is_active=False,
        updated_by_user_id=99,
        now=NOW,
    )

    assert result is expected
    assert user.is_active is False
    assert user.updated_at == NOW
    assert user.updated_by == 99
    assert subscription.status_id == SubscriptionStatusEnum.CANCELLED.database_id
    assert subscription.cancelled_at == NOW
    assert subscription.ended_at == NOW
    db.commit.assert_called_once_with()
    assert_audit_actor(db, 99)


def test_set_active_state_reactivation_creates_free(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user(is_active=False)
    expected = make_user_response(is_active=True)
    create_free = Mock()
    patch_subscription_lifecycle(monkeypatch, user=user, current=None)
    monkeypatch.setattr(service, "create_free_subscription", create_free)
    monkeypatch.setattr(
        service,
        "get_user_for_admin",
        lambda db, user_id: expected,
    )

    result = service.set_user_active_state(
        db=db,
        user_id=user.id,
        is_active=True,
        updated_by_user_id=99,
        now=NOW,
    )

    assert result is expected
    assert user.is_active is True
    create_free.assert_called_once_with(db, user_id=user.id, started_at=NOW)
    db.commit.assert_called_once_with()


def test_set_active_state_noop_does_not_commit(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user()
    current = (make_subscription(), NS(id=2, name="Starter"))
    expected = make_user_response()
    patch_subscription_lifecycle(monkeypatch, user=user, current=current)
    monkeypatch.setattr(
        service,
        "get_user_for_admin",
        lambda db, user_id: expected,
    )

    assert service.set_user_active_state(
        db=db,
        user_id=user.id,
        is_active=True,
        updated_by_user_id=99,
        now=NOW,
    ) is expected
    db.execute.assert_not_called()
    db.commit.assert_not_called()


def test_set_active_state_rolls_back_integrity_error(monkeypatch):
    db = MagicMock(spec=Session)
    db.commit.side_effect = integrity_error()
    user = make_user(is_active=False)
    patch_subscription_lifecycle(monkeypatch, user=user, current=None)
    monkeypatch.setattr(service, "create_free_subscription", Mock())

    with pytest.raises(HTTPException) as exc_info:
        service.set_user_active_state(
            db=db,
            user_id=user.id,
            is_active=True,
            updated_by_user_id=99,
            now=NOW,
        )

    assert exc_info.value.detail == "Unable to update user active state"
    db.rollback.assert_called_once_with()


def test_change_role_rejects_admin_user(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user(role=UserRoleEnum.ADMIN)
    monkeypatch.setattr(
        service,
        "lock_user_for_subscription_management",
        lambda db, user_id: user,
    )

    with pytest.raises(HTTPException) as exc_info:
        service.change_user_role(
            db=db,
            user_id=user.id,
            new_role=UserRoleEnum.STUDENT,
            updated_by_user_id=99,
        )

    assert exc_info.value.status_code == status.HTTP_409_CONFLICT
    assert exc_info.value.detail == "Administrator users cannot have their role changed"


def test_change_role_student_to_teacher_cancels_subscription(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user()
    subscription = make_subscription()
    expected = make_user_response(role=UserRoleEnum.TEACHER, subscription=None)
    patch_subscription_lifecycle(
        monkeypatch,
        user=user,
        current=(subscription, NS(id=2, name="Starter")),
    )
    monkeypatch.setattr(
        service,
        "_configured_role",
        lambda db, role: NS(id=role.database_id),
    )
    monkeypatch.setattr(
        service,
        "get_user_for_admin",
        lambda db, user_id: expected,
    )

    result = service.change_user_role(
        db=db,
        user_id=user.id,
        new_role=UserRoleEnum.TEACHER,
        updated_by_user_id=99,
        now=NOW,
    )

    assert result is expected
    assert user.is_active is True
    assert user.role_id == UserRoleEnum.TEACHER.database_id
    assert subscription.status_id == SubscriptionStatusEnum.CANCELLED.database_id
    assert subscription.cancelled_at == NOW
    db.commit.assert_called_once_with()


def test_change_role_teacher_to_student_creates_free(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user(role=UserRoleEnum.TEACHER)
    expected = make_user_response(role=UserRoleEnum.STUDENT)
    create_free = Mock()
    patch_subscription_lifecycle(monkeypatch, user=user, current=None)
    monkeypatch.setattr(
        service,
        "_configured_role",
        lambda db, role: NS(id=role.database_id),
    )
    monkeypatch.setattr(service, "create_free_subscription", create_free)
    monkeypatch.setattr(
        service,
        "get_user_for_admin",
        lambda db, user_id: expected,
    )

    result = service.change_user_role(
        db=db,
        user_id=user.id,
        new_role=UserRoleEnum.STUDENT,
        updated_by_user_id=99,
        now=NOW,
    )

    assert result is expected
    assert user.role_id == UserRoleEnum.STUDENT.database_id
    create_free.assert_called_once_with(db, user_id=user.id, started_at=NOW)
    assert_audit_actor(db, 99)
    db.commit.assert_called_once_with()


def test_change_role_noop_does_not_commit(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user(role=UserRoleEnum.TEACHER)
    expected = make_user_response(role=UserRoleEnum.TEACHER)
    patch_subscription_lifecycle(monkeypatch, user=user, current=None)
    monkeypatch.setattr(
        service,
        "_configured_role",
        lambda db, role: NS(id=role.database_id),
    )
    monkeypatch.setattr(
        service,
        "get_user_for_admin",
        lambda db, user_id: expected,
    )

    assert service.change_user_role(
        db=db,
        user_id=user.id,
        new_role=UserRoleEnum.TEACHER,
        updated_by_user_id=99,
    ) is expected
    db.commit.assert_not_called()


def test_change_role_rolls_back_integrity_error(monkeypatch):
    db = MagicMock(spec=Session)
    db.commit.side_effect = integrity_error()
    user = make_user(role=UserRoleEnum.TEACHER)
    patch_subscription_lifecycle(monkeypatch, user=user, current=None)
    monkeypatch.setattr(
        service,
        "_configured_role",
        lambda db, role: NS(id=role.database_id),
    )
    monkeypatch.setattr(service, "create_free_subscription", Mock())

    with pytest.raises(HTTPException) as exc_info:
        service.change_user_role(
            db=db,
            user_id=user.id,
            new_role=UserRoleEnum.STUDENT,
            updated_by_user_id=99,
            now=NOW,
        )

    assert exc_info.value.detail == "Unable to change user role"
    db.rollback.assert_called_once_with()


@pytest.mark.parametrize(
    ("role", "is_active", "detail"),
    [
        (
            UserRoleEnum.TEACHER,
            True,
            "Only Student users can hold subscriptions",
        ),
        (
            UserRoleEnum.ADMIN,
            True,
            "Only Student users can hold subscriptions",
        ),
        (
            UserRoleEnum.STUDENT,
            False,
            "Inactive users may not hold subscriptions",
        ),
    ],
)
def test_create_subscription_rejects_ineligible_user(
    monkeypatch,
    role,
    is_active,
    detail,
):
    db = MagicMock(spec=Session)
    user = make_user(role=role, is_active=is_active)
    monkeypatch.setattr(
        service,
        "_lock_user_for_management",
        lambda db, user_id: user,
    )

    with pytest.raises(HTTPException) as exc_info:
        service.create_subscription(
            db=db,
            user_id=user.id,
            plan_id=2,
            created_by_user_id=99,
        )

    assert exc_info.value.status_code == status.HTTP_409_CONFLICT
    assert exc_info.value.detail == detail
    db.add.assert_not_called()


def test_create_subscription_rejects_inactive_plan(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user()
    monkeypatch.setattr(
        service,
        "_lock_user_for_management",
        lambda db, user_id: user,
    )
    monkeypatch.setattr(
        service,
        "_configured_plan",
        lambda db, plan_id: NS(id=plan_id, is_active=False),
    )

    with pytest.raises(HTTPException) as exc_info:
        service.create_subscription(
            db=db,
            user_id=user.id,
            plan_id=2,
            created_by_user_id=99,
        )

    assert exc_info.value.status_code == status.HTTP_409_CONFLICT
    assert exc_info.value.detail == (
        "This subscription plan is inactive"
    )


def test_create_subscription_rejects_existing_active_subscription(
    monkeypatch,
):
    db = MagicMock(spec=Session)
    user = make_user()
    monkeypatch.setattr(
        service,
        "_lock_user_for_management",
        lambda db, user_id: user,
    )
    monkeypatch.setattr(
        service,
        "_configured_plan",
        lambda db, plan_id: NS(id=plan_id, is_active=True),
    )
    patch_status_configuration(monkeypatch)
    monkeypatch.setattr(
        service,
        "_find_active_subscription",
        lambda db, user_id: make_subscription(),
    )

    with pytest.raises(HTTPException) as exc_info:
        service.create_subscription(
            db=db,
            user_id=user.id,
            plan_id=2,
            created_by_user_id=99,
        )

    assert exc_info.value.status_code == status.HTTP_409_CONFLICT
    assert exc_info.value.detail == (
        "The user already has an active subscription"
    )


def test_create_subscription_writes_active_subscription(monkeypatch):
    db = MagicMock(spec=Session)
    user = make_user()
    expected = make_subscription_response()
    monkeypatch.setattr(
        service,
        "_lock_user_for_management",
        lambda db, user_id: user,
    )
    monkeypatch.setattr(
        service,
        "_configured_plan",
        lambda db, plan_id: NS(id=plan_id, is_active=True),
    )
    patch_status_configuration(monkeypatch)
    monkeypatch.setattr(
        service,
        "_find_active_subscription",
        lambda db, user_id: None,
    )
    monkeypatch.setattr(
        service,
        "_subscription_response",
        lambda db, subscription: expected,
    )

    result = service.create_subscription(
        db=db,
        user_id=user.id,
        plan_id=2,
        created_by_user_id=99,
        now=NOW,
    )

    assert result is expected
    subscription = db.add.call_args.args[0]
    assert isinstance(subscription, Subscriptions)
    assert subscription.user_id == user.id
    assert subscription.plan_id == 2
    assert subscription.status_id == (
        SubscriptionStatusEnum.ACTIVE.database_id
    )
    assert subscription.started_at == NOW
    assert subscription.ended_at is None
    assert subscription.cancelled_at is None
    assert_audit_actor(db, 99)
    db.commit.assert_called_once_with()


def test_create_subscription_rolls_back_integrity_error(monkeypatch):
    db = MagicMock(spec=Session)
    db.commit.side_effect = integrity_error()
    user = make_user()
    monkeypatch.setattr(
        service,
        "_lock_user_for_management",
        lambda db, user_id: user,
    )
    monkeypatch.setattr(
        service,
        "_configured_plan",
        lambda db, plan_id: NS(id=plan_id, is_active=True),
    )
    patch_status_configuration(monkeypatch)
    monkeypatch.setattr(
        service,
        "_find_active_subscription",
        lambda db, user_id: None,
    )

    with pytest.raises(HTTPException) as exc_info:
        service.create_subscription(
            db=db,
            user_id=user.id,
            plan_id=2,
            created_by_user_id=99,
            now=NOW,
        )

    assert exc_info.value.detail == "Unable to create subscription"
    db.rollback.assert_called_once_with()


def test_cancel_subscription_delegates_to_shared_service(monkeypatch):
    db = MagicMock(spec=Session)
    expected = make_subscription_response(plan_id=1, plan_name="Free")
    shared_service = Mock(return_value=expected)
    monkeypatch.setattr(service, "cancel_paid_subscription", shared_service)

    result = service.cancel_subscription(
        db=db,
        user_id=123,
        subscription_id=456,
        cancelled_by_user_id=99,
        now=NOW,
    )

    assert result is expected
    shared_service.assert_called_once_with(
        db,
        user_id=123,
        subscription_id=456,
        actor_user_id=99,
        now=NOW,
    )


def test_change_plan_delegates_to_shared_service(monkeypatch):
    db = MagicMock(spec=Session)
    expected = make_subscription_response(plan_id=3, plan_name="Pro")
    shared_service = Mock(return_value=expected)
    monkeypatch.setattr(service, "change_plan_for_user", shared_service)

    result = service.change_subscription_plan(
        db=db,
        user_id=123,
        new_plan_id=3,
        changed_by_user_id=99,
        now=NOW,
    )

    assert result is expected
    shared_service.assert_called_once_with(
        db,
        user_id=123,
        new_plan_id=3,
        actor_user_id=99,
        now=NOW,
    )


def test_history_and_plan_lists_delegate_to_shared_services(monkeypatch):
    db = MagicMock(spec=Session)
    history = [make_subscription_response()]
    plans = [NS(id=1, name="Free")]
    history_service = Mock(return_value=history)
    plan_service = Mock(return_value=plans)
    monkeypatch.setattr(
        service,
        "list_visible_subscription_history",
        history_service,
    )
    monkeypatch.setattr(
        service,
        "list_configured_active_plans",
        plan_service,
    )

    assert service.list_user_subscriptions_for_admin(db, 123) is history
    assert service.list_active_subscription_plans(db) is plans
    history_service.assert_called_once_with(db, user_id=123)
    plan_service.assert_called_once_with(db)


def test_get_user_for_admin_maps_single_row():
    db = MagicMock(spec=Session)
    result = MagicMock()
    result.mappings.return_value.one_or_none.return_value = (
        make_summary_row()
    )
    db.execute.return_value = result

    response = service.get_user_for_admin(db, 123)

    assert response == make_user_response(
        subscription=make_subscription_response()
    )
    sql = str(db.execute.call_args.args[0])
    assert "WHERE users.id" in sql


def test_get_user_for_admin_returns_not_found():
    db = MagicMock(spec=Session)
    result = MagicMock()
    result.mappings.return_value.one_or_none.return_value = None
    db.execute.return_value = result

    with pytest.raises(HTTPException) as exc_info:
        service.get_user_for_admin(db, 999)

    assert exc_info.value.status_code == status.HTTP_404_NOT_FOUND
    assert exc_info.value.detail == "User not found"


def test_user_summary_rejects_unknown_subscription_status():
    row = make_summary_row(subscription_status_id=999)

    with pytest.raises(HTTPException) as exc_info:
        service._user_summary_from_row(row)

    assert exc_info.value.status_code == 500
    assert exc_info.value.detail == (
        "A subscription has an unrecognised status ID"
    )


@pytest.mark.parametrize("role", list(UserRoleEnum))
def test_user_role_maps_every_supported_id(role):
    assert service._user_role(
        make_user(role=role)
    ) is role


def test_user_role_rejects_unknown_id():
    user = make_user()
    user.role_id = 999

    with pytest.raises(HTTPException) as exc_info:
        service._user_role(user)

    assert exc_info.value.status_code == 500
    assert exc_info.value.detail == (
        "The user has an unsupported role configuration"
    )


def test_configured_role_uses_enum_database_id():
    db = MagicMock(spec=Session)
    role_row = NS(id=UserRoleEnum.ADMIN.database_id)
    db.scalar.return_value = role_row

    assert service._configured_role(
        db,
        UserRoleEnum.ADMIN,
    ) is role_row
    params = db.scalar.call_args.args[0].compile().params
    assert UserRoleEnum.ADMIN.database_id in params.values()


def test_configured_role_rejects_missing_row():
    db = MagicMock(spec=Session)
    db.scalar.return_value = None

    with pytest.raises(HTTPException) as exc_info:
        service._configured_role(db, UserRoleEnum.ADMIN)

    assert exc_info.value.status_code == 500
    assert exc_info.value.detail == (
        "Database role ID not configured: 3"
    )


def test_configured_subscription_status_rejects_missing_row():
    db = MagicMock(spec=Session)
    db.scalar.return_value = None

    with pytest.raises(HTTPException) as exc_info:
        service._configured_subscription_status(
            db,
            SubscriptionStatusEnum.CANCELLED,
        )

    assert exc_info.value.status_code == 500
    assert exc_info.value.detail == (
        "Database subscription status ID is not configured: 2"
    )


def test_configured_subscription_status_uses_enum_database_id():
    db = MagicMock(spec=Session)
    status_row = NS(id=SubscriptionStatusEnum.ACTIVE.database_id)
    db.scalar.return_value = status_row

    assert service._configured_subscription_status(
        db,
        SubscriptionStatusEnum.ACTIVE,
    ) is status_row
    params = db.scalar.call_args.args[0].compile().params
    assert (
        SubscriptionStatusEnum.ACTIVE.database_id
        in params.values()
    )


def test_configured_plan_returns_not_found():
    db = MagicMock(spec=Session)
    db.scalar.return_value = None

    with pytest.raises(HTTPException) as exc_info:
        service._configured_plan(db, 999)

    assert exc_info.value.status_code == status.HTTP_404_NOT_FOUND
    assert exc_info.value.detail == (
        "Subscription plan not found with ID: 999"
    )


def test_configured_plan_returns_matching_plan():
    db = MagicMock(spec=Session)
    plan = NS(id=2)
    db.scalar.return_value = plan

    assert service._configured_plan(db, 2) is plan
    params = db.scalar.call_args.args[0].compile().params
    assert 2 in params.values()


def test_lock_user_uses_select_for_update():
    db = MagicMock(spec=Session)
    user = make_user()
    db.scalar.return_value = user

    assert service._lock_user_for_management(db, 123) is user
    sql = str(db.scalar.call_args.args[0])
    assert "WHERE users.id" in sql
    assert "FOR UPDATE" in sql


def test_lock_user_returns_not_found():
    db = MagicMock(spec=Session)
    db.scalar.return_value = None

    with pytest.raises(HTTPException) as exc_info:
        service._lock_user_for_management(db, 999)

    assert exc_info.value.status_code == status.HTTP_404_NOT_FOUND
    assert exc_info.value.detail == "User not found with id: 999"


@pytest.mark.parametrize(
    ("subscriptions", "expected"),
    [([], None), ([make_subscription()], 456)],
)
def test_find_active_subscription_locks_and_returns_one(
    subscriptions,
    expected,
):
    db = MagicMock(spec=Session)
    db.scalars.return_value.all.return_value = subscriptions

    result = service._find_active_subscription(
        db,
        user_id=123,
    )

    assert (result.id if result is not None else None) == expected
    sql = str(db.scalars.call_args.args[0])
    assert "subscriptions.status_id" in sql
    assert "LIMIT" in sql
    assert "FOR UPDATE" in sql


def test_find_active_subscription_rejects_duplicates():
    db = MagicMock(spec=Session)
    db.scalars.return_value.all.return_value = [
        make_subscription(subscription_id=1),
        make_subscription(subscription_id=2),
    ]

    with pytest.raises(HTTPException) as exc_info:
        service._find_active_subscription(
            db,
            user_id=123,
        )

    assert exc_info.value.status_code == 500
    assert "multiple active subscriptions" in exc_info.value.detail


def test_cancel_row_sets_status_and_satisfies_date_constraint():
    subscription = make_subscription(started_at=NOW)
    cancellation_time = NOW - timedelta(seconds=1)

    service.cancel_subscription_row(
        subscription,
        cancelled_at=cancellation_time,
    )

    assert subscription.status_id == (
        SubscriptionStatusEnum.CANCELLED.database_id
    )
    assert subscription.cancelled_at == cancellation_time
    assert subscription.ended_at == NOW + timedelta(microseconds=1)


def test_subscription_response_maps_plan_and_status():
    db = MagicMock(spec=Session)
    db.scalar.return_value = NS(
        id=2,
        name="Starter",
        billing_interval="month",
        interval_count=1,
    )
    subscription = make_subscription()

    result = service._subscription_response(db, subscription)

    assert result == make_subscription_response()


def test_subscription_response_rejects_missing_plan():
    db = MagicMock(spec=Session)
    db.scalar.return_value = None

    with pytest.raises(HTTPException) as exc_info:
        service._subscription_response(
            db,
            make_subscription(),
        )

    assert exc_info.value.status_code == 500
    assert exc_info.value.detail == (
        "The subscription plan was not recognised"
    )


def test_subscription_response_rejects_unknown_status():
    db = MagicMock(spec=Session)
    db.scalar.return_value = NS(
        id=2,
        name="Starter",
        billing_interval="month",
        interval_count=1,
    )
    subscription = make_subscription()
    subscription.status_id = 999

    with pytest.raises(HTTPException) as exc_info:
        service._subscription_response(db, subscription)

    assert exc_info.value.status_code == 500
    assert exc_info.value.detail == (
        "The subscription status was not recognised"
    )
