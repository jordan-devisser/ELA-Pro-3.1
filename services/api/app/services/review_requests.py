"""
The purpose of this file is to let a Student ask a Teacher to review the feedback on one of their exams, and to cancel that
request.

A review is requested for a whole exam, but it is stored as one review_requests row per task. This lets the Student leave a
separate comment on each task, and lets a Teacher complete each task's review on its own. Both rows are always created
together and cancelled together, so one active (not cancelled) row per task means one active request per exam. The
ux_review_requests_one_active index backs this up in the database. A cancelled request does not use up the exam's one request.

request_review_for_student() creates the request. The procedure is as follows:

1) Lock the Student's submitted exam row (FOR UPDATE), so two near-simultaneous requests for the same exam run one after the
other. An exam that does not exist, belongs to another Student, or has not been submitted raises
ReviewRequestSubmissionNotFoundError, so the route can answer 404 without revealing whether the exam exists.

2) Load the exam's two responses. An exam without exactly one response per task raises ReviewRequestUnavailableError.

3) Reject the request with ReviewRequestAlreadyExistsError if the exam already has an active request.

4) Reject the request with ReviewRequestGradingPendingError while either task is still waiting for the AI. A task the AI failed
to grade can still be reviewed, since a teacher can grade it from scratch.

5) Pick one random active teacher and assign both tasks to them. Every teacher can see and work on every request, so this
only decides whose queue the request starts in. If there are no active teachers, raise ReviewRequestUnavailableError.

6) Use one of the Student's teacher reviews for this month (see services/subscription_usage.py). If they have none left, buy an
extra review when buy_extra is set and their plan sells them; otherwise raise QuotaExceededError. This comes after every other
check, so nothing is bought for a request that is then rejected.

7) Add a pending row for each task and flush. The caller (the API route handler) commits the transaction, or rolls it back.

cancel_review_request_for_student() cancels the exam's active request, but only while both tasks are still pending. Once a
teacher has reviewed either task, ReviewRequestNotCancellableError is raised.

get_active_review_request() returns the exam's active request, or None, for the exam feedback screen.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.models.tables import ResultsOverall, ReviewRequests, SubmissionResponses, Submissions, Tasks, Users
from app.schemas.me import UserRoleEnum
from app.schemas.submission import SubmissionStatusEnum
from app.schemas.review_requests import ReviewRequestStatus
from app.services.subscription_usage import use_review_allowance

logger = logging.getLogger("uvicorn.error")

FAILED_JOB_STATUSES = {"failed", "dead"}

# EXCEPTION TYPES

class ReviewRequestSubmissionNotFoundError(Exception):
    pass

class ReviewRequestUnavailableError(Exception):
    pass

class ReviewRequestAlreadyExistsError(Exception):
    pass

class ReviewRequestGradingPendingError(Exception):
    pass

class ReviewRequestNotFoundError(Exception):
    pass

class ReviewRequestNotCancellableError(Exception):
    pass

# INTERNAL DATA CLASSES

@dataclass(frozen=True)
class ReviewRequestTask:
    response_id: int
    task_number: int
    status: ReviewRequestStatus
    student_comment: str | None
    closed_at: datetime | None

@dataclass(frozen=True)
class ReviewRequestSummary:
    submission_id: int
    requested_at: datetime
    status: ReviewRequestStatus
    task_1: ReviewRequestTask
    task_2: ReviewRequestTask

# REQUEST A REVIEW PROCEDURE

def request_review_for_student(
        db: Session,
        *,
        student_id: int,
        submission_id: int,
        task_1_comment: str | None,
        task_2_comment: str | None,
        buy_extra: bool = False,
        now: datetime | None = None
) -> ReviewRequestSummary:
    submission = _lock_submitted_submission(db, student_id=student_id, submission_id=submission_id)
    response_1, response_2 = _load_responses(db, submission.id)

    if _active_requests(db, submission.id):
        raise ReviewRequestAlreadyExistsError()

    if _grading_pending(db, [response_1, response_2]):
        raise ReviewRequestGradingPendingError()

    teacher_id = db.scalar(
        select(Users.id)
        .where(
            Users.role_id == UserRoleEnum.TEACHER.database_id,
            Users.is_active.is_(True)
        )
        .order_by(func.random())
        .limit(1)
    )
    if teacher_id is None:
        # Internal Detail: Requested a review while no Teacher account exists
        raise ReviewRequestUnavailableError("Teacher review is temporarily unavailable. Please try again later. (7c6399)")

    requested_at = now or datetime.now(timezone.utc)

    use_review_allowance(
        db,
        student_id=student_id,
        submission_id=submission.id,
        buy_extra=buy_extra,
        now=requested_at
    )

    request_1 = ReviewRequests(
        response_id=response_1.id,
        assigned_to=teacher_id,
        status=ReviewRequestStatus.pending.value,
        requested_at=requested_at,
        student_comment=task_1_comment
    )
    request_2 = ReviewRequests(
        response_id=response_2.id,
        assigned_to=teacher_id,
        status=ReviewRequestStatus.pending.value,
        requested_at=requested_at,
        student_comment=task_2_comment
    )
    db.add_all([request_1, request_2])
    db.flush()

    return _to_summary(submission.id, request_1, request_2)

# CANCEL A REVIEW

def cancel_review_request_for_student(
        db: Session,
        *,
        student_id: int,
        submission_id: int,
        now: datetime | None = None
) -> None:
    submission = _lock_submitted_submission(db, student_id=student_id, submission_id=submission_id)
    requests = _active_requests(db, submission.id, for_update=True)

    if not requests:
        raise ReviewRequestNotFoundError()

    if any(request.status != ReviewRequestStatus.pending.value for request in requests):
        raise ReviewRequestNotCancellableError()

    closed_at = now or datetime.now(timezone.utc)
    for request in requests:
        request.status = ReviewRequestStatus.cancelled.value
        request.closed_at = closed_at

    db.flush()

# EXAM FEEDBACK HELPER

def get_active_review_request(
        db: Session,
        *,
        submission_id: int,
        response_1_id: int,
        response_2_id: int
) -> ReviewRequestSummary | None:
    by_response = {request.response_id: request for request in _active_requests(db, submission_id)}

    if not by_response:
        return None

    if set(by_response) != {response_1_id, response_2_id}:
        logger.warning("Submission %s has an active review request for only some of its tasks", submission_id)
        return None

    return _to_summary(submission_id, by_response[response_1_id], by_response[response_2_id])

# LOADING HELPERS

def _lock_submitted_submission(db: Session, *, student_id: int, submission_id: int) -> Submissions:
    submission = db.scalar(
        select(Submissions)
        .where(
            Submissions.id == submission_id,
            Submissions.user_id == student_id,
            Submissions.status == SubmissionStatusEnum.SUBMITTED
        )
        .with_for_update()
    )

    if submission is None:
        raise ReviewRequestSubmissionNotFoundError()

    return submission

def _load_responses(db: Session, submission_id: int) -> tuple[SubmissionResponses, SubmissionResponses]:
    responses = db.scalars(
        select(SubmissionResponses)
        .options(
            joinedload(SubmissionResponses.task).joinedload(Tasks.task_type),
            joinedload(SubmissionResponses.grading_jobs)
        )
        .where(SubmissionResponses.submission_id == submission_id)
    ).unique().all()

    by_task_number = {response.task.task_type.task_number: response for response in responses}

    if len(responses) != 2 or set(by_task_number) != {1, 2}:
        # Internal Detail: Submission does not have exactly one response for each Task.
        raise ReviewRequestUnavailableError("Teacher review is temporarily unavailable. Please try again later, or contact your administrator. (f3b9c5)")

    return by_task_number[1], by_task_number[2]

def _active_requests(db: Session, submission_id: int, *, for_update: bool = False) -> list[ReviewRequests]:
    query = (
        select(ReviewRequests)
        .join(SubmissionResponses, ReviewRequests.response_id == SubmissionResponses.id)
        .where(
            SubmissionResponses.submission_id == submission_id,
            ReviewRequests.status != ReviewRequestStatus.cancelled.value
        )
    )

    if for_update:
        query = query.with_for_update(of=ReviewRequests)

    return list(db.scalars(query).all())

def _grading_pending(db: Session, responses: list[SubmissionResponses]) -> bool:
    graded_ids = set(
        db.scalars(
            select(ResultsOverall.response_id)
            .where(ResultsOverall.response_id.in_([response.id for response in responses]))
        ).all()
    )

    # Same rule as the feedback screen: a saved grade or a failed job means the task is no longer waiting for the AI
    for response in responses:
        if response.id in graded_ids:
            continue
        job = response.grading_jobs
        if job is None or job.status not in FAILED_JOB_STATUSES:
            return True

    return False

# CONVERSION HELPERS

def _to_summary(submission_id: int, request_1: ReviewRequests, request_2: ReviewRequests) -> ReviewRequestSummary:
    statuses = {request_1.status, request_2.status}
    status = (
        ReviewRequestStatus.pending
        if ReviewRequestStatus.pending.value in statuses
        else ReviewRequestStatus.completed
    )

    return ReviewRequestSummary(
        submission_id=submission_id,
        requested_at=request_1.requested_at,
        status=status,
        task_1=_to_task(request_1, 1),
        task_2=_to_task(request_2, 2)
    )

def _to_task(request: ReviewRequests, task_number: int) -> ReviewRequestTask:
    return ReviewRequestTask(
        response_id=request.response_id,
        task_number=task_number,
        status=ReviewRequestStatus(request.status),
        student_comment=request.student_comment,
        closed_at=request.closed_at
    )