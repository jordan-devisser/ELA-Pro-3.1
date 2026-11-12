from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, Mock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

import app.services.review_requests as svc
import app.services.subscription_usage as svc_usage
from app.models.tables import ReviewRequests
from app.schemas.review_requests import ReviewRequestStatus as Status

NOW = datetime(2026, 10, 26, tzinfo=timezone.utc)


def assert_sql(statement, *fragments):
    sql = " ".join(str(statement.compile(
        dialect=postgresql.dialect(),
        compile_kwargs={"literal_binds": True},
    )).split())

    for fragment in fragments:
        assert fragment in sql


def rows(items):
    # Mimics db.scalars(...).all() and db.scalars(...).unique().all()
    result = MagicMock()
    result.all.return_value = items
    result.unique.return_value.all.return_value = items
    return result


def response(id, task_number, job_status="succeeded"):
    return NS(
        id=id,
        task=NS(task_type=NS(task_number=task_number)),
        grading_jobs=NS(status=job_status) if job_status else None,
    )


def request_row(response_id, status="pending"):
    return NS(
        response_id=response_id, status=status, requested_at=NOW, student_comment=None,
        closed_at=None if status == "pending" else NOW,
    )


@pytest.fixture
def db():
    return MagicMock(spec=Session)


@pytest.fixture(autouse=True)
def allowance(monkeypatch):
    # The plan's review allowance is tested in test_subscription_usage.py
    use = Mock(return_value=None)
    monkeypatch.setattr(svc, "use_review_allowance", use)
    return use


def setup_request(db, *, responses=None, active=(), graded=(1, 2), teacher_id=7):
    # Call order: lock submission, load responses, active requests, graded responses, pick teacher
    db.scalar.side_effect = [NS(id=100), teacher_id]
    db.scalars.side_effect = [
        rows(responses if responses is not None else [response(2, 2), response(1, 1)]),
        rows(list(active)),
        rows(list(graded)),
    ]


def request_review(db, **overrides):
    kwargs = dict(
        student_id=42, submission_id=100,
        task_1_comment="Check my coherence", task_2_comment=None, now=NOW,
    )
    kwargs.update(overrides)
    return svc.request_review_for_student(db, **kwargs)


# REQUEST A REVIEW

def test_request_creates_one_pending_row_per_task_for_one_teacher(db):
    setup_request(db)

    summary = request_review(db)

    created = db.add_all.call_args.args[0]
    assert all(isinstance(row, ReviewRequests) for row in created)
    assert [
        (row.response_id, row.assigned_to, row.status, row.requested_at, row.student_comment)
        for row in created
    ] == [
        (1, 7, "pending", NOW, "Check my coherence"),
        (2, 7, "pending", NOW, None),
    ]

    assert (summary.submission_id, summary.status, summary.requested_at) == (100, Status.pending, NOW)
    assert (summary.task_1.response_id, summary.task_1.task_number, summary.task_1.student_comment) == (1, 1, "Check my coherence")
    assert (summary.task_2.response_id, summary.task_2.task_number, summary.task_2.status) == (2, 2, Status.pending)

    db.flush.assert_called_once()
    db.commit.assert_not_called()

    assert_sql(
        db.scalar.call_args_list[0].args[0],
        "submissions.id = 100",
        "submissions.user_id = 42",
        "submissions.status = 'submitted'",
        "FOR UPDATE",
    )
    assert_sql(
        db.scalars.call_args_list[1].args[0],
        "submission_responses.submission_id = 100",
        "review_requests.status != 'cancelled'",
    )
    assert_sql(
        db.scalar.call_args_list[1].args[0],
        "users.role_id = 2",
        "users.is_active IS true",
        "ORDER BY random()",
        "LIMIT 1",
    )


@pytest.mark.parametrize("job_status, allowed", [
    ("pending", False),
    ("running", False),
    (None, False),
    ("failed", True),
    ("dead", True),
])
def test_request_waits_for_ai_but_allows_failed_grading(db, job_status, allowed):
    # Task 1 has a grade, task 2 does not
    setup_request(db, responses=[response(1, 1), response(2, 2, job_status)], graded=(1,))

    if allowed:
        request_review(db)
        db.add_all.assert_called_once()
    else:
        with pytest.raises(svc.ReviewRequestGradingPendingError):
            request_review(db)
        db.add_all.assert_not_called()


def test_request_uses_review_allowance_before_creating_rows(db, allowance):
    setup_request(db)

    request_review(db, buy_extra=True)

    allowance.assert_called_once_with(db, student_id=42, submission_id=100, buy_extra=True, now=NOW)


def test_request_over_allowance_creates_nothing(db, allowance):
    allowance.side_effect = svc_usage.QuotaExceededError(quota="reviews", used=0, limit=0, resets_at=NOW)
    setup_request(db)

    with pytest.raises(svc_usage.QuotaExceededError):
        request_review(db)

    db.add_all.assert_not_called()


@pytest.mark.parametrize("setup", [
    dict(active=[request_row(1), request_row(2)]),               # already requested
    dict(responses=[response(1, 1), response(2, 2, "pending")], graded=(1,)),  # still grading
])
def test_rejected_request_does_not_use_allowance(db, allowance, setup):
    setup_request(db, **setup)

    with pytest.raises((svc.ReviewRequestAlreadyExistsError, svc.ReviewRequestGradingPendingError)):
        request_review(db)

    allowance.assert_not_called()


def test_request_rejects_missing_or_unsubmitted_exam(db):
    db.scalar.side_effect = [None]

    with pytest.raises(svc.ReviewRequestSubmissionNotFoundError):
        request_review(db)

    db.scalars.assert_not_called()


def test_request_rejects_second_active_request(db):
    setup_request(db, active=[request_row(1), request_row(2)])

    with pytest.raises(svc.ReviewRequestAlreadyExistsError):
        request_review(db)

    db.add_all.assert_not_called()


def test_request_rejects_exam_without_both_tasks(db):
    setup_request(db, responses=[response(1, 1)])

    with pytest.raises(svc.ReviewRequestUnavailableError):
        request_review(db)

    db.add_all.assert_not_called()


def test_request_without_active_teacher_is_unavailable(db):
    setup_request(db, teacher_id=None)

    with pytest.raises(svc.ReviewRequestUnavailableError):
        request_review(db)

    db.add_all.assert_not_called()


# CANCEL A REVIEW

def cancel(db):
    return svc.cancel_review_request_for_student(db, student_id=42, submission_id=100, now=NOW)


def test_cancel_closes_both_pending_rows(db):
    active = [request_row(1), request_row(2)]
    db.scalar.return_value = NS(id=100)
    db.scalars.return_value = rows(active)

    cancel(db)

    assert [(row.status, row.closed_at) for row in active] == [("cancelled", NOW)] * 2
    db.flush.assert_called_once()
    db.commit.assert_not_called()
    assert_sql(
        db.scalars.call_args.args[0],
        "submission_responses.submission_id = 100",
        "review_requests.status != 'cancelled'",
        "FOR UPDATE OF review_requests",
    )


def test_cancel_rejects_missing_exam(db):
    db.scalar.return_value = None

    with pytest.raises(svc.ReviewRequestSubmissionNotFoundError):
        cancel(db)


def test_cancel_without_active_request(db):
    db.scalar.return_value = NS(id=100)
    db.scalars.return_value = rows([])

    with pytest.raises(svc.ReviewRequestNotFoundError):
        cancel(db)


def test_cancel_after_teacher_review_started(db):
    active = [request_row(1, "completed"), request_row(2)]
    db.scalar.return_value = NS(id=100)
    db.scalars.return_value = rows(active)

    with pytest.raises(svc.ReviewRequestNotCancellableError):
        cancel(db)

    assert active[1].status == "pending"
    db.flush.assert_not_called()


# ACTIVE REQUEST FOR THE FEEDBACK SCREEN

@pytest.mark.parametrize("statuses, expected", [
    (("pending", "pending"), Status.pending),
    (("completed", "pending"), Status.pending),
    (("completed", "completed"), Status.completed),
])
def test_active_review_request_combines_task_statuses(db, statuses, expected):
    db.scalars.return_value = rows([request_row(2, statuses[1]), request_row(1, statuses[0])])

    summary = svc.get_active_review_request(db, submission_id=100, response_1_id=1, response_2_id=2)

    assert summary.status == expected
    assert (summary.task_1.response_id, summary.task_2.response_id) == (1, 2)


def test_active_review_request_none_when_not_requested(db):
    db.scalars.return_value = rows([])

    assert svc.get_active_review_request(db, submission_id=100, response_1_id=1, response_2_id=2) is None