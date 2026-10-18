"""
The purpose of this file is to provide the services that move a grading job through its life: claiming a job that is due,
building the prompts for it, and saving Gemini's grade (or the reason grading failed) back to the database.

The grading worker (app/workers/grading_jobs.py) calls these functions in separate, short transactions, so that no row locks
or database connections are held while we wait for Gemini, which can take up to a minute:

1) claim_next_grading_job() and build_grading_request() [first transaction]

Find the job that has been waiting longest, mark it 'running' with this worker's id, and build the prompts from the response,
its task and its task type. FOR UPDATE SKIP LOCKED means two workers can never claim the same job, so it is safe for more than
one copy of the API (and therefore more than one worker) to be running at once.

A job is due when it is 'pending' and its next_attempt_at has passed, or when it has been 'running' for longer than
STALE_LOCK_MINUTES. The second case recovers jobs whose worker stopped part-way through, e.g. because the container restarted
during a deploy.

Only jobs for task numbers that have band descriptors (see DESCRIPTOR_FILES in app/core/prompts.py) are claimed. Task 1 jobs
therefore stay 'pending' until Task 1 descriptors are added, and are then graded automatically.

2) request_grade() in app/core/gemini.py [no transaction]

3a) save_grading_result() [second transaction]

Write one results_overall row (the next revision number for this response, grader_type 'ai'), one results_detail row per
criterion, and one results_annotations row for every quote that can be found in the student's writing. Quotes that cannot be
found are dropped and reported back to the caller, because we cannot work out where to highlight them. Mark the job 'succeeded'.

3b) record_grading_failure() [second transaction]

If the error might fix itself and attempts remain, the job goes back to 'pending' with a later next_attempt_at.
If attempts have run out, the job becomes 'dead'. If the error will not fix itself (e.g. a bad API key), the job becomes 'failed'.

Before writing anything, 3a and 3b check that this worker still owns the job. If another worker reclaimed it as stale in the
meantime, a GradingJobLostError is raised and our result is discarded, so a response is never graded twice by the same job.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.core.prompts import DESCRIPTOR_FILES, build_student_prompt, build_system_prompt
from app.models.tables import (
    GradingJobs,
    ResultsAnnotations,
    ResultsDetail,
    ResultsOverall,
    SubmissionResponses,
    Tasks,
    TaskTypes
)
from app.schemas.grading import CRITERIA_IDS, GeminiCriteria, GeminiCriterionGrade, GeminiGrade

# A job that has been 'running' for longer than this is assumed to belong to a worker that has stopped
STALE_LOCK_MINUTES = 10

# Waits between attempts double each time (1, 2, 4, 8... minutes), up to this limit
MAX_RETRY_DELAY_MINUTES = 60

LAST_ERROR_MAX_CHARS = 2000

BLANK_RESPONSE_COMMENT = "No writing was submitted for this task, so this criterion could not be assessed."
BLANK_RESPONSE_SUMMARY = "No writing was submitted for this task. Write a response next time to receive feedback and a band score."

# EXCEPTION TYPES

class GradingJobLostError(Exception):
    pass

# INTERNAL DATA CLASSES

@dataclass(frozen=True)
class ClaimedGradingJob:
    job_id: int
    response_id: int
    attempt_count: int

@dataclass(frozen=True)
class GradingRequest:
    job_id: int
    response_id: int
    response_text: str
    word_count: int
    system_prompt: str
    student_prompt: str

@dataclass(frozen=True)
class SavedGradingResult:
    job_id: int
    overall_id: int
    revision: int
    overall_band: Decimal
    annotation_count: int
    dropped_quotes: tuple[str, ...]

# CLAIM A JOB PROCEDURE & HELPERS

def claim_next_grading_job(
        db: Session,
        *,
        worker_id: str,
        now: datetime
) -> ClaimedGradingJob | None:
    stale_before = now - timedelta(minutes=STALE_LOCK_MINUTES)

    while True:
        job = db.scalar(
            select(GradingJobs)
            .join(SubmissionResponses, GradingJobs.response_id == SubmissionResponses.id)
            .join(Tasks, SubmissionResponses.task_id == Tasks.id)
            .join(TaskTypes, Tasks.task_type_id == TaskTypes.id)
            .where(
                TaskTypes.task_number.in_(gradable_task_numbers()),
                or_(
                    and_(GradingJobs.status == "pending", GradingJobs.next_attempt_at <= now),
                    and_(GradingJobs.status == "running", GradingJobs.locked_at < stale_before)
                )
            )
            .order_by(GradingJobs.next_attempt_at, GradingJobs.id)
            .limit(1)
            .with_for_update(of=GradingJobs, skip_locked=True)
        )

        if job is None:
            return None

        # Only reachable for a stale job whose worker stopped during its final attempt. Close it and look for another.
        if job.attempt_count >= job.max_attempts:
            _close_job(job, status="dead", error="The worker stopped during the final attempt", now=now)
            db.flush()
            continue

        job.status = "running"
        job.locked_by = worker_id
        job.locked_at = now
        job.attempt_count += 1
        db.flush()

        return ClaimedGradingJob(
            job_id=job.id,
            response_id=job.response_id,
            attempt_count=job.attempt_count
        )

def gradable_task_numbers() -> list[int]:
    return sorted(DESCRIPTOR_FILES)

def build_grading_request(db: Session, claimed: ClaimedGradingJob) -> GradingRequest:
    response = db.scalar(
        select(SubmissionResponses)
        .options(joinedload(SubmissionResponses.task).joinedload(Tasks.task_type))
        .where(SubmissionResponses.id == claimed.response_id)
    )

    return GradingRequest(
        job_id=claimed.job_id,
        response_id=response.id,
        response_text=response.response_text,
        word_count=response.word_count,
        system_prompt=build_system_prompt(response.task.task_type.task_number),
        student_prompt=build_student_prompt(response)
    )

def build_blank_response_grade() -> GeminiGrade:
    # Band 0 is for a task that was not attempted, so there is nothing for Gemini to read
    criterion = GeminiCriterionGrade(annotations=[], comment=BLANK_RESPONSE_COMMENT, band=0)

    return GeminiGrade(
        criteria=GeminiCriteria(
            task_response=criterion,
            coherence_cohesion=criterion,
            lexical_resource=criterion,
            grammatical_range_accuracy=criterion
        ),
        feedback_summary=BLANK_RESPONSE_SUMMARY
    )

# SAVE A GRADE PROCEDURE & HELPERS

def save_grading_result(
        db: Session,
        *,
        job_id: int,
        worker_id: str,
        grade: GeminiGrade,
        response_text: str,
        now: datetime
) -> SavedGradingResult:
    job = _lock_owned_job(db, job_id=job_id, worker_id=worker_id)

    latest_revision = db.scalar(
        select(func.max(ResultsOverall.revision))
        .where(ResultsOverall.response_id == job.response_id)
    )
    revision = (latest_revision or 0) + 1

    criterion_grades = {field: getattr(grade.criteria, field) for field in CRITERIA_IDS}
    overall_band = calculate_overall_band([criterion.band for criterion in criterion_grades.values()])

    overall = ResultsOverall(
        response_id=job.response_id,
        revision=revision,
        grader_type="ai",
        graded_by=None,
        overall_band=overall_band,
        feedback_summary=grade.feedback_summary,
        graded_at=now
    )
    db.add(overall)
    db.flush()

    details: dict[str, ResultsDetail] = {}
    for field, criteria_id in CRITERIA_IDS.items():
        detail = ResultsDetail(
            overall_id=overall.id,
            criteria_id=criteria_id,
            band=_to_band(criterion_grades[field].band),
            comment=criterion_grades[field].comment
        )
        db.add(detail)
        details[field] = detail
    db.flush()

    annotation_count = 0
    dropped_quotes: list[str] = []

    for field, detail in details.items():
        annotations = criterion_grades[field].annotations
        spans = locate_quotes(response_text, [annotation.quote for annotation in annotations])

        for annotation, span in zip(annotations, spans):
            if span is None:
                dropped_quotes.append(annotation.quote)
                continue

            db.add(
                ResultsAnnotations(
                    detail_id=detail.id,
                    start_offset=span[0],
                    end_offset=span[1],
                    quoted_text=annotation.quote,
                    feedback=annotation.feedback
                )
            )
            annotation_count += 1

    _close_job(job, status="succeeded", error=None, now=now)
    db.flush()

    return SavedGradingResult(
        job_id=job.id,
        overall_id=overall.id,
        revision=revision,
        overall_band=overall_band,
        annotation_count=annotation_count,
        dropped_quotes=tuple(dropped_quotes)
    )

def calculate_overall_band(bands: list[float]) -> Decimal:
    # The average of the criteria bands, rounded to the nearest half band, with quarters rounding up (e.g. 6.25 -> 6.5,
    # 6.75 -> 7.0). TODO: Confirm this rounding rule with the client.
    total = sum(Decimal(str(band)) for band in bands)
    half_bands = (total * 2 / len(bands)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return (half_bands / 2).quantize(Decimal("0.1"))

def locate_quotes(text: str, quotes: list[str]) -> list[tuple[int, int] | None]:
    # Returns (start_offset, end_offset) for each quote, or None when the quote is not in the text. Offsets count Unicode
    # characters, the same way Python and Postgres do. If the same quote is given twice, the second one is matched to the
    # next place it appears, so both annotations are not placed on the same words.
    spans: list[tuple[int, int] | None] = []
    used: set[tuple[int, str]] = set()

    for quote in quotes:
        if not quote.strip():
            spans.append(None)
            continue

        start = text.find(quote)
        while start != -1 and (start, quote) in used:
            start = text.find(quote, start + 1)

        if start == -1:
            spans.append(None)
            continue

        used.add((start, quote))
        spans.append((start, start + len(quote)))

    return spans

def _to_band(band: float) -> Decimal:
    return Decimal(str(band)).quantize(Decimal("0.1"))

# RECORD A FAILURE PROCEDURE & HELPERS

def record_grading_failure(
        db: Session,
        *,
        job_id: int,
        worker_id: str,
        error: str,
        retryable: bool,
        now: datetime
) -> str:
    job = _lock_owned_job(db, job_id=job_id, worker_id=worker_id)

    if retryable and job.attempt_count < job.max_attempts:
        job.status = "pending"
        job.next_attempt_at = now + retry_delay(job.attempt_count)
        job.last_error = _trim_error(error)
        job.locked_by = None
        job.locked_at = None
    elif retryable:
        _close_job(job, status="dead", error=error, now=now)
    else:
        _close_job(job, status="failed", error=error, now=now)

    db.flush()
    return job.status

def retry_delay(attempt_count: int) -> timedelta:
    return timedelta(minutes=min(2 ** (attempt_count - 1), MAX_RETRY_DELAY_MINUTES))

# SHARED HELPERS

def _lock_owned_job(db: Session, *, job_id: int, worker_id: str) -> GradingJobs:
    job = db.scalar(
        select(GradingJobs)
        .where(GradingJobs.id == job_id)
        .with_for_update()
    )

    if job is None or job.status != "running" or job.locked_by != worker_id:
        raise GradingJobLostError()

    return job

def _close_job(job: GradingJobs, *, status: str, error: str | None, now: datetime) -> None:
    job.status = status
    job.last_error = _trim_error(error) if error else None
    job.completed_at = now
    job.locked_by = None
    job.locked_at = None

def _trim_error(error: str) -> str:
    return error[:LAST_ERROR_MAX_CHARS]