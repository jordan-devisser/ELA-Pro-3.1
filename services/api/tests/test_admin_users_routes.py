from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, Mock

import pytest
from fastapi import HTTPException, status
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.api.routes.admin_users as routes
import app.main as main
from app.core.auth import get_current_user
from app.db.session import get_db
from app.schemas.admin_users import (
    FetchedSubscriptionSummaryResponse,
    FetchedUserSummaryResponse,
    PreregisterUserRequest,
    SubscriptionPlanResponse,
)
from app.schemas.me import SubscriptionStatusEnum, UserRoleEnum


BASE_URL = "/api/v1/admin/users"


@pytest.fixture
def api(monkeypatch):
    db = MagicMock(spec=Session)

    current = Mock()
    current.user = NS(
        id=99,
        role_id=UserRoleEnum.ADMIN.database_id,
    )

    original_overrides = main.app.dependency_overrides.copy()
    main.app.dependency_overrides.clear()
    main.app.dependency_overrides[get_db] = lambda: db
    main.app.dependency_overrides[get_current_user] = lambda: current

    # Prevent background workers from starting in TestClient.
    monkeypatch.setattr(main.settings, "environment", "test")

    try:
        with TestClient(main.app) as client:
            yield NS(client=client, db=db, current=current)
    finally:
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(original_overrides)


@pytest.mark.parametrize(
    ("role", "role_id"),
    [
        ("teacher", 2),
        ("admin", 3),
    ],
)
def test_preregister_endpoint_returns_created_user(
    api,
    monkeypatch,
    role,
    role_id,
):
    created_user = NS(
        id=123,
        email=f"{role}@example.com",
        first_name="Ada",
        last_name="Lovelace",
        role_id=role_id,
        is_active=True,
    )
    service = Mock(return_value=created_user)
    monkeypatch.setattr(routes, "preregister_user", service)

    payload = {
        "email": f"{role}@example.com",
        "first_name": "  Ada  ",
        "last_name": "  Lovelace  ",
        "role": role,
    }

    response = api.client.post(BASE_URL, json=payload)

    assert response.status_code == status.HTTP_201_CREATED
    assert response.json() == {
        "id": 123,
        "email": f"{role}@example.com",
        "first_name": "Ada",
        "last_name": "Lovelace",
        "role_id": role_id,
        "role": role,
        "is_active": True,
        "entra_identity_linked": False,
    }

    service.assert_called_once()
    arguments = service.call_args.kwargs

    assert arguments["db"] is api.db
    assert arguments["created_by_user_id"] == 99

    request = arguments["request"]
    assert isinstance(request, PreregisterUserRequest)
    assert request.first_name == "Ada"
    assert request.last_name == "Lovelace"
    assert request.role.value == role


@pytest.mark.parametrize(
    "actual_role",
    [UserRoleEnum.STUDENT, UserRoleEnum.TEACHER],
)
def test_preregister_endpoint_requires_admin_role(
    api,
    monkeypatch,
    actual_role,
):
    service = Mock()
    monkeypatch.setattr(routes, "preregister_user", service)
    api.current.user.role_id = actual_role.database_id

    response = api.client.post(
        BASE_URL,
        json={
            "email": "teacher@example.com",
            "first_name": "Ada",
            "last_name": "Lovelace",
            "role": "teacher",
        },
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN
    service.assert_not_called()


def test_preregister_endpoint_requires_authentication(
    api,
    monkeypatch,
):
    service = Mock()
    monkeypatch.setattr(routes, "preregister_user", service)

    # Removing this override restores the real bearer-token dependency.
    main.app.dependency_overrides.pop(get_current_user)

    response = api.client.post(
        BASE_URL,
        json={
            "email": "teacher@example.com",
            "first_name": "Ada",
            "last_name": "Lovelace",
            "role": "teacher",
        },
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED
    assert response.headers["www-authenticate"] == "Bearer"
    service.assert_not_called()


@pytest.mark.parametrize(
    "payload",
    [
        {
            "email": "teacher@example.com",
            "first_name": "Ada",
            "last_name": "Lovelace",
            "role": "student",
        },
        {
            "email": "not-an-email",
            "first_name": "Ada",
            "last_name": "Lovelace",
            "role": "teacher",
        },
        {
            "email": "teacher@example.com",
            "first_name": "   ",
            "last_name": "Lovelace",
            "role": "teacher",
        },
        {
            "email": "teacher@example.com",
            "first_name": "Ada",
            "last_name": "x" * 51,
            "role": "admin",
        },
        {
            "email": "teacher@example.com",
            "first_name": "Ada",
            "role": "teacher",
        },
    ],
)
def test_invalid_request_never_calls_service(
    api,
    monkeypatch,
    payload,
):
    service = Mock()
    monkeypatch.setattr(routes, "preregister_user", service)

    response = api.client.post(BASE_URL, json=payload)

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
    service.assert_not_called()


def test_preregister_endpoint_preserves_service_http_error(
    api,
    monkeypatch,
):
    service = Mock(
        side_effect=HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="sentinel-detail",
        )
    )
    monkeypatch.setattr(routes, "preregister_user", service)

    response = api.client.post(
        BASE_URL,
        json={
            "email": "teacher@example.com",
            "first_name": "Ada",
            "last_name": "Lovelace",
            "role": "teacher",
        },
    )

    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.json() == {
        "detail": "sentinel-detail"
    }

def test_list_users_endpoint_returns_all_users(
    api,
    monkeypatch,
):
    timestamp = datetime(
        2026,
        1,
        2,
        3,
        4,
        5,
        tzinfo=timezone.utc,
    )

    student = FetchedUserSummaryResponse(
        id=123,
        email="student@example.com",
        first_name="Ada",
        last_name="Lovelace",
        role_id=1,
        role="student",
        is_active=True,
        entra_identity_linked=True,
        created_at=timestamp,
        updated_at=timestamp,
        subscription=FetchedSubscriptionSummaryResponse(
            id=456,
            plan_id=2,
            plan_name="Starter",
            start_date=timestamp,
            end_date=datetime(2026, 2, 2, 3, 4, 5, tzinfo=timezone.utc),
            cancelled_at=None,
            status_name=SubscriptionStatusEnum.ACTIVE,
        ),
    )

    teacher = FetchedUserSummaryResponse(
        id=124,
        email="teacher@example.com",
        first_name="Grace",
        last_name="Hopper",
        role_id=2,
        role="teacher",
        is_active=True,
        entra_identity_linked=False,
        created_at=timestamp,
        updated_at=timestamp,
        subscription=None,
    )

    service = Mock(
        return_value=[student, teacher]
    )
    monkeypatch.setattr(
        routes,
        "list_users_for_admin",
        service,
    )

    response = api.client.get(BASE_URL)

    assert response.status_code == status.HTTP_200_OK

    assert response.json() == [
        {
            "id": 123,
            "email": "student@example.com",
            "first_name": "Ada",
            "last_name": "Lovelace",
            "role_id": 1,
            "role": "student",
            "is_active": True,
            "entra_identity_linked": True,
            "created_at": "2026-01-02T03:04:05Z",
            "updated_at": "2026-01-02T03:04:05Z",
            "subscription": {
                "id": 456,
                "plan_id": 2,
                "plan_name": "Starter",
                "start_date": (
                    "2026-01-02T03:04:05Z"
                ),
                "expires_at": None,
                "end_date": "2026-02-02T03:04:05Z",
                "cancelled_at": None,
                "cancels_at_period_end": False,
                "scheduled_plan_id": None,
                "status_name": "Active",
            },
        },
        {
            "id": 124,
            "email": "teacher@example.com",
            "first_name": "Grace",
            "last_name": "Hopper",
            "role_id": 2,
            "role": "teacher",
            "is_active": True,
            "entra_identity_linked": False,
            "created_at": "2026-01-02T03:04:05Z",
            "updated_at": "2026-01-02T03:04:05Z",
            "subscription": None,
        },
    ]

    service.assert_called_once_with(db=api.db)

def test_list_users_endpoint_returns_empty_array(
    api,
    monkeypatch,
):
    service = Mock(return_value=[])
    monkeypatch.setattr(
        routes,
        "list_users_for_admin",
        service,
    )

    response = api.client.get(BASE_URL)

    assert response.status_code == status.HTTP_200_OK
    assert response.json() == []
    service.assert_called_once_with(db=api.db)


@pytest.mark.parametrize(
    "actual_role",
    [UserRoleEnum.STUDENT, UserRoleEnum.TEACHER],
)
def test_list_users_endpoint_requires_admin_role(
    api,
    monkeypatch,
    actual_role,
):
    service = Mock()
    monkeypatch.setattr(
        routes,
        "list_users_for_admin",
        service,
    )
    api.current.user.role_id = actual_role.database_id

    response = api.client.get(BASE_URL)

    assert response.status_code == status.HTTP_403_FORBIDDEN
    service.assert_not_called()


def test_list_users_endpoint_requires_authentication(
    api,
    monkeypatch,
):
    service = Mock()
    monkeypatch.setattr(
        routes,
        "list_users_for_admin",
        service,
    )

    # Restore the real bearer-token dependency.
    main.app.dependency_overrides.pop(get_current_user)

    response = api.client.get(BASE_URL)

    assert response.status_code == status.HTTP_401_UNAUTHORIZED
    assert response.headers["www-authenticate"] == "Bearer"
    service.assert_not_called()


def make_subscription_response(
    *,
    subscription_id=456,
    plan_id=2,
    plan_name="Starter",
    status_name=SubscriptionStatusEnum.ACTIVE,
):
    timestamp = datetime(
        2026, 10, 28, 6, 0, tzinfo=timezone.utc
    )
    return FetchedSubscriptionSummaryResponse(
        id=subscription_id,
        plan_id=plan_id,
        plan_name=plan_name,
        start_date=timestamp,
        end_date=datetime(2026, 11, 28, 6, 0, tzinfo=timezone.utc),
        cancelled_at=None,
        status_name=status_name,
    )


def make_user_response(
    *,
    user_id=123,
    role=UserRoleEnum.STUDENT,
    is_active=True,
    subscription=None,
):
    timestamp = datetime(
        2026, 10, 28, 6, 0, tzinfo=timezone.utc
    )
    return FetchedUserSummaryResponse(
        id=user_id,
        email="student@example.com",
        first_name="Ada",
        last_name="Lovelace",
        role_id=role.database_id,
        role=role,
        is_active=is_active,
        entra_identity_linked=True,
        created_at=timestamp,
        updated_at=timestamp,
        subscription=subscription,
    )


def test_get_user_endpoint_calls_service(api, monkeypatch):
    expected = make_user_response()
    service = Mock(return_value=expected)
    monkeypatch.setattr(routes, "get_user_for_admin", service)

    response = api.client.get(f"{BASE_URL}/123")

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["id"] == 123
    assert response.json()["role"] == "student"
    service.assert_called_once_with(db=api.db, user_id=123)


def test_get_user_subscriptions_endpoint_calls_service(
    api,
    monkeypatch,
):
    expected = [make_subscription_response()]
    service = Mock(return_value=expected)
    monkeypatch.setattr(
        routes,
        "list_user_subscriptions_for_admin",
        service,
    )

    response = api.client.get(
        f"{BASE_URL}/123/subscriptions"
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.json()[0]["id"] == 456
    assert response.json()[0]["status_name"] == "Active"
    service.assert_called_once_with(db=api.db, user_id=123)


def test_update_active_state_endpoint_calls_service(
    api,
    monkeypatch,
):
    expected = make_user_response(is_active=False)
    service = Mock(return_value=expected)
    monkeypatch.setattr(
        routes,
        "set_user_active_state",
        service,
    )

    response = api.client.patch(
        f"{BASE_URL}/123/active-state",
        json={"is_active": False},
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["is_active"] is False
    service.assert_called_once_with(
        db=api.db,
        user_id=123,
        is_active=False,
        updated_by_user_id=99,
    )


def test_update_role_endpoint_calls_service(api, monkeypatch):
    expected = make_user_response(role=UserRoleEnum.TEACHER)
    service = Mock(return_value=expected)
    monkeypatch.setattr(routes, "change_user_role", service)

    response = api.client.patch(
        f"{BASE_URL}/123/role",
        json={"role": "teacher"},
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["role"] == "teacher"
    service.assert_called_once_with(
        db=api.db,
        user_id=123,
        new_role=UserRoleEnum.TEACHER,
        updated_by_user_id=99,
    )


def test_create_subscription_endpoint_calls_service(
    api,
    monkeypatch,
):
    expected = make_subscription_response()
    service = Mock(return_value=expected)
    monkeypatch.setattr(routes, "create_subscription", service)

    response = api.client.post(
        f"{BASE_URL}/123/subscriptions",
        json={"plan_id": 2},
    )

    assert response.status_code == status.HTTP_201_CREATED
    assert response.json()["plan_id"] == 2
    service.assert_called_once_with(
        db=api.db,
        user_id=123,
        plan_id=2,
    )


def test_cancel_subscription_endpoint_calls_service(
    api,
    monkeypatch,
):
    # The subscription keeps running to the end of its term
    expected = make_subscription_response().model_copy(
        update={"cancelled_at": datetime(2026, 11, 1, tzinfo=timezone.utc), "cancels_at_period_end": True}
    )
    service = Mock(return_value=expected)
    monkeypatch.setattr(routes, "cancel_subscription", service)

    response = api.client.post(
        f"{BASE_URL}/123/subscriptions/456/cancel"
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["status_name"] == "Active"
    assert response.json()["cancels_at_period_end"] is True
    service.assert_called_once_with(
        db=api.db,
        user_id=123,
        subscription_id=456,
    )


def test_resume_subscription_endpoint_calls_service(api, monkeypatch):
    service = Mock(return_value=make_subscription_response())
    monkeypatch.setattr(routes, "resume_subscription", service)

    response = api.client.post(
        f"{BASE_URL}/123/subscriptions/456/resume"
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["cancels_at_period_end"] is False
    service.assert_called_once_with(
        db=api.db,
        user_id=123,
        subscription_id=456,
    )


def test_change_plan_endpoint_calls_service(api, monkeypatch):
    expected = make_subscription_response(
        plan_id=3,
        plan_name="Pro",
    )
    service = Mock(return_value=expected)
    monkeypatch.setattr(
        routes,
        "change_subscription_plan",
        service,
    )

    response = api.client.post(
        f"{BASE_URL}/123/subscriptions/change-plan",
        json={"plan_id": 3},
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["plan_name"] == "Pro"
    service.assert_called_once_with(
        db=api.db,
        user_id=123,
        new_plan_id=3,
    )


def test_list_subscription_plans_endpoint_calls_service(
    api,
    monkeypatch,
):
    plan = SubscriptionPlanResponse(
        id=2,
        name="Standard",
        price=Decimal("9.99"),
        billing_interval="month",
        interval_count=1,
        submissions_per_month=30,
        reviews_per_month=0,
        extra_review_price=Decimal("9.99"),
        submission_history_limit=None,
        submission_history_months=12,
        detailed_feedback=True,
        tier=1,
        is_active=True,
    )
    service = Mock(return_value=[plan])
    monkeypatch.setattr(
        routes,
        "list_active_subscription_plans",
        service,
    )

    response = api.client.get(
        "/api/v1/admin/subscription-plans"
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.json() == [
        {
            "id": 2,
            "name": "Standard",
            "price": "9.99",
            "billing_interval": "month",
            "interval_count": 1,
            "submissions_per_month": 30,
            "reviews_per_month": 0,
            "extra_review_price": "9.99",
            "submission_history_limit": None,
            "submission_history_months": 12,
            "detailed_feedback": True,
            "tier": 1,
            "is_active": True,
        }
    ]
    service.assert_called_once_with(db=api.db)


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("GET", f"{BASE_URL}/123", None),
        ("GET", f"{BASE_URL}/123/subscriptions", None),
        (
            "PATCH",
            f"{BASE_URL}/123/active-state",
            {"is_active": False},
        ),
        (
            "PATCH",
            f"{BASE_URL}/123/role",
            {"role": "teacher"},
        ),
        (
            "POST",
            f"{BASE_URL}/123/subscriptions",
            {"plan_id": 2},
        ),
        (
            "POST",
            f"{BASE_URL}/123/subscriptions/456/cancel",
            None,
        ),
        (
            "POST",
            f"{BASE_URL}/123/subscriptions/456/resume",
            None,
        ),
        (
            "POST",
            f"{BASE_URL}/123/subscriptions/change-plan",
            {"plan_id": 3},
        ),
        (
            "GET",
            "/api/v1/admin/subscription-plans",
            None,
        ),
    ],
)
@pytest.mark.parametrize(
    "actual_role",
    [UserRoleEnum.STUDENT, UserRoleEnum.TEACHER],
)
def test_management_endpoints_require_admin_role(
    api,
    method,
    path,
    payload,
    actual_role,
):
    api.current.user.role_id = actual_role.database_id

    response = api.client.request(
        method,
        path,
        json=payload,
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("GET", f"{BASE_URL}/123", None),
        ("GET", f"{BASE_URL}/123/subscriptions", None),
        (
            "PATCH",
            f"{BASE_URL}/123/active-state",
            {"is_active": False},
        ),
        (
            "PATCH",
            f"{BASE_URL}/123/role",
            {"role": "teacher"},
        ),
        (
            "POST",
            f"{BASE_URL}/123/subscriptions",
            {"plan_id": 2},
        ),
        (
            "POST",
            f"{BASE_URL}/123/subscriptions/456/cancel",
            None,
        ),
        (
            "POST",
            f"{BASE_URL}/123/subscriptions/456/resume",
            None,
        ),
        (
            "POST",
            f"{BASE_URL}/123/subscriptions/change-plan",
            {"plan_id": 3},
        ),
        (
            "GET",
            "/api/v1/admin/subscription-plans",
            None,
        ),
    ],
)
def test_management_endpoints_require_authentication(
    api,
    method,
    path,
    payload,
):
    main.app.dependency_overrides.pop(get_current_user)

    response = api.client.request(
        method,
        path,
        json=payload,
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        (
            "PATCH",
            f"{BASE_URL}/123/active-state",
            {},
        ),
        (
            "PATCH",
            f"{BASE_URL}/123/role",
            {"role": "owner"},
        ),
        (
            "POST",
            f"{BASE_URL}/123/subscriptions",
            {"plan_id": 0},
        ),
        (
            "POST",
            f"{BASE_URL}/123/subscriptions/change-plan",
            {},
        ),
    ],
)
def test_management_endpoints_reject_invalid_bodies(
    api,
    method,
    path,
    payload,
):
    response = api.client.request(
        method,
        path,
        json=payload,
    )

    assert response.status_code == (
        status.HTTP_422_UNPROCESSABLE_ENTITY
    )


def test_management_endpoint_preserves_service_http_error(
    api,
    monkeypatch,
):
    service = Mock(
        side_effect=HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="sentinel-detail",
        )
    )
    monkeypatch.setattr(routes, "create_subscription", service)

    response = api.client.post(
        f"{BASE_URL}/123/subscriptions",
        json={"plan_id": 2},
    )

    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.json() == {
        "detail": "sentinel-detail"
    }
