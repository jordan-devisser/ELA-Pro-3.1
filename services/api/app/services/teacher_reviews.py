"""
The purpose of this file is to let Teachers work through the review requests that Students make (see
services/review_requests.py for how a Student makes and cancels a request).

Every teacher can see and work on every request, helpdesk-style. Each request is assigned to one teacher, but that only decides
whose queue it starts in. Requests are made per exam and stored per task (one review_requests row per task), so everything here
groups the two task rows back into one request per exam.

list_review_requests_for_teacher() returns review requests, one per exam, filtered by status and optionally by teacher:
- 'pending' (the default) means at least one task is still waiting for a teacher. These come oldest first, like a queue.
- 'completed' means both tasks have been reviewed. These come newest first.
- None means both. Cancelled requests are never returned.

list_teachers() returns every active teacher, with how many exams are waiting in their queue, so the frontend can offer a
list to reassign requests to.

get_review_request_for_teacher() returns one exam's active request, or None, for the teacher's exam screen.
get_review_request_statuses() returns the request status of each exam that has one, for the teacher's exam list.

reassign_review_request() moves an exam's request to another active teacher's queue. Only the tasks that are still pending
move. A task that has already been reviewed stays with the teacher who reviewed it.

submit_teacher_review() saves a teacher's review of one task. The procedure is as follows:

1) Lock the exam row (FOR UPDATE), then its active request rows. This is the same order the Student's cancel uses, so the two
cannot deadlock, and two teachers saving a review of the same task at the same time run one after the other.

2) Raise ReviewRequestNotFoundError if the exam has no active request, and TeacherReviewAlreadyCompletedError if this task has
already been reviewed.

3) Find each annotation's quote in the Student's writing. If any quote cannot be found, nothing is saved, and
TeacherReviewQuotesNotFoundError lists the quotes so the teacher can fix them. (The AI's unfound quotes are dropped instead,
because nobody is there to fix them.)

    3b) As in IELTS, a review can keep a grade the same or raise it, but never lower it. If any criterion's band is below the
    task's current band for that criterion (the AI's grade), nothing is saved and TeacherReviewLowersGradeError
    lists those criteria. A task with no grade yet (the AI failed) can be given any bands.

4) Save the review as a new results revision (grader_type 'human', graded_by the teacher), with one results_detail row per
criterion and one results_annotations row per annotation. The overall band is worked out the same way as for the AI. A teacher
who agrees with the AI still sends the full grade, and it is still saved as a new revision, so agreement is recorded too.

5) Mark the task's request 'completed' and link it to the new revision. The request moves to the teacher who saved the review,
and so does the other task if it is still pending, so the exam's remaining work stays with one teacher.

The caller (the API route handler) commits the transaction, or rolls it back.
"""

import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session, joinedload

from app.models.tables import (
    ResultsAnnotations,
    ResultsDetail,
    ResultsOverall,
    ReviewRequests,
    SubmissionResponses,
    Submissions,
    Tasks,
    TaskTypes,
    Users
)
from app.schemas.grading import CRITERIA_IDS
from app.schemas.me import UserRoleEnum
from app.schemas.review_requests import ReviewRequestStatus
from app.schemas.submission import ExamType, SubmissionStatusEnum
from app.schemas.teacher import TeacherReviewSubmitRequest
from app.services.grading import calculate_overall_band, locate_quotes
from app.services.review_requests import ReviewRequestNotFoundError, ReviewRequestUnavailableError
from app.services.submissions import TASK_TYPE_IDS_BY_EXAM_TYPE

logger = logging.getLogger("uvicorn.error")

PENDING = ReviewRequestStatus.pending.value
COMPLETED = ReviewRequestStatus.completed.value
CANCELLED = ReviewRequestStatus.cancelled.value

# EXCEPTION TYPES

class TeacherReviewSubmissionNotFoundError(Exception):
    pass

class TeacherReviewAlreadyCompletedError(Exception):
    pass

class ReviewRequestAlreadyCompletedError(Exception):
    pass

class ReviewRequestInvalidTeacherError(Exception):
    pass

class TeacherReviewQuotesNotFoundError(Exception):
    def __init__(self, quotes: list[str]):
        super().__init__("Some quotes could not be found in the Student's writing")
        self.quotes = quotes

class TeacherReviewLowersGradeError(Exception):
    def __init__(self, lowered: list["LoweredCriterion"]):
        super().__init__("A review cannot lower a criterion's band")
        self.lowered = lowered

# INTERNAL DATA CLASSES

@dataclass(frozen=True)
class LoweredCriterion:
    criterion: str
    current_band: float
    submitted_band: float

@dataclass(frozen=True)
class TeacherSummary:
    user_id: int
    first_name: str
    last_name: str
    email: str
    pending_review_requests: int

@dataclass(frozen=True)
class UserSummary:
    user_id: int
    first_name: str
    last_name: str
    email: str

@dataclass(frozen=True)
class TeacherReviewRequestTask:
    request_id: int
    response_id: int
    task_number: int
    task_type_name: str
    status: ReviewRequestStatus
    student_comment: str | None
    assigned_to: UserSummary
    closed_at: datetime | None
    result_id: int | None

@dataclass(frozen=True)
class TeacherReviewRequestSummary:
    submission_id: int
    student: UserSummary
    exam_type: ExamType | None
    submitted_at: datetime
    requested_at: datetime
    status: ReviewRequestStatus
    assigned_to: UserSummary | None
    task_1: TeacherReviewRequestTask
    task_2: TeacherReviewRequestTask

@dataclass(frozen=True)
class SavedTeacherReview:
    submission_id: int
    task_number: int
    response_id: int
    result_id: int
    revision: int
    overall_band: float
    review_request: TeacherReviewRequestSummary

# LIST AND VIEW PROCEDURES

def list_review_requests_for_teacher(
        db: Session,
        *,
        status: ReviewRequestStatus | None = ReviewRequestStatus.pending,
        assigned_to: int | None = None,
        limit: int = 50,
        offset: int = 0
) -> list[TeacherReviewRequestSummary]:
    submission_ids = _matching_submission_ids(db, status=status, assigned_to=assigned_to, limit=limit, offset=offset)
    rows_by_submission = _load_request_rows(db, submission_ids)

    summaries: list[TeacherReviewRequestSummary] = []
    for submission_id in submission_ids:
        summary = _to_summary(submission_id, rows_by_submission.get(submission_id, []))
        if summary is not None:
            summaries.append(summary)
    return summaries

def list_teachers(db: Session) -> list[TeacherSummary]:
    # Exams with at least one task still pending in each teacher's queue
    pending = (
        select(
            ReviewRequests.assigned_to.label("teacher_id"),
            func.count(SubmissionResponses.submission_id.distinct()).label("pending_count")
        )
        .join(SubmissionResponses, ReviewRequests.response_id == SubmissionResponses.id)
        .where(ReviewRequests.status == PENDING)
        .group_by(ReviewRequests.assigned_to)
        .subquery()
    )

    rows = db.execute(
        select(Users, func.coalesce(pending.c.pending_count, 0))
        .outerjoin(pending, pending.c.teacher_id == Users.id)
        .where(
            Users.role_id == UserRoleEnum.TEACHER.database_id,
            Users.is_active.is_(True)
        )
        .order_by(Users.first_name, Users.last_name, Users.id)
    ).all()

    return [
        TeacherSummary(
            user_id=user.id,
            first_name=user.first_name,
            last_name=user.last_name,
            email=user.email,
            pending_review_requests=pending_count
        )
        for user, pending_count in rows
    ]

def get_review_request_for_teacher(db: Session, *, submission_id: int) -> TeacherReviewRequestSummary | None:
    rows = _load_request_rows(db, [submission_id]).get(submission_id, [])
    if not rows:
        return None
    return _to_summary(submission_id, rows)

def get_review_request_statuses(db: Session, submission_ids: list[int]) -> dict[int, ReviewRequestStatus]:
    if not submission_ids:
        return {}

    rows = db.execute(
        select(SubmissionResponses.submission_id, func.count().filter(ReviewRequests.status == PENDING))
        .join(ReviewRequests, ReviewRequests.response_id == SubmissionResponses.id)
        .where(
            SubmissionResponses.submission_id.in_(submission_ids),
            ReviewRequests.status != CANCELLED
        )
        .group_by(SubmissionResponses.submission_id)
    ).all()

    return {
        submission_id: ReviewRequestStatus.pending if pending_count > 0 else ReviewRequestStatus.completed
        for submission_id, pending_count in rows
    }

# REASSIGN PROCEDURE

def reassign_review_request(db: Session, *, submission_id: int, teacher_id: int) -> TeacherReviewRequestSummary:
    _lock_submitted_submission(db, submission_id)
    requests = _lock_active_requests(db, submission_id)

    if not requests:
        raise ReviewRequestNotFoundError()

    pending = [request for request, _ in requests.values() if request.status == PENDING]
    if not pending:
        raise ReviewRequestAlreadyCompletedError()

    teacher_exists = db.scalar(
        select(Users.id)
        .where(
            Users.id == teacher_id,
            Users.role_id == UserRoleEnum.TEACHER.database_id,
            Users.is_active.is_(True)
        )
    )
    if teacher_exists is None:
        raise ReviewRequestInvalidTeacherError()

    for request in pending:
        request.assigned_to = teacher_id
    db.flush()

    return get_review_request_for_teacher(db, submission_id=submission_id)

# SAVE A REVIEW PROCEDURE

def submit_teacher_review(
        db: Session,
        *,
        teacher_id: int,
        submission_id: int,
        task_number: int,
        review: TeacherReviewSubmitRequest,
        now: datetime | None = None
) -> SavedTeacherReview:
    _lock_submitted_submission(db, submission_id)
    requests = _lock_active_requests(db, submission_id)

    if not requests:
        raise ReviewRequestNotFoundError()

    request, response = requests[task_number]
    if request.status != PENDING:
        raise TeacherReviewAlreadyCompletedError()

    criteria = {field: getattr(review.criteria, field) for field in CRITERIA_IDS}
    spans_by_field = _locate_annotations(response.response_text, criteria)

    reviewed_at = now or datetime.now(timezone.utc)

    latest_revision = db.scalar(
        select(func.max(ResultsOverall.revision))
        .where(ResultsOverall.response_id == response.id)
    )

    if latest_revision is not None:
        _reject_lowered_bands(db, response_id=response.id, revision=latest_revision, criteria=criteria)

    revision = (latest_revision or 0) + 1
    overall_band = calculate_overall_band([criterion.band for criterion in criteria.values()])

    overall = ResultsOverall(
        response_id=response.id,
        revision=revision,
        grader_type="human",
        graded_by=teacher_id,
        overall_band=overall_band,
        feedback_summary=review.feedback_summary,
        graded_at=reviewed_at
    )
    db.add(overall)
    db.flush()

    for field, criteria_id in CRITERIA_IDS.items():
        detail = ResultsDetail(
            overall_id=overall.id,
            criteria_id=criteria_id,
            band=Decimal(criteria[field].band).quantize(Decimal("0.1")),
            comment=criteria[field].comment
        )
        db.add(detail)
        db.flush()

        for annotation, (start_offset, end_offset) in zip(criteria[field].annotations, spans_by_field[field]):
            db.add(
                ResultsAnnotations(
                    detail_id=detail.id,
                    start_offset=start_offset,
                    end_offset=end_offset,
                    quoted_text=annotation.quote,
                    feedback=annotation.feedback
                )
            )

    request.status = COMPLETED
    request.closed_at = reviewed_at
    request.result_id = overall.id
    request.assigned_to = teacher_id

    # The rest of the exam's review moves with it, so one teacher finishes what they started
    other_request, _ = requests[3 - task_number]
    if other_request.status == PENDING:
        other_request.assigned_to = teacher_id

    db.flush()

    return SavedTeacherReview(
        submission_id=submission_id,
        task_number=task_number,
        response_id=response.id,
        result_id=overall.id,
        revision=revision,
        overall_band=float(overall_band),
        review_request=get_review_request_for_teacher(db, submission_id=submission_id)
    )

def _reject_lowered_bands(db: Session, *, response_id: int, revision: int, criteria: dict) -> None:
    current_details = db.scalars(
        select(ResultsDetail)
        .join(ResultsOverall, ResultsDetail.overall_id == ResultsOverall.id)
        .where(
            ResultsOverall.response_id == response_id,
            ResultsOverall.revision == revision
        )
    ).all()

    fields_by_id = {criteria_id: field for field, criteria_id in CRITERIA_IDS.items()}
    lowered = [
        LoweredCriterion(
            criterion=fields_by_id[detail.criteria_id],
            current_band=float(detail.band),
            submitted_band=float(criteria[fields_by_id[detail.criteria_id]].band)
        )
        for detail in sorted(current_details, key=lambda d: d.criteria_id)
        if criteria[fields_by_id[detail.criteria_id]].band < detail.band
    ]

    if lowered:
        raise TeacherReviewLowersGradeError(lowered)

def _locate_annotations(response_text: str, criteria: dict) -> dict[str, list[tuple[int, int]]]:
    spans_by_field: dict[str, list[tuple[int, int]]] = {}
    missing: list[str] = []

    for field, criterion in criteria.items():
        spans = locate_quotes(response_text, [annotation.quote for annotation in criterion.annotations])
        for annotation, span in zip(criterion.annotations, spans):
            if span is None:
                missing.append(annotation.quote)
        spans_by_field[field] = spans

    if missing:
        raise TeacherReviewQuotesNotFoundError(missing)

    return spans_by_field

# LOADING AND LOCKING HELPERS

def _matching_submission_ids(
        db: Session,
        *,
        status: ReviewRequestStatus | None,
        assigned_to: int | None,
        limit: int,
        offset: int
) -> list[int]:
    is_pending = ReviewRequests.status == PENDING
    pending_count = func.count().filter(is_pending)

    query = (
        select(SubmissionResponses.submission_id)
        .join(ReviewRequests, ReviewRequests.response_id == SubmissionResponses.id)
        .where(ReviewRequests.status != CANCELLED)
        .group_by(SubmissionResponses.submission_id)
    )

    if status == ReviewRequestStatus.pending:
        query = query.having(pending_count > 0)
    elif status == ReviewRequestStatus.completed:
        query = query.having(pending_count == 0)

    if assigned_to is not None:
        # A pending request belongs to whoever has its pending task(s). Otherwise, to anyone who has part of it.
        is_assigned = ReviewRequests.assigned_to == assigned_to
        if status == ReviewRequestStatus.pending:
            is_assigned = and_(is_pending, is_assigned)
        query = query.having(func.count().filter(is_assigned) > 0)

    requested_at = func.min(ReviewRequests.requested_at)
    if status == ReviewRequestStatus.pending:
        query = query.order_by(requested_at.asc(), SubmissionResponses.submission_id.asc())
    else:
        query = query.order_by(requested_at.desc(), SubmissionResponses.submission_id.desc())

    return list(db.scalars(query.limit(limit).offset(offset)).all())

def _load_request_rows(db: Session, submission_ids: list[int]) -> dict[int, list[ReviewRequests]]:
    if not submission_ids:
        return {}

    rows = db.scalars(
        select(ReviewRequests)
        .join(SubmissionResponses, ReviewRequests.response_id == SubmissionResponses.id)
        .options(
            joinedload(ReviewRequests.users),
            joinedload(ReviewRequests.response).joinedload(SubmissionResponses.task).joinedload(Tasks.task_type),
            joinedload(ReviewRequests.response).joinedload(SubmissionResponses.submission).joinedload(Submissions.user)
        )
        .where(
            SubmissionResponses.submission_id.in_(submission_ids),
            ReviewRequests.status != CANCELLED
        )
        # Rows changed earlier in this transaction (e.g. reassigned) must be reloaded, not served stale from the session
        .execution_options(populate_existing=True)
    ).unique().all()

    by_submission: dict[int, list[ReviewRequests]] = defaultdict(list)
    for row in rows:
        by_submission[row.response.submission_id].append(row)
    return by_submission

def _lock_submitted_submission(db: Session, submission_id: int) -> Submissions:
    submission = db.scalar(
        select(Submissions)
        .where(
            Submissions.id == submission_id,
            Submissions.status == SubmissionStatusEnum.SUBMITTED
        )
        .with_for_update()
    )

    if submission is None:
        raise TeacherReviewSubmissionNotFoundError()

    return submission

def _lock_active_requests(db: Session, submission_id: int) -> dict[int, tuple[ReviewRequests, SubmissionResponses]]:
    # Returns {task_number: (request, response)}, or {} when the exam has no active request
    rows = db.execute(
        select(ReviewRequests, SubmissionResponses, TaskTypes.task_number)
        .join(SubmissionResponses, ReviewRequests.response_id == SubmissionResponses.id)
        .join(Tasks, SubmissionResponses.task_id == Tasks.id)
        .join(TaskTypes, Tasks.task_type_id == TaskTypes.id)
        .where(
            SubmissionResponses.submission_id == submission_id,
            ReviewRequests.status != CANCELLED
        )
        .with_for_update(of=ReviewRequests)
    ).all()

    by_task_number = {task_number: (request, response) for request, response, task_number in rows}

    if rows and (len(rows) != 2 or set(by_task_number) != {1, 2}):
        # Internal Detail: Review request does not have exactly one row for each Task. This should never happen as requests are created in pairs.
        raise ReviewRequestUnavailableError("Unable to process this review request. Please try again. (af6594)")

    return by_task_number

# CONVERSION HELPERS

def to_user_summary(user: Users) -> UserSummary:
    return UserSummary(user_id=user.id, first_name=user.first_name, last_name=user.last_name, email=user.email)

def _to_summary(submission_id: int, rows: list[ReviewRequests]) -> TeacherReviewRequestSummary | None:
    by_task_number = {row.response.task.task_type.task_number: row for row in rows}

    if len(rows) != 2 or set(by_task_number) != {1, 2}:
        logger.warning("Submission %s does not have exactly one active review request row per task", submission_id)
        return None

    request_1, request_2 = by_task_number[1], by_task_number[2]
    pending = [request for request in (request_1, request_2) if request.status == PENDING]
    submission = request_1.response.submission

    return TeacherReviewRequestSummary(
        submission_id=submission_id,
        student=to_user_summary(submission.user),
        exam_type=_infer_exam_type(request_1.response.task.task_type_id, request_2.response.task.task_type_id),
        submitted_at=submission.submitted_at,
        requested_at=request_1.requested_at,
        status=ReviewRequestStatus.pending if pending else ReviewRequestStatus.completed,
        assigned_to=to_user_summary(pending[0].users) if pending else None,
        task_1=_to_task(request_1, 1),
        task_2=_to_task(request_2, 2)
    )

def _to_task(request: ReviewRequests, task_number: int) -> TeacherReviewRequestTask:
    return TeacherReviewRequestTask(
        request_id=request.id,
        response_id=request.response_id,
        task_number=task_number,
        task_type_name=request.response.task.task_type.name,
        status=ReviewRequestStatus(request.status),
        student_comment=request.student_comment,
        assigned_to=to_user_summary(request.users),
        closed_at=request.closed_at,
        result_id=request.result_id
    )

def _infer_exam_type(task_type_1_id: int, task_type_2_id: int) -> ExamType | None:
    for exam_type, ids in TASK_TYPE_IDS_BY_EXAM_TYPE.items():
        if {task_type_1_id, task_type_2_id} == set(ids):
            return exam_type
    return None