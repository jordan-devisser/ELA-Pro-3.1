from datetime import datetime, timezone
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
        task_1_comment=comments[0], task_2_comment=comments[1],
    )
    api.db.commit.assert_called_once()
    api.db.rollback.assert_not_called()


def test_request_review_rejects_long_comment(api, monkeypatch):
    service = Mock()
    monkeypatch.setattr(routes, "request_review_for_student", service)

    response = api.client.post(URL, json={"task_1_comment": "x" * 1001})

    assert response.status_code == 422
    service.assert_not_called()


@pytest.mark.parametrize("error, status, detail", [
    (svc.ReviewRequestSubmissionNotFoundError(), 404, "Submission not found"),
    (svc.ReviewRequestAlreadyExistsError(), 409, {
        "code": "review_already_requested",
        "message": "A teacher review has already been requested for this exam",
    }),
    (svc.ReviewRequestGradingPendingError(), 409, {
        "code": "grading_in_progress",
        "message": "This exam is still being graded.",
    }),
    (svc.ReviewRequestUnavailableError("No active teacher is available to review this exam"), 503,
     "No active teacher is available to review this exam"),
])
def test_request_review_maps_errors(api, monkeypatch, error, status, detail):
    monkeypatch.setattr(routes, "request_review_for_student", Mock(side_effect=error))

    response = api.client.post(URL, json={})

    assert response.status_code == status
    assert response.json()["detail"] == detail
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


@pytest.mark.parametrize("error, status, detail", [
    (svc.ReviewRequestSubmissionNotFoundError(), 404, "Submission not found"),
    (svc.ReviewRequestNotFoundError(), 404, "No active review request for this exam"),
    (svc.ReviewRequestNotCancellableError(), 409, {
        "code": "review_in_progress",
        "message": "A teacher has already reviewed part of this exam, so the request can no longer be cancelled",
    }),
])
def test_cancel_review_request_maps_errors(api, monkeypatch, error, status, detail):
    monkeypatch.setattr(routes, "cancel_review_request_for_student", Mock(side_effect=error))

    response = api.client.delete(URL)

    assert response.status_code == status
    assert response.json()["detail"] == detail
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