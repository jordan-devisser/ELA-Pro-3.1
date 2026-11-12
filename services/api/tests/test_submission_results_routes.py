from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.api.routes.submissions as routes
import app.main as main
import app.services.submission_results as svc
from app.services.subscription_usage import HistoryRules, NoActiveSubscriptionError
from app.core.auth import get_current_user
from app.db.session import get_db
from app.schemas.submission import ExamType
from app.schemas.me import UserRoleEnum
from app.schemas.submission_results import SubmissionGradingState as ExamState, TaskGradingState as TaskState

NOW = datetime(2026, 10, 18, tzinfo=timezone.utc)
BASE = "/api/v1/student/me/submissions"
RULES = HistoryRules(limit=5, months=None, detailed_feedback=False)

TASK_FIELDS = dict(
    response_id=1, task_id=11, task_type_id=1, task_type_name="Academic Task 1", task_number=1, word_count=180,
    grading_state=TaskState.ai_graded, overall_band=6.5, criteria=svc.CriteriaBands(6.0, 7.0, 6.0, 7.0),
)
SUMMARY = svc.SubmissionSummary(
    submission_id=100, exam_type=ExamType.academic, started_at=NOW, submitted_at=NOW, grading_state=ExamState.pending,
    overall_band=None, task_1=svc.TaskSummary(**TASK_FIELDS),
    task_2=svc.TaskSummary(**{**TASK_FIELDS, "response_id": 2, "task_number": 2, "grading_state": TaskState.pending,
                              "overall_band": None, "criteria": None}),
)
RESULT = svc.TaskResult(
    revision=2, grader_type="human", reviewed_by=svc.Reviewer(2, "Evan", "Miller"), graded_at=NOW, overall_band=6.5,
    feedback_summary="Well done",
    criteria=(svc.CriterionResult("task_response", "Task Achievement", 6.0, "Comment", (svc.AnnotationResult(0, 4, "Cars", "Good"),)),),
)
DETAIL_TASK = dict(instruction="Describe the chart", image_url=None, min_words=150, response_text="Cars are good.")
DETAIL = svc.SubmissionDetail(
    submission_id=100, exam_type=ExamType.academic, started_at=NOW, submitted_at=NOW, grading_state=ExamState.pending,
    overall_band=None,
    task_1=svc.TaskDetail(**TASK_FIELDS, **DETAIL_TASK, result=RESULT),
    task_2=svc.TaskDetail(**{**TASK_FIELDS, "response_id": 2, "task_number": 2, "grading_state": TaskState.pending,
                             "overall_band": None, "criteria": None}, **DETAIL_TASK, result=None),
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

    # The student's plan rules (tested in test_subscription_usage.py)
    rules = Mock(return_value=RULES)
    monkeypatch.setattr(routes, "get_history_rules", rules)

    try:
         with TestClient(main.app) as client:
            yield NS(client=client, db=db, current=current)
            yield NS(client=client, db=db, current=current, rules=rules)
    finally:
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(overrides)


def test_list_returns_summaries(api, monkeypatch):
    service = Mock(return_value=[SUMMARY])
    monkeypatch.setattr(routes, "list_submission_summaries_for_student", service)

    response = api.client.get(BASE)

    assert response.status_code == 200
    body = response.json()
    assert body == [routes.SubmissionSummaryResponse.model_validate(SUMMARY).model_dump(mode="json")]
    assert body[0]["task_1"]["criteria"] == {
        "task_response": 6.0, "coherence_cohesion": 7.0, "lexical_resource": 6.0, "grammatical_range_accuracy": 7.0,
    }
    assert (body[0]["grading_state"], body[0]["task_2"]["criteria"]) == ("pending", None)
    service.assert_called_once_with(api.db, student_id=42, rules=RULES)
    api.rules.assert_called_once_with(api.db, student_id=42)


def test_list_with_no_submissions_returns_empty_list(api, monkeypatch):
    monkeypatch.setattr(routes, "list_submission_summaries_for_student", Mock(return_value=[]))

    response = api.client.get(BASE)

    assert (response.status_code, response.json()) == (200, [])


def test_detail_returns_feedback(api, monkeypatch):
    service = Mock(return_value=DETAIL)
    monkeypatch.setattr(routes, "get_submission_detail_for_student", service)

    response = api.client.get(BASE + "/100")

    assert response.status_code == 200
    task_1 = response.json()["task_1"]
    assert task_1["result"]["reviewed_by"] == {"user_id": 2, "first_name": "Evan", "last_name": "Miller"}
    assert task_1["result"]["criteria"][0]["annotations"] == [
        {"start_offset": 0, "end_offset": 4, "quoted_text": "Cars", "feedback": "Good"},
    ]
    assert response.json()["task_2"]["result"] is None
    service.assert_called_once_with(api.db, student_id=42, submission_id=100, rules=RULES)


@pytest.mark.parametrize("error, status", [
    (svc.SubmissionResultsNotFoundError(), 404),
    (svc.SubmissionResultsUnavailableError("Bad shape"), 503),
    (svc.SubmissionHistoryLimitedError(), 403),
])
def test_detail_errors(api, monkeypatch, error, status):
    monkeypatch.setattr(routes, "get_submission_detail_for_student", Mock(side_effect=error))

    response = api.client.get(BASE + "/100")

    assert response.status_code == status
    if status == 403:
        assert response.json()["detail"]["code"] == "history_limited"


@pytest.mark.parametrize("path", [BASE, BASE + "/100"])
def test_results_without_active_subscription_fail(api, monkeypatch, path):
    api.rules.side_effect = NoActiveSubscriptionError()
    monkeypatch.setattr(routes, "list_submission_summaries_for_student", Mock())
    monkeypatch.setattr(routes, "get_submission_detail_for_student", Mock())

    assert api.client.get(path).status_code == 500


def test_current_exam_route_is_not_mistaken_for_a_submission_id(api, monkeypatch):
    detail = Mock()
    monkeypatch.setattr(routes, "get_submission_detail_for_student", detail)
    monkeypatch.setattr(routes, "get_current_submission_for_student", Mock(side_effect=routes.OpenSubmissionNotFoundError()))

    response = api.client.get(BASE + "/current")

    assert response.status_code == 404
    detail.assert_not_called()


@pytest.mark.parametrize("path", [BASE, BASE + "/100"])
def test_results_routes_are_student_only(api, monkeypatch, path):
    api.current.user.role_id = UserRoleEnum.TEACHER.database_id
    monkeypatch.setattr(routes, "list_submission_summaries_for_student", Mock())
    monkeypatch.setattr(routes, "get_submission_detail_for_student", Mock())

    assert api.client.get(path).status_code == 403
