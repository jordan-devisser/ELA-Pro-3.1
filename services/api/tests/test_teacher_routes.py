from dataclasses import fields
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

import app.api.routes.teacher as routes
import app.main as main
import app.services.submission_results as results_svc
import app.services.teacher_reviews as svc
from app.core.auth import get_current_user
from app.db.session import get_db
from app.schemas.me import UserRoleEnum
from app.schemas.review_requests import ReviewRequestStatus as Status
from app.schemas.submission import ExamType
from app.schemas.submission_results import SubmissionGradingState as ExamState, TaskGradingState as TaskState

NOW = datetime(2026, 10, 30, tzinfo=timezone.utc)
BASE = "/api/v1/teacher"

STUDENT = svc.UserSummary(42, "Sam", "Student", "sam@example.com")
TEACHER = svc.UserSummary(9, "Tess", "Teacher", "tess@example.com")
REQUEST_TASK = dict(request_id=11, response_id=1, task_number=1, task_type_name="Academic Task 1", status=Status.pending,
                    student_comment="Check my coherence", assigned_to=TEACHER, closed_at=None, result_id=None)
REQUEST = svc.TeacherReviewRequestSummary(
    submission_id=100, student=STUDENT, exam_type=ExamType.academic, submitted_at=NOW, requested_at=NOW,
    status=Status.pending, assigned_to=TEACHER, task_1=svc.TeacherReviewRequestTask(**REQUEST_TASK),
    task_2=svc.TeacherReviewRequestTask(**{**REQUEST_TASK, "request_id": 12, "response_id": 2, "task_number": 2,
                                           "task_type_name": "Academic Task 2", "student_comment": None}),
)
TASK_FIELDS = dict(
    response_id=1, task_id=11, task_type_id=1, task_type_name="Academic Task 1", task_number=1, word_count=180,
    grading_state=TaskState.ai_graded, overall_band=6.5, criteria=results_svc.CriteriaBands(6.0, 7.0, 6.0, 7.0),
)
SUMMARY = results_svc.TeacherSubmissionSummary(
    submission_id=100, exam_type=ExamType.academic, started_at=NOW, submitted_at=NOW, grading_state=ExamState.ai_graded,
    overall_band=6.5, task_1=results_svc.TaskSummary(**TASK_FIELDS),
    task_2=results_svc.TaskSummary(**{**TASK_FIELDS, "response_id": 2, "task_number": 2}),
    student=STUDENT, review_request_status=Status.pending,
)
DETAIL_TASK = dict(instruction="Describe the chart", image_url=None, min_words=150, response_text="Cars are good.", result=None)
DETAIL = results_svc.TeacherSubmissionDetail(
    submission_id=100, exam_type=ExamType.academic, started_at=NOW, submitted_at=NOW, grading_state=ExamState.ai_graded,
    overall_band=6.5, task_1=results_svc.TaskDetail(**TASK_FIELDS, **DETAIL_TASK),
    task_2=results_svc.TaskDetail(**{**TASK_FIELDS, "response_id": 2, "task_number": 2}, **DETAIL_TASK),
    review_request=REQUEST, student=STUDENT,
)
CRITERION = {"band": 7, "comment": "Clear position", "annotations": [{"quote": "Cars", "feedback": "Good opener"}]}
REVIEW = {
    "feedback_summary": "Well argued",
    "criteria": {name: CRITERION for name in ("task_response", "coherence_cohesion", "lexical_resource", "grammatical_range_accuracy")},
}


@pytest.fixture
def api(monkeypatch):
    db = MagicMock(spec=Session)
    current = Mock()
    current.user = NS(id=9, role_id=UserRoleEnum.TEACHER.database_id)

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


# ROLES

@pytest.mark.parametrize("method, path", [
    ("get", "/submissions"),
    ("get", "/teachers"),
    ("get", "/submissions/100"),
    ("get", "/review-requests"),
    ("patch", "/review-requests/100/assignee"),
    ("post", "/review-requests/100/tasks/1/review"),
])
@pytest.mark.parametrize("role", [UserRoleEnum.STUDENT, UserRoleEnum.ADMIN])
def test_teacher_routes_reject_other_roles(api, method, path, role):
    api.current.user.role_id = role.database_id

    response = getattr(api.client, method)(BASE + path)

    assert response.status_code == 403


# VIEWING EXAMS

def test_list_submissions_passes_filters(api, monkeypatch):
    service = Mock(return_value=[SUMMARY])
    monkeypatch.setattr(routes, "list_submission_summaries_for_teacher", service)

    response = api.client.get(f"{BASE}/submissions?student_id=42&limit=10&offset=20")

    assert response.status_code == 200
    [row] = response.json()
    assert row["student"] == {"user_id": 42, "first_name": "Sam", "last_name": "Student", "email": "sam@example.com"}
    assert row["review_request_status"] == "pending"
    service.assert_called_once_with(api.db, student_id=42, limit=10, offset=20)


@pytest.mark.parametrize("query", ["limit=0", "limit=201", "offset=-1", "student_id=0"])
def test_list_submissions_rejects_bad_paging(api, query):
    assert api.client.get(f"{BASE}/submissions?{query}").status_code == 422


def test_get_submission_returns_teacher_detail(api, monkeypatch):
    monkeypatch.setattr(routes, "get_submission_detail_for_teacher", Mock(return_value=DETAIL))

    response = api.client.get(f"{BASE}/submissions/100")

    assert response.status_code == 200
    body = response.json()
    assert body["student"]["user_id"] == 42
    assert body["review_request"]["task_1"]["assigned_to"]["user_id"] == 9
    assert body["review_request"]["task_1"]["student_comment"] == "Check my coherence"


@pytest.mark.parametrize("error, expected", [
    (results_svc.SubmissionResultsNotFoundError(), 404),
    (results_svc.SubmissionResultsUnavailableError("bad shape"), 503),
])
def test_get_submission_errors(api, monkeypatch, error, expected):
    monkeypatch.setattr(routes, "get_submission_detail_for_teacher", Mock(side_effect=error))

    assert api.client.get(f"{BASE}/submissions/100").status_code == expected


# REVIEW REQUESTS

@pytest.mark.parametrize("query, status", [("", Status.pending), ("?status=completed", Status.completed), ("?status=all", None)])
def test_list_review_requests_maps_status_filter(api, monkeypatch, query, status):
    service = Mock(return_value=[REQUEST])
    monkeypatch.setattr(routes, "list_review_requests_for_teacher", service)

    response = api.client.get(f"{BASE}/review-requests{query}")

    assert response.status_code == 200
    assert response.json()[0]["submission_id"] == 100
    service.assert_called_once_with(api.db, status=status, assigned_to=None, limit=50, offset=0)


def test_list_review_requests_rejects_cancelled_filter(api):
    assert api.client.get(f"{BASE}/review-requests?status=cancelled").status_code == 422


def test_reassign_commits(api, monkeypatch):
    service = Mock(return_value=REQUEST)
    monkeypatch.setattr(routes, "reassign_review_request", service)

    response = api.client.patch(f"{BASE}/review-requests/100/assignee", json={"teacher_id": 9})

    assert response.status_code == 200
    service.assert_called_once_with(api.db, submission_id=100, teacher_id=9)
    api.db.commit.assert_called_once()


@pytest.mark.parametrize("error, expected", [
    (svc.TeacherReviewSubmissionNotFoundError(), 404),
    (svc.ReviewRequestNotFoundError(), 404),
    (svc.ReviewRequestAlreadyCompletedError(), 409),
    (svc.ReviewRequestInvalidTeacherError(), 422),
    (svc.ReviewRequestUnavailableError("bad rows"), 503),
])
def test_reassign_errors_roll_back(api, monkeypatch, error, expected):
    monkeypatch.setattr(routes, "reassign_review_request", Mock(side_effect=error))

    response = api.client.patch(f"{BASE}/review-requests/100/assignee", json={"teacher_id": 9})

    assert response.status_code == expected
    api.db.rollback.assert_called_once()
    api.db.commit.assert_not_called()


# SAVING A REVIEW

def test_submit_review_commits_as_current_teacher(api, monkeypatch):
    saved = svc.SavedTeacherReview(100, 1, 1, 500, 2, 7.0, REQUEST)
    service = Mock(return_value=saved)
    monkeypatch.setattr(routes, "submit_teacher_review", service)

    response = api.client.post(f"{BASE}/review-requests/100/tasks/1/review", json=REVIEW)

    assert response.status_code == 201
    assert response.json()["result_id"] == 500
    kwargs = service.call_args.kwargs
    assert (kwargs["teacher_id"], kwargs["submission_id"], kwargs["task_number"]) == (9, 100, 1)
    assert kwargs["review"].criteria.task_response.annotations[0].quote == "Cars"
    api.db.commit.assert_called_once()


@pytest.mark.parametrize("change", [
    {"feedback_summary": "   "},
    {"criteria": {**REVIEW["criteria"], "task_response": {**CRITERION, "band": 6.5}}},
    {"criteria": {**REVIEW["criteria"], "task_response": {**CRITERION, "band": 10}}},
    {"criteria": {**REVIEW["criteria"], "lexical_resource": {**CRITERION, "comment": ""}}},
    {"criteria": {**REVIEW["criteria"], "lexical_resource": {**CRITERION, "annotations": [{"quote": " ", "feedback": "x"}]}}},
    {"criteria": {k: v for k, v in REVIEW["criteria"].items() if k != "coherence_cohesion"}},
])
def test_submit_review_validates_payload(api, monkeypatch, change):
    service = Mock()
    monkeypatch.setattr(routes, "submit_teacher_review", service)

    response = api.client.post(f"{BASE}/review-requests/100/tasks/1/review", json={**REVIEW, **change})

    assert response.status_code == 422
    service.assert_not_called()


def test_submit_review_rejects_task_3(api):
    assert api.client.post(f"{BASE}/review-requests/100/tasks/3/review", json=REVIEW).status_code == 422


@pytest.mark.parametrize("error, expected, code", [
    (svc.TeacherReviewSubmissionNotFoundError(), 404, None),
    (svc.ReviewRequestNotFoundError(), 404, None),
    (svc.TeacherReviewAlreadyCompletedError(), 409, "task_already_reviewed"),
    (svc.TeacherReviewQuotesNotFoundError(["Trains"]), 422, "quotes_not_found"),
    (svc.TeacherReviewLowersGradeError([svc.LoweredCriterion("lexical_resource", 7.0, 6.0)]), 422, "grade_lowered"),
    (svc.ReviewRequestUnavailableError("bad rows"), 503, None),
])
def test_submit_review_errors_roll_back(api, monkeypatch, error, expected, code):
    monkeypatch.setattr(routes, "submit_teacher_review", Mock(side_effect=error))

    response = api.client.post(f"{BASE}/review-requests/100/tasks/1/review", json=REVIEW)

    assert response.status_code == expected
    if code:
        assert response.json()["detail"]["code"] == code
    api.db.rollback.assert_called_once()
    api.db.commit.assert_not_called()


# SUBMISSION RESULTS SERVICE (TEACHER VIEWS)

def compiled(statement):
    return " ".join(str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).split())


def test_teacher_list_adds_student_and_review_status(monkeypatch):
    db = MagicMock(spec=Session)
    student = NS(id=42, first_name="Sam", last_name="Student", email="sam@example.com")
    db.scalars.return_value.all.return_value = [NS(id=100, user=student)]
    plain = results_svc.SubmissionSummary(**{f.name: getattr(SUMMARY, f.name) for f in fields(results_svc.SubmissionSummary)})
    monkeypatch.setattr(results_svc, "_build_summaries", lambda db, submissions: [plain])
    monkeypatch.setattr(results_svc, "get_review_request_statuses", lambda db, ids: {100: Status.completed})

    [summary] = results_svc.list_submission_summaries_for_teacher(db, student_id=42, limit=10, offset=20)

    assert summary.student == STUDENT
    assert summary.review_request_status == Status.completed
    assert summary.task_1 is plain.task_1
    sql = compiled(db.scalars.call_args.args[0])
    assert "submissions.user_id = 42" in sql and "submissions.status = 'submitted'" in sql
    assert "LIMIT 10 OFFSET 20" in sql


def test_teacher_detail_has_any_students_exam(monkeypatch):
    db = MagicMock(spec=Session)
    db.scalar.return_value = NS(id=100, user=NS(id=42, first_name="Sam", last_name="Student", email="sam@example.com"))
    plain = results_svc.SubmissionDetail(**{f.name: getattr(DETAIL, f.name) for f in fields(results_svc.SubmissionDetail) if f.name != "review_request"})
    monkeypatch.setattr(results_svc, "_build_detail", lambda db, submission: plain)
    monkeypatch.setattr(results_svc, "get_review_request_for_teacher", lambda db, submission_id: REQUEST)

    detail = results_svc.get_submission_detail_for_teacher(db, submission_id=100)

    assert (detail.student, detail.review_request) == (STUDENT, REQUEST)
    sql = compiled(db.scalar.call_args.args[0])
    assert "submissions.id = 100" in sql and "submissions.user_id" not in sql.split("WHERE")[1]


def test_teacher_detail_404s_unsubmitted_exam():
    db = MagicMock(spec=Session)
    db.scalar.return_value = None

    with pytest.raises(results_svc.SubmissionResultsNotFoundError):
        results_svc.get_submission_detail_for_teacher(db, submission_id=100)

# TEACHERS

def test_list_teachers_returns_names_and_pending_counts(api, monkeypatch):
    monkeypatch.setattr(routes, "list_teachers", Mock(return_value=[svc.TeacherSummary(9, "Tess", "Teacher", "tess@example.com", 3)]))

    response = api.client.get(f"{BASE}/teachers")

    assert response.status_code == 200
    assert response.json() == [
        {"user_id": 9, "first_name": "Tess", "last_name": "Teacher", "email": "tess@example.com", "pending_review_requests": 3}
    ]


def test_grade_lowered_error_lists_the_criteria(api, monkeypatch):
    error = svc.TeacherReviewLowersGradeError([svc.LoweredCriterion("lexical_resource", 7.0, 6.0)])
    monkeypatch.setattr(routes, "submit_teacher_review", Mock(side_effect=error))

    response = api.client.post(f"{BASE}/review-requests/100/tasks/1/review", json=REVIEW)

    assert response.status_code == 422
    assert response.json()["detail"]["criteria"] == [
        {"criterion": "lexical_resource", "current_band": 7.0, "submitted_band": 6.0}
    ]