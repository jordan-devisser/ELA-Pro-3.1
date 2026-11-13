from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

import app.services.submission_results as svc
from app.schemas.submission import ExamType
from app.schemas.submission_results import SubmissionGradingState as ExamState, TaskGradingState as TaskState
from app.schemas.review_requests import ReviewRequestStatus


START = datetime(2026, 10, 1, tzinfo=timezone.utc)
CRITERIA = {
    1: NS(name="Task Response", sort_order=1),
    2: NS(name="Coherence and Cohesion", sort_order=2),
    3: NS(name="Lexical Resource", sort_order=3),
    4: NS(name="Grammatical Range and Accuracy", sort_order=4),
}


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


def submission(id=100, submitted=True):
    return NS(id=id, user_id=42, started_at=START, submitted_at=START + timedelta(minutes=55) if submitted else None)


def response(id, submission_id=100, task_type_id=1, job_status="succeeded"):
    task_number = 1 if task_type_id in (1, 3) else 2
    task_type = NS(name=f"Task type {task_type_id}", task_number=task_number, min_words=150 if task_number == 1 else 250)
    task = NS(id=id * 10, task_type_id=task_type_id, task_type=task_type, instruction=f"Question {id}", image_url=None)
    return NS(
        id=id, submission_id=submission_id, task=task, word_count=200, response_text="Cars are bad. Buses are good.",
        grading_jobs=NS(status=job_status) if job_status else None,
    )


def result(response_id, bands=(6, 6, 7, 7), revision=1, grader_type="ai", reviewer=None, annotations=()):
    details = [
        NS(
            criteria_id=criteria_id, band=Decimal(str(band)), comment=f"Comment {criteria_id}", criteria=CRITERIA[criteria_id],
            results_annotations=list(annotations) if criteria_id == 1 else [],
        )
        for criteria_id, band in zip([4, 3, 2, 1], reversed(bands))   # stored out of order on purpose
    ]
    return NS(
        response_id=response_id, revision=revision, grader_type=grader_type, users=reviewer,
        overall_band=svc.round_to_half_band(sum(Decimal(str(b)) for b in bands) / 4),
        feedback_summary=f"Summary r{revision}", graded_at=START + timedelta(hours=revision), results_detail=details,
    )


@pytest.fixture
def db():
    return MagicMock(spec=Session)


# GRADING STATES AND BANDS

@pytest.mark.parametrize("job_status, grader_type, expected", [
    ("pending", None, TaskState.pending),
    ("running", None, TaskState.pending),
    (None, None, TaskState.pending),
    ("failed", None, TaskState.failed),
    ("dead", None, TaskState.failed),
    ("succeeded", "ai", TaskState.ai_graded),
    ("succeeded", "human", TaskState.human_reviewed),
    ("dead", "human", TaskState.human_reviewed),
])
def test_task_grading_state(job_status, grader_type, expected):
    latest = NS(grader_type=grader_type) if grader_type else None

    assert svc._task_grading_state(job_status, latest) == expected


@pytest.mark.parametrize("state_1, state_2, expected", [
    (TaskState.ai_graded, TaskState.ai_graded, ExamState.ai_graded),
    (TaskState.human_reviewed, TaskState.human_reviewed, ExamState.human_reviewed),
    (TaskState.human_reviewed, TaskState.ai_graded, ExamState.partially_reviewed),
    (TaskState.pending, TaskState.ai_graded, ExamState.pending),
    (TaskState.pending, TaskState.failed, ExamState.failed),
    (TaskState.failed, TaskState.human_reviewed, ExamState.failed),
])
def test_submission_grading_state(state_1, state_2, expected):
    assert svc._submission_grading_state(state_1, state_2) == expected


@pytest.mark.parametrize("task_1, task_2, expected", [
    (6.0, 6.0, 6.0),
    (5.5, 6.0, 6.0),    # 5.83 -> 6.0
    (5.5, 8.0, 7.0),    # 7.17 -> 7.0
    (7.0, 6.0, 6.5),    # 6.33 -> 6.5
    (6.0, None, None),
    (None, 6.0, None),
])
def test_exam_overall_band_weights_task_2_double(task_1, task_2, expected):
    assert svc._exam_overall_band(task_1, task_2) == expected


# EXAM HISTORY

def test_list_returns_bands_states_and_exam_type_for_each_submission(db):
    db.scalars.side_effect = [
        rows([submission(100), submission(200)]),
        rows([response(1), response(2, task_type_id=2), response(3, 200, 3, "pending"), response(4, 200, 4)]),
        rows([result(1, revision=1), result(1, (5, 5, 5, 5), revision=2, grader_type="human"), result(2), result(4, (7, 7, 7, 7))]),
    ]

    first, second = svc.list_submission_summaries_for_student(db, student_id=42)

    assert (first.submission_id, first.exam_type, first.grading_state) == (100, ExamType.academic, ExamState.partially_reviewed)
    assert (first.task_1.grading_state, first.task_1.overall_band) == (TaskState.human_reviewed, 5.0)   # latest revision wins
    assert first.task_2.criteria == svc.CriteriaBands(6.0, 6.0, 7.0, 7.0)
    assert first.overall_band == 6.0   # (5.0 + 2 x 6.5) / 3

    assert (second.exam_type, second.grading_state, second.overall_band) == (ExamType.general, ExamState.pending, None)
    assert (second.task_1.grading_state, second.task_1.criteria) == (TaskState.pending, None)

    assert_sql(
        db.scalars.call_args_list[0].args[0],
        "submissions.user_id = 42",
        "submissions.status = 'submitted'",
        "ORDER BY submissions.submitted_at DESC, submissions.id DESC",
    )


def test_list_without_submissions_stops_after_one_query(db):
    db.scalars.side_effect = [rows([])]

    assert svc.list_submission_summaries_for_student(db, student_id=42) == []
    assert db.scalars.call_count == 1


def test_list_leaves_out_submission_without_both_tasks(db, monkeypatch):
    db.scalars.side_effect = [
        rows([submission(100), submission(200)]),
        rows([response(1), response(2, task_type_id=2), response(3, 200, 1)]),
        rows([]),
    ]
    monkeypatch.setattr(svc, "logger", MagicMock())

    summaries = svc.list_submission_summaries_for_student(db, student_id=42)

    assert [s.submission_id for s in summaries] == [100]
    svc.logger.warning.assert_called_once()


# EXAM FEEDBACK

def test_detail_returns_feedback_with_reviewer_names_and_sorted_annotations(db):
    teacher = NS(id=2, first_name="Evan", last_name="Miller")
    annotations = [
        NS(start_offset=14, end_offset=29, quoted_text="Buses are good.", feedback="Good"),
        NS(start_offset=0, end_offset=13, quoted_text="Cars are bad.", feedback="Develop this"),
    ]
    db.scalar.return_value = submission(100)
    db.scalars.side_effect = [
        rows([response(1), response(2, task_type_id=2, job_status="running")]),
        rows([result(1), result(1, revision=2, grader_type="human", reviewer=teacher, annotations=annotations)]),
        rows([])
    ]

    detail = svc.get_submission_detail_for_student(db, student_id=42, submission_id=100)

    task_1 = detail.task_1
    assert (task_1.instruction, task_1.min_words, task_1.response_text) == ("Question 1", 150, "Cars are bad. Buses are good.")
    assert (task_1.result.revision, task_1.result.grader_type) == (2, "human")
    assert task_1.result.reviewed_by == svc.Reviewer(user_id=2, first_name="Evan", last_name="Miller")
    assert [c.criterion for c in task_1.result.criteria] == ["task_response", "coherence_cohesion", "lexical_resource", "grammatical_range_accuracy"]
    assert task_1.result.criteria[0].name == "Task Achievement"
    assert [a.start_offset for a in task_1.result.criteria[0].annotations] == [0, 14]

    assert (detail.task_2.grading_state, detail.task_2.result) == (TaskState.pending, None)
    assert (detail.grading_state, detail.overall_band) == (ExamState.pending, None)

    assert_sql(
        db.scalar.call_args.args[0],
        "submissions.id = 100",
        "submissions.user_id = 42",
        "submissions.status = 'submitted'",
    )


def test_detail_ai_result_uses_task_response_name_for_task_2(db):
    db.scalar.return_value = submission(100)
    db.scalars.side_effect = [
        rows([response(1), response(2, task_type_id=2)]),
        rows([result(1), result(2)]),
        rows([])
    ]

    detail = svc.get_submission_detail_for_student(db, student_id=42, submission_id=100)

    assert detail.task_2.result.criteria[0].name == "Task Response"
    assert detail.task_2.result.reviewed_by is None
    assert detail.grading_state == ExamState.ai_graded


def test_detail_missing_or_unsubmitted_raises_not_found(db):
    db.scalar.return_value = None

    with pytest.raises(svc.SubmissionResultsNotFoundError):
        svc.get_submission_detail_for_student(db, student_id=42, submission_id=100)


def test_detail_without_both_tasks_raises_unavailable(db):
    db.scalar.return_value = submission(100)
    db.scalars.side_effect = [rows([response(1)])]

    with pytest.raises(svc.SubmissionResultsUnavailableError):
        svc.get_submission_detail_for_student(db, student_id=42, submission_id=100)

def test_detail_includes_active_review_request(db):
    db.scalar.return_value = submission(100)
    db.scalars.side_effect = [
        rows([response(1), response(2, task_type_id=2)]),
        rows([result(1), result(2)]),
        rows([
            NS(response_id=2, status="pending", requested_at=START, student_comment=None, closed_at=None),
            NS(response_id=1, status="pending", requested_at=START, student_comment="Check my coherence", closed_at=None),
        ]),
    ]

    detail = svc.get_submission_detail_for_student(db, student_id=42, submission_id=100)

    assert detail.review_request.status == ReviewRequestStatus.pending
    assert (detail.review_request.task_1.response_id, detail.review_request.task_1.student_comment) == (1, "Check my coherence")
    assert detail.review_request.task_2.response_id == 2




# PLAN RULES (history limits and detailed feedback)

FULL = svc.HistoryRules(limit=None, months=None, detailed_feedback=True)
FREE = svc.HistoryRules(limit=5, months=None, detailed_feedback=False)
TWELVE_MONTHS = svc.HistoryRules(limit=None, months=12, detailed_feedback=True)
CUTOFF = START - timedelta(days=365)


def test_list_applies_history_limits_to_the_query(db, monkeypatch):
    monkeypatch.setattr(svc, "history_cutoff", lambda rules: CUTOFF if rules.months else None)
    db.scalars.side_effect = [rows([])]

    svc.list_submission_summaries_for_student(db, student_id=42, rules=FREE)
    assert_sql(db.scalars.call_args.args[0], "ORDER BY submissions.submitted_at DESC, submissions.id DESC", "LIMIT 5")

    db.scalars.side_effect = [rows([])]
    svc.list_submission_summaries_for_student(db, student_id=42, rules=TWELVE_MONTHS)
    sql = db.scalars.call_args.args[0]
    assert_sql(sql, "submissions.submitted_at >= '2025-10-01 00:00:00+00:00'")
    assert "LIMIT" not in str(sql)


@pytest.mark.parametrize("rules, has_criteria", [(FULL, True), (FREE, False)])
def test_list_hides_criteria_bands_without_detailed_feedback(db, monkeypatch, rules, has_criteria):
    monkeypatch.setattr(svc, "history_cutoff", lambda rules: None)
    db.scalars.side_effect = [
        rows([submission(100)]),
        rows([response(1), response(2, task_type_id=2)]),
        rows([result(1), result(2)]),
    ]

    [summary] = svc.list_submission_summaries_for_student(db, student_id=42, rules=rules)

    assert (summary.task_1.criteria is not None) is has_criteria
    assert (summary.task_2.criteria is not None) is has_criteria
    assert summary.task_1.overall_band == 6.5   # the overall band is always shown


def detail_queries(db):
    db.scalars.side_effect = [
        rows([response(1), response(2, task_type_id=2)]),
        rows([result(1), result(2)]),
        rows([]),
    ]


def test_detail_hides_criteria_without_detailed_feedback(db, monkeypatch):
    monkeypatch.setattr(svc, "history_cutoff", lambda rules: None)
    db.scalar.side_effect = [submission(100), 0]   # the exam, then how many newer exams the Student has
    detail_queries(db)

    detail = svc.get_submission_detail_for_student(db, student_id=42, submission_id=100, rules=FREE)

    for task in (detail.task_1, detail.task_2):
        assert task.criteria is None
        assert task.result.criteria == ()
        assert (task.result.overall_band, task.result.feedback_summary) == (6.5, "Summary r1")


def test_detail_hides_exam_older_than_the_most_recent_n(db, monkeypatch):
    monkeypatch.setattr(svc, "history_cutoff", lambda rules: None)
    db.scalar.side_effect = [submission(100), 5]   # five newer exams, the plan shows five

    with pytest.raises(svc.SubmissionHistoryLimitedError):
        svc.get_submission_detail_for_student(db, student_id=42, submission_id=100, rules=FREE)

    assert_sql(
        db.scalar.call_args.args[0],
        "submissions.user_id = 42",
        "submissions.status = 'submitted'",
        "submissions.submitted_at > '2026-10-01 00:55:00+00:00' OR submissions.submitted_at = '2026-10-01 00:55:00+00:00' AND submissions.id > 100",
    )


def test_detail_hides_exam_older_than_the_plan_allows(db, monkeypatch):
    monkeypatch.setattr(svc, "history_cutoff", lambda rules: START + timedelta(hours=1))   # after this exam
    db.scalar.side_effect = [submission(100)]

    with pytest.raises(svc.SubmissionHistoryLimitedError):
        svc.get_submission_detail_for_student(db, student_id=42, submission_id=100, rules=TWELVE_MONTHS)


def test_detail_within_history_limits_keeps_full_feedback(db, monkeypatch):
    monkeypatch.setattr(svc, "history_cutoff", lambda rules: CUTOFF)
    db.scalar.side_effect = [submission(100)]
    detail_queries(db)

    detail = svc.get_submission_detail_for_student(db, student_id=42, submission_id=100, rules=TWELVE_MONTHS)

    assert len(detail.task_1.result.criteria) == 4