from datetime import datetime, timedelta, timezone
from decimal import Decimal
from itertools import count
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

import app.services.teacher_reviews as svc
from app.models.tables import ResultsAnnotations, ResultsDetail, ResultsOverall
from app.schemas.review_requests import ReviewRequestStatus as Status
from app.schemas.submission import ExamType
from app.schemas.teacher import TeacherReviewSubmitRequest

REQUESTED = datetime(2026, 10, 26, tzinfo=timezone.utc)
NOW = REQUESTED + timedelta(days=1)
ESSAY = "Cars are bad. Buses are good."


def compiled(statement):
    return " ".join(str(statement.compile(
        dialect=postgresql.dialect(),
        compile_kwargs={"literal_binds": True},
    )).split())


def user(id, first="Tess", last="Teacher"):
    return NS(id=id, first_name=first, last_name=last, email=f"user{id}@example.com")


def request_row(id, task_number, status="pending", assigned_to=7, response_id=None):
    task_type_id = 1 if task_number == 1 else 2
    task_type = NS(name=f"Academic Task {task_number}", task_number=task_number)
    submission = NS(id=100, submitted_at=REQUESTED - timedelta(hours=1), user=user(42, "Sam", "Student"))
    response = NS(
        id=response_id or task_number, submission_id=100, response_text=ESSAY,
        task=NS(task_type_id=task_type_id, task_type=task_type), submission=submission,
    )
    return NS(
        id=id, response_id=response.id, response=response, status=status, assigned_to=assigned_to,
        users=user(assigned_to), requested_at=REQUESTED, student_comment=None,
        closed_at=None if status == "pending" else NOW, result_id=None,
    )


def review(quote="Buses are good.", band=7):
    criterion = {"band": band, "comment": "  Solid.  ", "annotations": [{"quote": quote, "feedback": "Nice"}]}
    return TeacherReviewSubmitRequest.model_validate({
        "feedback_summary": "Good work",
        "criteria": {
            "task_response": criterion,
            "coherence_cohesion": {**criterion, "annotations": []},
            "lexical_resource": {**criterion, "band": 6, "annotations": []},
            "grammatical_range_accuracy": {**criterion, "band": 6, "annotations": []},
        },
    })


@pytest.fixture
def db():
    db = MagicMock(spec=Session)
    ids = count(500)
    added = []

    def flush():
        for obj in added:
            if getattr(obj, "id", None) is None:
                obj.id = next(ids)

    db.add.side_effect = added.append
    db.flush.side_effect = flush
    db.added = added
    return db


def lock_rows(db, rows, latest_revision=1):
    # 1st scalar: lock the exam. execute: lock its request rows. 2nd scalar: latest revision.
    db.scalar.side_effect = [NS(id=100), latest_revision]
    db.execute.return_value.all.return_value = [(row, row.response, row.response.task.task_type.task_number) for row in rows]


# SAVE A REVIEW

def test_submit_review_saves_human_revision_and_completes_task(db, monkeypatch):
    task_1, task_2 = request_row(11, 1), request_row(12, 2)
    lock_rows(db, [task_1, task_2])
    monkeypatch.setattr(svc, "get_review_request_for_teacher", lambda db, submission_id: "summary")

    saved = svc.submit_teacher_review(db, teacher_id=9, submission_id=100, task_number=2, review=review(), now=NOW)

    overall = next(obj for obj in db.added if isinstance(obj, ResultsOverall))
    assert (overall.response_id, overall.revision, overall.grader_type, overall.graded_by) == (2, 2, "human", 9)
    assert overall.overall_band == Decimal("6.5")
    assert overall.graded_at == NOW

    details = [obj for obj in db.added if isinstance(obj, ResultsDetail)]
    assert [(d.criteria_id, d.band) for d in details] == [(1, Decimal("7.0")), (2, Decimal("7.0")), (3, Decimal("6.0")), (4, Decimal("6.0"))]
    assert details[0].comment == "Solid."

    [annotation] = [obj for obj in db.added if isinstance(obj, ResultsAnnotations)]
    assert (annotation.detail_id, annotation.start_offset, annotation.end_offset) == (details[0].id, 14, 29)

    assert (task_2.status, task_2.closed_at, task_2.result_id, task_2.assigned_to) == ("completed", NOW, overall.id, 9)
    assert (task_1.status, task_1.assigned_to) == ("pending", 9)  # the rest of the review moves with it
    assert saved == svc.SavedTeacherReview(100, 2, 2, overall.id, 2, 6.5, "summary")


def test_submit_review_leaves_other_completed_task_with_its_reviewer(db, monkeypatch):
    task_1, task_2 = request_row(11, 1, status="completed", assigned_to=8), request_row(12, 2)
    lock_rows(db, [task_1, task_2])
    monkeypatch.setattr(svc, "get_review_request_for_teacher", lambda db, submission_id: None)

    svc.submit_teacher_review(db, teacher_id=9, submission_id=100, task_number=2, review=review(), now=NOW)

    assert task_1.assigned_to == 8


def test_submit_review_without_any_previous_grade_is_revision_1(db, monkeypatch):
    lock_rows(db, [request_row(11, 1), request_row(12, 2)], latest_revision=None)
    monkeypatch.setattr(svc, "get_review_request_for_teacher", lambda db, submission_id: None)

    saved = svc.submit_teacher_review(db, teacher_id=9, submission_id=100, task_number=1, review=review(), now=NOW)

    assert saved.revision == 1


def test_submit_review_rejects_unknown_exam(db):
    db.scalar.side_effect = [None]

    with pytest.raises(svc.TeacherReviewSubmissionNotFoundError):
        svc.submit_teacher_review(db, teacher_id=9, submission_id=100, task_number=1, review=review())


def test_submit_review_rejects_exam_without_active_request(db):
    lock_rows(db, [])

    with pytest.raises(svc.ReviewRequestNotFoundError):
        svc.submit_teacher_review(db, teacher_id=9, submission_id=100, task_number=1, review=review())


def test_submit_review_rejects_already_reviewed_task(db):
    lock_rows(db, [request_row(11, 1, status="completed"), request_row(12, 2)])

    with pytest.raises(svc.TeacherReviewAlreadyCompletedError):
        svc.submit_teacher_review(db, teacher_id=9, submission_id=100, task_number=1, review=review())

    db.add.assert_not_called()


def test_submit_review_rejects_quotes_not_in_essay_and_saves_nothing(db):
    lock_rows(db, [request_row(11, 1), request_row(12, 2)])

    with pytest.raises(svc.TeacherReviewQuotesNotFoundError) as exc:
        svc.submit_teacher_review(db, teacher_id=9, submission_id=100, task_number=1, review=review(quote="Trains are fast."))

    assert exc.value.quotes == ["Trains are fast."]
    db.add.assert_not_called()


def test_submit_review_rejects_lopsided_request_rows(db):
    lock_rows(db, [request_row(11, 1)])

    with pytest.raises(svc.ReviewRequestUnavailableError):
        svc.submit_teacher_review(db, teacher_id=9, submission_id=100, task_number=1, review=review())


def test_lock_queries_lock_exam_then_request_rows(db):
    lock_rows(db, [request_row(11, 1), request_row(12, 2)])
    svc._lock_submitted_submission(db, 100)
    svc._lock_active_requests(db, 100)

    assert "FOR UPDATE" in compiled(db.scalar.call_args.args[0])
    assert "FOR UPDATE OF review_requests" in compiled(db.execute.call_args.args[0])
    assert "review_requests.status != 'cancelled'" in compiled(db.execute.call_args.args[0])


# REASSIGN

def test_reassign_moves_only_pending_tasks(db, monkeypatch):
    task_1, task_2 = request_row(11, 1, status="completed", assigned_to=8), request_row(12, 2)
    db.scalar.side_effect = [NS(id=100), 9]
    db.execute.return_value.all.return_value = [(r, r.response, r.response.task.task_type.task_number) for r in (task_1, task_2)]
    monkeypatch.setattr(svc, "get_review_request_for_teacher", lambda db, submission_id: "summary")

    assert svc.reassign_review_request(db, submission_id=100, teacher_id=9) == "summary"
    assert (task_1.assigned_to, task_2.assigned_to) == (8, 9)


def test_reassign_rejects_inactive_or_non_teacher(db):
    db.scalar.side_effect = [NS(id=100), None]
    rows = [request_row(11, 1), request_row(12, 2)]
    db.execute.return_value.all.return_value = [(r, r.response, r.response.task.task_type.task_number) for r in rows]

    with pytest.raises(svc.ReviewRequestInvalidTeacherError):
        svc.reassign_review_request(db, submission_id=100, teacher_id=42)

    teacher_query = compiled(db.scalar.call_args.args[0])
    assert "users.role_id = 2" in teacher_query and "users.is_active IS true" in teacher_query


def test_reassign_rejects_completed_request(db):
    db.scalar.side_effect = [NS(id=100)]
    rows = [request_row(11, 1, status="completed"), request_row(12, 2, status="completed")]
    db.execute.return_value.all.return_value = [(r, r.response, r.response.task.task_type.task_number) for r in rows]

    with pytest.raises(svc.ReviewRequestAlreadyCompletedError):
        svc.reassign_review_request(db, submission_id=100, teacher_id=9)


# LIST AND VIEW

@pytest.mark.parametrize("status, assigned_to, fragments", [
    (Status.pending, None, ["HAVING count(*) FILTER (WHERE review_requests.status = 'pending') > 0", "ASC"]),
    (Status.completed, None, ["HAVING count(*) FILTER (WHERE review_requests.status = 'pending') = 0", "DESC"]),
    (Status.pending, 7, ["count(*) FILTER (WHERE review_requests.status = 'pending' AND review_requests.assigned_to = 7) > 0"]),
    (None, 7, ["count(*) FILTER (WHERE review_requests.assigned_to = 7) > 0"]),
])
def test_matching_submission_ids_filters(db, status, assigned_to, fragments):
    db.scalars.return_value.all.return_value = [100]

    assert svc._matching_submission_ids(db, status=status, assigned_to=assigned_to, limit=20, offset=40) == [100]

    sql = compiled(db.scalars.call_args.args[0])
    assert "review_requests.status != 'cancelled'" in sql
    assert "LIMIT 20 OFFSET 40" in sql
    for fragment in fragments:
        assert fragment in sql


def test_list_review_requests_groups_rows_per_exam_in_query_order(db, monkeypatch):
    monkeypatch.setattr(svc, "_matching_submission_ids", lambda db, **kwargs: [100])
    monkeypatch.setattr(svc, "_load_request_rows", lambda db, ids: {100: [request_row(12, 2), request_row(11, 1, status="completed", assigned_to=8)]})

    [summary] = svc.list_review_requests_for_teacher(db)

    assert summary.submission_id == 100
    assert summary.exam_type == ExamType.academic
    assert summary.student == svc.UserSummary(42, "Sam", "Student", "user42@example.com")
    assert summary.status == Status.pending
    assert summary.assigned_to.user_id == 7
    assert (summary.task_1.request_id, summary.task_1.status, summary.task_1.assigned_to.user_id) == (11, Status.completed, 8)
    assert (summary.task_2.request_id, summary.task_2.task_type_name) == (12, "Academic Task 2")


def test_completed_request_has_no_assignee(db, monkeypatch):
    monkeypatch.setattr(svc, "_load_request_rows", lambda db, ids: {100: [request_row(11, 1, "completed"), request_row(12, 2, "completed")]})

    summary = svc.get_review_request_for_teacher(db, submission_id=100)

    assert (summary.status, summary.assigned_to) == (Status.completed, None)


def test_get_review_request_returns_none_without_active_request(db, monkeypatch):
    monkeypatch.setattr(svc, "_load_request_rows", lambda db, ids: {})

    assert svc.get_review_request_for_teacher(db, submission_id=100) is None


def test_get_review_request_statuses(db):
    db.execute.return_value.all.return_value = [(100, 1), (101, 0)]

    assert svc.get_review_request_statuses(db, [100, 101, 102]) == {100: Status.pending, 101: Status.completed}
    assert svc.get_review_request_statuses(db, []) == {}

# NO LOWERING A GRADE

def current_bands(db, bands):
    # The task's current grade: one results_detail row per criterion
    db.scalars.return_value.all.return_value = [
        NS(criteria_id=criteria_id, band=Decimal(str(band))) for criteria_id, band in zip((1, 2, 3, 4), bands)
    ]


def test_submit_review_rejects_a_lowered_criterion_and_saves_nothing(db):
    lock_rows(db, [request_row(11, 1), request_row(12, 2)])
    current_bands(db, (7, 7, 7, 6))  # review() sends 7, 7, 6, 6

    with pytest.raises(svc.TeacherReviewLowersGradeError) as exc:
        svc.submit_teacher_review(db, teacher_id=9, submission_id=100, task_number=1, review=review())

    assert exc.value.lowered == [svc.LoweredCriterion("lexical_resource", 7.0, 6.0)]
    db.add.assert_not_called()


def test_submit_review_compares_against_the_latest_revision(db, monkeypatch):
    lock_rows(db, [request_row(11, 1), request_row(12, 2)], latest_revision=2)
    current_bands(db, (7, 7, 6, 6))
    monkeypatch.setattr(svc, "get_review_request_for_teacher", lambda db, submission_id: None)

    saved = svc.submit_teacher_review(db, teacher_id=9, submission_id=100, task_number=1, review=review(), now=NOW)

    assert saved.revision == 3
    sql = compiled(db.scalars.call_args.args[0])
    assert "results_overall.response_id = 1" in sql and "results_overall.revision = 2" in sql


def test_submit_review_allows_same_or_higher_bands(db, monkeypatch):
    lock_rows(db, [request_row(11, 1), request_row(12, 2)])
    current_bands(db, (6, 7, 5, 6))  # review() sends 7, 7, 6, 6: one raised, one raised, two the same
    monkeypatch.setattr(svc, "get_review_request_for_teacher", lambda db, submission_id: None)

    saved = svc.submit_teacher_review(db, teacher_id=9, submission_id=100, task_number=1, review=review(), now=NOW)

    assert saved.overall_band == 6.5


def test_submit_review_has_no_floor_when_the_ai_failed(db, monkeypatch):
    lock_rows(db, [request_row(11, 1), request_row(12, 2)], latest_revision=None)
    monkeypatch.setattr(svc, "get_review_request_for_teacher", lambda db, submission_id: None)

    saved = svc.submit_teacher_review(db, teacher_id=9, submission_id=100, task_number=1, review=review(band=1), now=NOW)

    assert saved.revision == 1
    db.scalars.assert_not_called()


# LIST TEACHERS

def test_list_teachers_returns_active_teachers_with_pending_counts(db):
    db.execute.return_value.all.return_value = [(user(4, "Jill", "Brown"), 13), (user(25, "Grace", "Okafor"), 0)]

    teachers = svc.list_teachers(db)

    assert teachers == [
        svc.TeacherSummary(4, "Jill", "Brown", "user4@example.com", 13),
        svc.TeacherSummary(25, "Grace", "Okafor", "user25@example.com", 0),
    ]
    sql = compiled(db.execute.call_args.args[0])
    assert "users.role_id = 2" in sql and "users.is_active IS true" in sql
    assert "count(DISTINCT submission_responses.submission_id)" in sql
    assert "review_requests.status = 'pending'" in sql
    assert "LEFT OUTER JOIN" in sql  # teachers with an empty queue are still listed