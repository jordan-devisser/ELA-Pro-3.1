from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.api.routes.submissions as routes
import app.main as main
import app.services.submissions as svc
from app.core.auth import get_current_user
from app.db.session import get_db
from app.schemas.submission import (
    ExamType,
    SubmissionFinalizationReason as Reason,
)
from app.schemas.me import UserRoleEnum
from app.services.subscription_usage import NoActiveSubscriptionError, QuotaExceededError

NOW = datetime(2026, 10, 15, tzinfo=timezone.utc)
BASE = "/api/v1/student/me/submissions"

TASK = svc.PreparedSubmissionTask(
    task_id=11,
    task_type_id=1,
    task_type_name="Academic Task 1",
    task_number=1,
    instruction="Describe the chart",
    image_url=None,
    min_words=150,
    draft_text="Saved answer",
    word_count=2,
    server_saved_at=NOW,
)
TASK_2 = svc.PreparedSubmissionTask(**{
    **asdict(TASK),
    "task_id": 22,
    "task_type_id": 2,
    "task_type_name": "Academic Task 2",
    "task_number": 2,
    "min_words": 250,
})
EXAM = svc.PreparedSubmission(
    submission_id=100,
    exam_type=ExamType.academic,
    started_at=NOW,
    duration_seconds=3600,
    ends_at=NOW + timedelta(hours=1),
    task_1=TASK,
    task_2=TASK_2,
)
FINAL = svc.FinalizedSubmission(
    submission_id=100,
    submitted_at=NOW,
    finalization_reason=Reason.student_submitted,
    responses=(
        svc.FinalizedSubmissionTask(11, 1, 3, 2),
        svc.FinalizedSubmissionTask(22, 2, 4, 0),
    ),
)

# method, URL, request body, service name, service result, HTTP status
CASES = [
    (
        "POST", BASE, {"exam_type": " Academic "},
        "begin_submission_for_student", EXAM, 201,
    ),
    (
        "GET", BASE + "/current", None,
        "get_current_submission_for_student", EXAM, 200,
    ),
    (
        "GET", BASE + "/100/drafts/11", None,
        "get_submission_task_draft_for_student", TASK, 200,
    ),
    (
        "PATCH", BASE + "/100/drafts/11",
        {
            "draft_text": "New answer",
            "base_server_saved_at": NOW.isoformat(),
        },
        "autosave_submission_draft_for_student",
        svc.SavedSubmissionDraft(100, 11, 2, NOW), 200,
    ),
    (
        "POST", BASE + "/100/submit",
        {
            "drafts": [
                {"task_id": 11, "draft_text": "New answer"},
                {"task_id": 22},
            ],
        },
        "submit_submission_for_student", FINAL, 200,
    ),
]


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


def request(api, case):
    method, path, payload, *_ = case
    kwargs = {} if payload is None else {"json": payload}
    return api.client.request(method, path, **kwargs)


@pytest.mark.parametrize("index", range(5))
def test_endpoint_success_and_service_arguments(api, monkeypatch, index):
    case = CASES[index]
    service = Mock(return_value=case[4])
    monkeypatch.setattr(routes, case[3], service)

    response = request(api, case)

    assert response.status_code == case[5]
    model = (
        routes.SubmissionExamResponse,
        routes.SubmissionExamResponse,
        routes.SubmissionTaskDraftResponse,
        routes.SubmissionDraftAutosaveResponse,
        routes.SubmissionFinalizeResponse,
    )[index]
    assert response.json() == model(
        **asdict(case[4]),
    ).model_dump(mode="json")

    expected = {"student_id": 42}
    if index == 0:
        expected["exam_type"] = ExamType.academic
    if index in (2, 3, 4):
        expected["submission_id"] = 100
    if index in (2, 3):
        expected["task_id"] = 11
    if index == 3:
        expected.update(
            draft_text="New answer",
            base_server_saved_at=NOW,
        )
    if index == 4:
        expected["final_drafts_by_task_id"] = {
            11: "New answer",
            22: "",
        }

    service.assert_called_once_with(api.db, **expected)
    assert api.db.commit.call_count == (
        1 if index in (0, 3, 4) else 0
    )
    api.db.rollback.assert_not_called()


@pytest.mark.parametrize("index, error, status, expected_detail", [
    (
        0, svc.SubmissionAlreadyInProgressError(), 409,
        None,
    ),
    (
        0, svc.SubmissionPreparationUnavailableError("No active task"),
        503, None,
    ),
        (
        0, QuotaExceededError(quota="submissions", used=2, limit=2, resets_at=NOW), 403,
        {
            "code": "quota_exceeded",
            "quota": "submissions",
            "message": "You've used all 2 exams on your plan this month.",
            "used": 2,
            "limit": 2,
            "resets_at": "2026-10-15T00:00:00Z",
            "can_buy_extra": False,
            "extra_price": None,
        },
    ),
    (
        0, NoActiveSubscriptionError(), 500,
        None,
    ),
    (
        1, svc.OpenSubmissionNotFoundError(), 404,
        None,
    ),
    (
        1, svc.SubmissionPreparationUnavailableError("Invalid drafts"),
        503, None,
    ),
    (
        2, svc.SubmissionDraftNotFoundError(),
        404, None,
    ),
    (
        3, svc.SubmissionDraftNotFoundError(),
        404, None,
    ),
    (
        3, svc.SubmissionPreparationUnavailableError("Invalid drafts"),
        503, None,
    ),
    (
        3, svc.SubmissionExpiredError(NOW), 409,
        {
            "code": "submission_expired",
            "ends_at": NOW.isoformat(),
        },
    ),
    (
        3, svc.SubmissionDraftConflictError(NOW, 7), 409,
        {
            "code": "draft_conflict",
            "current_server_saved_at": NOW.isoformat(),
            "current_word_count": 7,
        },
    ),
    (
        4, svc.SubmissionFinalizationNotFoundError(),
        404, None,
    ),
    (
        4, svc.SubmissionAlreadyFinalizedError(NOW), 409,
        {
            "code": "submission_already_finalized",
            "submitted_at": NOW.isoformat(),
        },
    ),
    (
        4, svc.SubmissionFinalizationUnavailableError("Wrong tasks"),
        400, None,
    ),
])
def test_endpoint_maps_errors(
    api, monkeypatch, index, error, status, expected_detail,
):
    monkeypatch.setattr(
        routes, CASES[index][3], Mock(side_effect=error),
    )

    response = request(api, CASES[index])

    assert response.status_code == status
    if expected_detail:
        actual_detail = response.json()["detail"]
        for key, value in expected_detail.items():
            assert actual_detail[key] == value
    api.db.commit.assert_not_called()
    assert api.db.rollback.call_count == (
        1 if index in (0, 3, 4) else 0
    )


@pytest.mark.parametrize("index", [0, 3, 4])
@pytest.mark.parametrize("failure", ["service", "commit"])
def test_mutations_rollback_on_unexpected_failure(
    api, monkeypatch, index, failure,
):
    service = Mock(return_value=CASES[index][4])
    monkeypatch.setattr(routes, CASES[index][3], service)

    if failure == "service":
        service.side_effect = RuntimeError("write failed")
    else:
        api.db.commit.side_effect = RuntimeError("write failed")

    with pytest.raises(RuntimeError, match="write failed"):
        request(api, CASES[index])

    api.db.rollback.assert_called_once()


@pytest.mark.parametrize("index", range(5))
@pytest.mark.parametrize(
    "role",
    [UserRoleEnum.TEACHER, UserRoleEnum.ADMIN],
)
def test_all_submission_endpoints_require_student(
    api, monkeypatch, index, role,
):
    api.current.user.role_id = role.database_id
    service = Mock()
    monkeypatch.setattr(routes, CASES[index][3], service)

    assert request(api, CASES[index]).status_code == 403

    service.assert_not_called()


@pytest.mark.parametrize("index", range(5))
def test_all_submission_endpoints_require_authentication(
    api, monkeypatch, index,
):
    main.app.dependency_overrides.pop(get_current_user)
    service = Mock()
    monkeypatch.setattr(routes, CASES[index][3], service)

    response = request(api, CASES[index])

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    service.assert_not_called()


@pytest.mark.parametrize("index, payload", [
    (0, {"exam_type": "unknown"}),
    (
        3,
        {
            "draft_text": "answer",
            "base_server_saved_at": "2026-10-15T00:00:00",
        },
    ),
    (
        4,
        {"drafts": [{"task_id": 11}, {"task_id": 11}]},
    ),
])
def test_invalid_body_never_calls_service(
    api, monkeypatch, index, payload,
):
    service = Mock()
    monkeypatch.setattr(routes, CASES[index][3], service)

    response = api.client.request(
        CASES[index][0],
        CASES[index][1],
        json=payload,
    )

    assert response.status_code == 422
    service.assert_not_called()
    api.db.commit.assert_not_called()

# ABANDON SUBMISSION

ABANDON_URL = BASE + "/100/abandon"


def test_abandon_submission_returns_no_content(
    api,
    monkeypatch,
):
    service = Mock(return_value=None)
    monkeypatch.setattr(
        routes,
        "abandon_submission_for_student",
        service,
    )

    response = api.client.post(ABANDON_URL)

    assert response.status_code == 204
    assert response.content == b""

    service.assert_called_once_with(
        api.db,
        student_id=42,
        submission_id=100,
    )
    api.db.commit.assert_called_once()
    api.db.rollback.assert_not_called()


def test_abandon_submission_maps_not_found(
    api,
    monkeypatch,
):
    service = Mock(
        side_effect=svc.SubmissionAbandonmentNotFoundError()
    )
    monkeypatch.setattr(
        routes,
        "abandon_submission_for_student",
        service,
    )

    response = api.client.post(ABANDON_URL)

    assert response.status_code == 404

    api.db.commit.assert_not_called()
    api.db.rollback.assert_called_once()


@pytest.mark.parametrize(
    "failure",
    ["service", "commit"],
)
def test_abandon_submission_rolls_back_unexpected_failures(
    api,
    monkeypatch,
    failure,
):
    service = Mock(return_value=None)
    monkeypatch.setattr(
        routes,
        "abandon_submission_for_student",
        service,
    )

    if failure == "service":
        service.side_effect = RuntimeError("write failed")
    else:
        api.db.commit.side_effect = RuntimeError(
            "write failed"
        )

    with pytest.raises(
        RuntimeError,
        match="write failed",
    ):
        api.client.post(ABANDON_URL)

    api.db.rollback.assert_called_once()


@pytest.mark.parametrize(
    "role",
    [UserRoleEnum.TEACHER, UserRoleEnum.ADMIN],
)
def test_abandon_submission_requires_student_role(
    api,
    monkeypatch,
    role,
):
    api.current.user.role_id = role.database_id
    service = Mock()
    monkeypatch.setattr(
        routes,
        "abandon_submission_for_student",
        service,
    )

    response = api.client.post(ABANDON_URL)

    assert response.status_code == 403
    service.assert_not_called()


def test_abandon_submission_requires_authentication(
    api,
    monkeypatch,
):
    main.app.dependency_overrides.pop(get_current_user)

    service = Mock()
    monkeypatch.setattr(
        routes,
        "abandon_submission_for_student",
        service,
    )

    response = api.client.post(ABANDON_URL)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    service.assert_not_called()
