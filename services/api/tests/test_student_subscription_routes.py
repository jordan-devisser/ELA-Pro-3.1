from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, Mock

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.api.routes.student_subscriptions as routes
import app.main as main
from app.core.auth import get_current_user
from app.db.session import get_db
from app.schemas.admin_users import (
    FetchedSubscriptionSummaryResponse,
    SubscriptionPlanResponse,
)
from app.schemas.me import SubscriptionStatusEnum, UserRoleEnum


NOW = datetime(2026, 4, 20, tzinfo=timezone.utc)
EXPIRES = datetime(2026, 5, 20, tzinfo=timezone.utc)
BASE = "/api/v1/student/me/subscriptions"


def make_subscription_response(
    *,
    subscription_id=100,
    plan_id=2,
    plan_name="Starter",
    expires_at=EXPIRES,
):
    return FetchedSubscriptionSummaryResponse(
        id=subscription_id,
        plan_id=plan_id,
        plan_name=plan_name,
        start_date=NOW,
        expires_at=expires_at,
        end_date=EXPIRES,
        cancelled_at=None,
        status_name=SubscriptionStatusEnum.ACTIVE,
    )


@pytest.fixture
def api(monkeypatch):
    db = MagicMock(spec=Session)
    current = Mock()
    current.user = NS(
        id=42,
        role_id=UserRoleEnum.STUDENT.database_id,
    )

    original_overrides = main.app.dependency_overrides.copy()
    main.app.dependency_overrides.clear()
    main.app.dependency_overrides[get_db] = lambda: db
    main.app.dependency_overrides[get_current_user] = lambda: current
    monkeypatch.setattr(main.settings, "environment", "test")

    try:
        with TestClient(main.app) as client:
            yield NS(client=client, db=db, current=current)
    finally:
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(original_overrides)


def test_current_subscription_endpoint_uses_authenticated_student(api, monkeypatch):
    expected = make_subscription_response()
    service = Mock(return_value=expected)
    monkeypatch.setattr(routes, "get_current_subscription_for_student", service)

    response = api.client.get(BASE + "/current")

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["expires_at"] == EXPIRES.isoformat().replace("+00:00", "Z")
    service.assert_called_once_with(api.db, student_id=42)


def test_usage_endpoint_returns_this_months_usage(api, monkeypatch):
    usage = Mock()
    service = Mock(return_value=usage)
    build = Mock(return_value={
        "subscription_id": 100, "plan_id": 2, "plan_name": "Standard", "billing_interval": "month",
        "term_start": NOW, "term_end": EXPIRES, "cancels_at_period_end": False, "scheduled_plan_id": None,
        "usage_period_start": NOW, "usage_period_end": EXPIRES,
        "submissions": {"used": 3, "limit": 30},
        "reviews": {"used": 0, "limit": 0, "included": 0, "extra_purchased": 0, "can_buy_extra": True, "extra_price": "9.99"},
        "history": {"visible_exams": None, "visible_months": 12},
        "detailed_feedback": True,
    })
    monkeypatch.setattr(routes, "get_plan_usage", service)
    monkeypatch.setattr(routes, "build_usage_response", build)

    response = api.client.get(BASE + "/usage")

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["submissions"] == {"used": 3, "limit": 30}
    assert response.json()["usage_period_end"] == "2026-05-20T00:00:00Z"
    service.assert_called_once_with(api.db, student_id=42)
    build.assert_called_once_with(usage)
    api.db.commit.assert_called_once()   # keeps a term rolled over while working out the usage


def test_usage_endpoint_without_active_subscription(api, monkeypatch):
    monkeypatch.setattr(routes, "get_plan_usage", Mock(side_effect=routes.NoActiveSubscriptionError()))

    assert api.client.get(BASE + "/usage").status_code == status.HTTP_500_INTERNAL_SERVER_ERROR


def test_subscription_history_endpoint_uses_authenticated_student(api, monkeypatch):
    expected = [make_subscription_response()]
    service = Mock(return_value=expected)
    monkeypatch.setattr(routes, "list_visible_subscription_history", service)

    response = api.client.get(BASE)

    assert response.status_code == status.HTTP_200_OK
    assert [item["id"] for item in response.json()] == [100]
    service.assert_called_once_with(api.db, user_id=42)


def test_active_plan_endpoint_calls_filtered_plan_service(api, monkeypatch):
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
    monkeypatch.setattr(routes, "list_active_subscription_plans", service)

    response = api.client.get("/api/v1/student/subscription-plans")

    assert response.status_code == status.HTTP_200_OK
    assert response.json()[0]["name"] == "Standard"
    service.assert_called_once_with(api.db)


def test_change_plan_endpoint_uses_authenticated_user_id(api, monkeypatch):
    expected = make_subscription_response(
        subscription_id=200,
        plan_id=3,
        plan_name="Pro",
    )
    service = Mock(return_value=expected)
    monkeypatch.setattr(routes, "change_subscription_plan", service)

    response = api.client.post(
        BASE + "/change-plan",
        json={"plan_id": 3},
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["plan_name"] == "Pro"
    service.assert_called_once_with(
        api.db,
        user_id=42,
        new_plan_id=3,
    )


def test_change_plan_endpoint_validates_plan_id(api, monkeypatch):
    service = Mock()
    monkeypatch.setattr(routes, "change_subscription_plan", service)

    response = api.client.post(
        BASE + "/change-plan",
        json={"plan_id": 0},
    )

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
    service.assert_not_called()


def test_cancel_endpoint_uses_authenticated_student_id(api, monkeypatch):
    # The subscription keeps running to the end of its term
    expected = make_subscription_response().model_copy(update={"cancelled_at": NOW, "cancels_at_period_end": True})
    service = Mock(return_value=expected)
    monkeypatch.setattr(routes, "cancel_paid_subscription", service)

    response = api.client.post(BASE + "/100/cancel")

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["plan_name"] == "Starter"
    assert response.json()["cancels_at_period_end"] is True
    service.assert_called_once_with(
        api.db,
        user_id=42,
        subscription_id=100,
    )


def test_resume_endpoint_uses_authenticated_student_id(api, monkeypatch):
    service = Mock(return_value=make_subscription_response())
    monkeypatch.setattr(routes, "resume_subscription", service)

    response = api.client.post(BASE + "/100/resume")

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["cancels_at_period_end"] is False
    service.assert_called_once_with(
        api.db,
        user_id=42,
        subscription_id=100,
    )


@pytest.mark.parametrize(
    ("method", "path", "json"),
    [
        ("GET", BASE + "/current", None),
        ("GET", BASE, None),
        ("GET", "/api/v1/student/subscription-plans", None),
        ("POST", BASE + "/change-plan", {"plan_id": 2}),
        ("POST", BASE + "/100/cancel", None),
        ("POST", BASE + "/100/resume", None),
        ("GET", BASE + "/usage", None),
    ],
)
def test_subscription_endpoints_reject_non_students(api, method, path, json):
    api.current.user.role_id = UserRoleEnum.TEACHER.database_id

    response = api.client.request(method, path, json=json)

    assert response.status_code == status.HTTP_403_FORBIDDEN
