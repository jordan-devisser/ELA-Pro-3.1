from datetime import datetime, timedelta, timezone
from decimal import Decimal
from itertools import count
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

import app.services.grading as svc
from app.core.prompts import PromptError
from app.models.tables import GradingJobs, ResultsAnnotations, ResultsDetail, ResultsOverall
from app.schemas.grading import GeminiGrade

NOW = datetime(2026, 10, 17, tzinfo=timezone.utc)
ESSAY = "Cars are bad.\r\nI think cars are useful. Cars are useful."
CRITERIA_FIELDS = ["task_response", "coherence_cohesion", "lexical_resource", "grammatical_range_accuracy"]


def assert_sql(statement, *fragments):
    sql = " ".join(str(statement.compile(
        dialect=postgresql.dialect(),
        compile_kwargs={"literal_binds": True},
    )).split())

    for fragment in fragments:
        assert fragment in sql


def build_grade(bands=(6, 7, 6, 6), quotes=("Cars are useful.",)) -> GeminiGrade:
    return GeminiGrade.model_validate({
        "criteria": {
            field: {
                "annotations": [{"quote": quote, "feedback": f"Feedback on {quote}"} for quote in quotes],
                "comment": f"Comment for {field}",
                "band": band,
            }
            for field, band in zip(CRITERIA_FIELDS, bands)
        },
        "feedback_summary": "Summary for the student",
    })


def running_job(**overrides) -> GradingJobs:
    values = {
        "id": 7,
        "response_id": 70,
        "status": "running",
        "attempt_count": 1,
        "max_attempts": 5,
        "locked_by": "worker-a",
        "locked_at": NOW,
        "next_attempt_at": NOW,
        "last_error": None,
        "completed_at": None,
    }
    values.update(overrides)
    return GradingJobs(**values)


@pytest.fixture
def db():
    session = MagicMock(spec=Session)
    session.added = []
    session.add.side_effect = session.added.append
    ids = count(500)

    def flush():
        for obj in session.added:
            if isinstance(obj, (ResultsOverall, ResultsDetail)) and obj.id is None:
                obj.id = next(ids)

    session.flush.side_effect = flush
    return session


# OVERALL BAND, QUOTES AND RETRY DELAYS

@pytest.mark.parametrize("bands, expected", [
    ([6, 6, 6, 6], "6.0"),
    ([6, 6, 6, 7], "6.5"),
    ([6, 6, 7, 7], "6.5"),
    ([6, 7, 7, 7], "7.0"),
    ([5.5, 6, 6, 6], "6.0"),
    ([0, 0, 0, 0], "0.0"),
    ([9, 9, 9, 9], "9.0"),
])
def test_calculate_overall_band_rounds_to_nearest_half_band(bands, expected):
    assert svc.calculate_overall_band(bands) == Decimal(expected)


def test_locate_quotes_finds_offsets_and_reports_missing_quotes():
    spans = svc.locate_quotes(ESSAY, ["Cars are bad.", "not in the essay", "   "])

    assert spans == [(0, 13), None, None]
    assert ESSAY[0:13] == "Cars are bad."


def test_locate_quotes_moves_repeated_quotes_to_the_next_occurrence():
    spans = svc.locate_quotes(ESSAY, ["Cars are useful.", "Cars are useful.", "Cars are useful."])

    first, second, third = spans
    assert ESSAY[first[0]:first[1]] == "Cars are useful."
    assert second is None
    assert third is None


def test_locate_quotes_allows_different_quotes_to_overlap():
    spans = svc.locate_quotes(ESSAY, ["I think cars", "think cars are useful"])

    assert spans[0][1] > spans[1][0]


@pytest.mark.parametrize("attempt_count, minutes", [(1, 1), (2, 2), (3, 4), (5, 16), (10, 60)])
def test_retry_delay_doubles_up_to_the_limit(attempt_count, minutes):
    assert svc.retry_delay(attempt_count) == timedelta(minutes=minutes)


# CLAIMING JOBS

def test_claim_marks_job_running_and_counts_the_attempt(db):
    job = running_job(status="pending", attempt_count=0, locked_by=None, locked_at=None)
    db.scalar.return_value = job

    claimed = svc.claim_next_grading_job(db, worker_id="worker-b", now=NOW)

    assert claimed == svc.ClaimedGradingJob(job_id=7, response_id=70, attempt_count=1)
    assert (job.status, job.locked_by, job.locked_at) == ("running", "worker-b", NOW)

    assert_sql(
        db.scalar.call_args.args[0],
        "FOR UPDATE OF grading_jobs SKIP LOCKED",
        "tasks.task_type_id IN (1, 2, 3, 4)",
        "grading_jobs.status = 'pending'",
        "grading_jobs.status = 'running'",
        "ORDER BY grading_jobs.next_attempt_at, grading_jobs.id",
    )


def test_claim_returns_none_when_no_job_is_due(db):
    db.scalar.return_value = None

    assert svc.claim_next_grading_job(db, worker_id="worker-b", now=NOW) is None


def test_claim_closes_stale_job_that_used_its_final_attempt(db):
    exhausted = running_job(id=1, attempt_count=5, locked_at=NOW - timedelta(hours=1))
    waiting = running_job(id=2, status="pending", attempt_count=0, locked_by=None, locked_at=None)
    db.scalar.side_effect = [exhausted, waiting]

    claimed = svc.claim_next_grading_job(db, worker_id="worker-b", now=NOW)

    assert claimed.job_id == 2
    assert (exhausted.status, exhausted.completed_at, exhausted.locked_by) == ("dead", NOW, None)
    assert "final attempt" in exhausted.last_error


# BUILDING THE REQUEST

def build_response(task_type_id=2, word_count=8):
    task_type = NS(name="Academic Task 2", task_number=2, min_words=250, max_words=750)
    task = NS(instruction="Discuss both views.", task_type_id=task_type_id, task_type=task_type)
    return NS(id=70, task=task, response_text=ESSAY, word_count=word_count)


def test_build_grading_request_builds_prompts_from_the_response(db):
    db.scalar.return_value = build_response()

    request = svc.build_grading_request(db, svc.ClaimedGradingJob(7, 70, 1))

    assert (request.job_id, request.response_id, request.task_number, request.word_count) == (7, 70, 2, 8)
    assert request.response_text == ESSAY
    assert request.system_prompt.startswith("# Your role")
    assert "<student_writing>\n" + ESSAY in request.student_prompt


def test_build_grading_request_raises_for_task_type_without_prompts(db):
    db.scalar.return_value = build_response(task_type_id=99)

    with pytest.raises(PromptError):
        svc.build_grading_request(db, svc.ClaimedGradingJob(7, 70, 1))


@pytest.mark.parametrize("text, expected", [
    ("Test test TEST test.", 1),
    ("Cars are bad. Buses are good, and cars aren't.", 7),   # "aren't" is one word, as in word_count
    ("", 0),
])
def test_count_distinct_words_ignores_case(text, expected):
    assert svc.count_distinct_words(text) == expected


# SAVING RESULTS

def test_save_writes_overall_detail_and_annotation_rows(db):
    job = running_job()
    db.scalar.side_effect = [job, 1]

    saved = svc.save_grading_result(
        db, job_id=7, worker_id="worker-a", grade=build_grade(quotes=("Cars are bad.", "missing quote")),
        response_text=ESSAY, now=NOW,
    )

    overall = [obj for obj in db.added if isinstance(obj, ResultsOverall)]
    details = [obj for obj in db.added if isinstance(obj, ResultsDetail)]
    annotations = [obj for obj in db.added if isinstance(obj, ResultsAnnotations)]

    assert len(overall) == 1
    assert (overall[0].response_id, overall[0].revision, overall[0].grader_type, overall[0].graded_by) == (70, 2, "ai", None)
    assert overall[0].overall_band == Decimal("6.5")
    assert overall[0].feedback_summary == "Summary for the student"

    assert [(d.criteria_id, d.band, d.overall_id) for d in details] == [
        (1, Decimal("6.0"), overall[0].id),
        (2, Decimal("7.0"), overall[0].id),
        (3, Decimal("6.0"), overall[0].id),
        (4, Decimal("6.0"), overall[0].id),
    ]

    assert len(annotations) == 4
    assert {a.detail_id for a in annotations} == {d.id for d in details}
    assert all((a.start_offset, a.end_offset, a.quoted_text) == (0, 13, "Cars are bad.") for a in annotations)

    assert saved.annotation_count == 4
    assert saved.dropped_quotes == ("missing quote",) * 4
    assert (job.status, job.completed_at, job.locked_by, job.locked_at) == ("succeeded", NOW, None, None)


def test_save_starts_at_revision_one_for_a_new_response(db):
    db.scalar.side_effect = [running_job(), None]

    saved = svc.save_grading_result(
        db, job_id=7, worker_id="worker-a", grade=build_grade(), response_text=ESSAY, now=NOW,
    )

    assert saved.revision == 1


@pytest.mark.parametrize("job", [
    None,
    running_job(locked_by="worker-b"),
    running_job(status="pending"),
    running_job(status="succeeded"),
])
def test_save_refuses_job_this_worker_no_longer_owns(db, job):
    db.scalar.return_value = job

    with pytest.raises(svc.GradingJobLostError):
        svc.save_grading_result(
            db, job_id=7, worker_id="worker-a", grade=build_grade(), response_text=ESSAY, now=NOW,
        )

    assert db.added == []


# RECORDING FAILURES

def test_retryable_failure_with_attempts_left_goes_back_to_pending(db):
    job = running_job(attempt_count=2)
    db.scalar.return_value = job

    status = svc.record_grading_failure(
        db, job_id=7, worker_id="worker-a", error="Gemini API error 503", retryable=True, now=NOW,
    )

    assert status == "pending"
    assert job.next_attempt_at == NOW + timedelta(minutes=2)
    assert (job.last_error, job.locked_by, job.locked_at, job.completed_at) == ("Gemini API error 503", None, None, None)


def test_retryable_failure_on_final_attempt_is_dead(db):
    job = running_job(attempt_count=5)
    db.scalar.return_value = job

    status = svc.record_grading_failure(
        db, job_id=7, worker_id="worker-a", error="Gemini API error 503", retryable=True, now=NOW,
    )

    assert (status, job.completed_at) == ("dead", NOW)


def test_non_retryable_failure_is_failed_and_error_is_trimmed(db):
    job = running_job()
    db.scalar.return_value = job

    status = svc.record_grading_failure(
        db, job_id=7, worker_id="worker-a", error="x" * 5000, retryable=False, now=NOW,
    )

    assert (status, job.completed_at) == ("failed", NOW)
    assert len(job.last_error) == svc.LAST_ERROR_MAX_CHARS


def test_failure_refuses_job_this_worker_no_longer_owns(db):
    db.scalar.return_value = running_job(locked_by="worker-b")

    with pytest.raises(svc.GradingJobLostError):
        svc.record_grading_failure(
            db, job_id=7, worker_id="worker-a", error="boom", retryable=True, now=NOW,
        )