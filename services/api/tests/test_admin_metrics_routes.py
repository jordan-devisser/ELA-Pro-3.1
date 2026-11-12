from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, Mock

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.api.routes.admin_metrics as routes
import app.main as main
from app.core.auth import get_current_user
from app.db.session import get_db
from app.schemas.me import UserRoleEnum


BASE_URL = "/api/v1/admin/metrics"
NOW = datetime(2026, 11, 13, tzinfo=timezone.utc)


@pytest.fixture
def api(monkeypatch):
    db = MagicMock(spec=Session)

    current = Mock()
    current.user = NS(
        id=99,
        role_id=UserRoleEnum.ADMIN.database_id,
    )

    original_overrides = (
        main.app.dependency_overrides.copy()
    )

    main.app.dependency_overrides.clear()
    main.app.dependency_overrides[get_db] = lambda: db
    main.app.dependency_overrides[
        get_current_user
    ] = lambda: current

    monkeypatch.setattr(
        main.settings,
        "environment",
        "test",
    )

    try:
        with TestClient(main.app) as client:
            yield NS(
                client=client,
                db=db,
                current=current,
            )
    finally:
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(
            original_overrides
        )


def example_payload():
    return {
        "generated_at": NOW,
        "currency": "AUD",
        "period": {
            "timezone": "UTC",
            "months": 6,
            "window_days": 30,
            "window_start": datetime(
                2026,
                10,
                14,
                tzinfo=timezone.utc,
            ),
            "window_end": NOW,
        },
        "overview": {
            "total_students": 45,
            "total_teachers": 4,
            "active_subscriptions": 40,
            "mrr_aud": Decimal("18400.00"),
            "new_signups": 8,
            "churn_rate_percent": 2.1,
            "churn_change_percentage_points": -0.4,
        },
        "series": [
            {
                "month": "2026-11-01",
                "exam_active_students": 31,
                "mrr_aud": Decimal("18400.00"),
                "disputed_responses": 9,
            }
        ],
        "key_metrics": {
            "average_exam_completion_seconds": 4912,
            "submissions_per_active_student_per_week": 3.2,
            "average_band_score": 6.6,
            "dispute_rate_percent": 0.7,
            "resolution_rate_percent": 89.0,
            "nps_score": None,
        },
        "unavailable_metrics": ["nps_score"],
    }


def test_admin_can_fetch_metrics(
    api,
    monkeypatch,
):
    service = Mock(return_value=example_payload())

    monkeypatch.setattr(
        routes,
        "build_admin_dashboard_metrics",
        service,
    )

    response = api.client.get(
        BASE_URL,
        params={
            "months": 6,
            "window_days": 30,
        },
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.headers["cache-control"] == (
        "private, max-age=60"
    )

    body = response.json()

    assert body["overview"]["mrr_aud"] == "18400.00"
    assert body["series"][0]["exam_active_students"] == 31

    assert (
        body["key_metrics"][
            "average_exam_completion_seconds"
        ]
        == 4912
    )

    assert body["key_metrics"]["nps_score"] is None

    service.assert_called_once_with(
        api.db,
        months=6,
        window_days=30,
    )


@pytest.mark.parametrize(
    "role",
    [
        UserRoleEnum.STUDENT,
        UserRoleEnum.TEACHER,
    ],
)
def test_non_admin_cannot_fetch_metrics(
    api,
    monkeypatch,
    role,
):
    service = Mock()

    monkeypatch.setattr(
        routes,
        "build_admin_dashboard_metrics",
        service,
    )

    api.current.user.role_id = role.database_id

    response = api.client.get(BASE_URL)

    assert response.status_code == (
        status.HTTP_403_FORBIDDEN
    )

    service.assert_not_called()


@pytest.mark.parametrize(
    "params",
    [
        {"months": 0},
        {"months": 25},
        {"window_days": 6},
        {"window_days": 366},
    ],
)
def test_invalid_query_ranges_are_rejected(
    api,
    monkeypatch,
    params,
):
    service = Mock()

    monkeypatch.setattr(
        routes,
        "build_admin_dashboard_metrics",
        service,
    )

    response = api.client.get(
        BASE_URL,
        params=params,
    )

    assert response.status_code == (
        status.HTTP_422_UNPROCESSABLE_ENTITY
    )

    service.assert_not_called()