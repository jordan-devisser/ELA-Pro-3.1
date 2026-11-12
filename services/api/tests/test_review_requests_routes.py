from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.api.routes.review_requests as routes
import app.main as main
import app.services.review_requests as svc
from app.core.auth import get_current_user
from app.db.session import get_db
from app.schemas.me import UserRoleEnum
from app.schemas.review_requests import ReviewRequestStatus as Status
from app.services.subscription_usage import NoActiveSubscriptionError, QuotaExceededError

NOW = datetime(2026, 10, 26, tzinfo=timezone.utc)
URL = "/api/v1/student/me/submissions/100/review-request"

SUMMARY = svc.ReviewRequestSummary(
    submission_id=100, requested_at=NOW, status=Status.pending,
    task_1=svc.ReviewRequestTask(1, 1, Status.pending, "Check my coherence", None),
    task_2=svc.ReviewRequestTask(2, 2, Status.pending, None, None),
)


@pytest.fixture
def api(monkeypatch):
    db = MagicMock(spec=Session)
    current = Mock()
    current.user = NS(
        id=42,
        role_id=UserRoleEnum.STUDENT.database_id,
    )

    overrides = main.app.dependency_overrides.copy()
    main.app.dependency_overrides.clear()
    main.app.dependency_overrides[get_db] = lambda: db
    main.app.dependency_overrides[get_current_user] = lambda: current
    monkeypatch.setattr(main.settings, "environment", "test")

    try:
        with TestClient(main.app) as client:
            yield NS(client=client, db=db, current=current)
    finally:
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(overrides)


# REQUEST A REVIEW

@pytest.mark.parametrize("payload, comments", [
    ({"task_1_comment": "  Check my coherence  ", "task_2_comment": "   "}, ("Check my coherence", None)),
    ({}, (None, None)),
])
def test_request_review_trims_comments_and_commits(api, monkeypatch, payload, comments):
    service = Mock(return_value=SUMMARY)
    monkeypatch.setattr(routes, "request_review_for_student", service)

    response = api.client.post(URL, json=payload)

    assert response.status_code == 201
    assert response.json() == routes.ReviewRequestResponse.model_validate(SUMMARY).model_dump(mode="json")
    service.assert_called_once_with(
        api.db, student_id=42, submission_id=100,
        task_1_comment=comments[0], task_2_comment=comments[1], buy_extra=False,
    )
    api.db.commit.assert_called_once()
    api.db.rollback.assert_not_called()


def test_request_review_passes_buy_extra(api, monkeypatch):
    service = Mock(return_value=SUMMARY)
    monkeypatch.setattr(routes, "request_review_for_student", service)

    assert api.client.post(URL, json={"buy_extra": True}).status_code == 201
    assert service.call_args.kwargs["buy_extra"] is True


def test_request_review_over_allowance_returns_quota_exceeded(api, monkeypatch):
    error = QuotaExceededError(quota="reviews", used=1, limit=1, resets_at=NOW, extra_price=Decimal("9.99"))
    monkeypatch.setattr(routes, "request_review_for_student", Mock(side_effect=error))

    response = api.client.post(URL, json={})

    assert response.status_code == 403
    assert response.json()["detail"] == {
        "code": "quota_exceeded", "quota": "reviews",
        "message": "You've used all 1 teacher reviews on your plan this month.",
        "used": 1, "limit": 1, "resets_at": "2026-10-26T00:00:00Z",
        "can_buy_extra": True, "extra_price": "9.99",
    }
    api.db.rollback.assert_called_once()


def test_request_review_rejects_long_comment(api, monkeypatch):
    service = Mock()
    monkeypatch.setattr(routes, "request_review_for_student", service)

    response = api.client.post(URL, json={"task_1_comment": "x" * 1001})

    assert response.status_code == 422
    service.assert_not_called()


@pytest.mark.parametrize("error, status, code", [
    (svc.ReviewRequestSubmissionNotFoundError(), 404, None),
    (svc.ReviewRequestAlreadyExistsError(), 409, "review_already_requested"),
    (svc.ReviewRequestGradingPendingError(), 409, "grading_in_progress"),
    (svc.ReviewRequestUnavailableError("service unavailable"), 503, None),
    (NoActiveSubscriptionError(), 500, None),
])
def test_request_review_maps_errors(api, monkeypatch, error, status, code):
    monkeypatch.setattr(routes, "request_review_for_student", Mock(side_effect=error))

    response = api.client.post(URL, json={})

    assert response.status_code == status
    if code:
        assert response.json()["detail"]["code"] == code
    api.db.commit.assert_not_called()
    api.db.rollback.assert_called_once()


# CANCEL A REVIEW

def test_cancel_review_request_returns_no_content(api, monkeypatch):
    service = Mock(return_value=None)
    monkeypatch.setattr(routes, "cancel_review_request_for_student", service)

    response = api.client.delete(URL)

    assert response.status_code == 204
    assert response.content == b""
    service.assert_called_once_with(api.db, student_id=42, submission_id=100)
    api.db.commit.assert_called_once()


@pytest.mark.parametrize("error, status, code", [
    (svc.ReviewRequestSubmissionNotFoundError(), 404, None),
    (svc.ReviewRequestNotFoundError(), 404, None),
    (svc.ReviewRequestNotCancellableError(), 409, "review_in_progress"),
])
def test_cancel_review_request_maps_errors(api, monkeypatch, error, status, code):
    monkeypatch.setattr(routes, "cancel_review_request_for_student", Mock(side_effect=error))

    response = api.client.delete(URL)

    assert response.status_code == status
    if code:
        assert response.json()["detail"]["code"] == code
    api.db.commit.assert_not_called()
    api.db.rollback.assert_called_once()


# ACCESS

@pytest.mark.parametrize("method", ["POST", "DELETE"])
@pytest.mark.parametrize("role", [UserRoleEnum.TEACHER, UserRoleEnum.ADMIN])
def test_review_request_is_student_only(api, monkeypatch, method, role):
    api.current.user.role_id = role.database_id
    monkeypatch.setattr(routes, "request_review_for_student", Mock())
    monkeypatch.setattr(routes, "cancel_review_request_for_student", Mock())

    response = api.client.request(method, URL, json={} if method == "POST" else None)

    assert response.status_code == 403


@pytest.mark.parametrize("method", ["POST", "DELETE"])
def test_review_request_requires_authentication(api, monkeypatch, method):
    main.app.dependency_overrides.pop(get_current_user)
    monkeypatch.setattr(routes, "request_review_for_student", Mock())
    monkeypatch.setattr(routes, "cancel_review_request_for_student", Mock())

    response = api.client.request(method, URL, json={} if method == "POST" else None)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
