"""
The purpose of this file is to provide the services that load a Student's finished exams and their feedback, for the
frontend's exam history and feedback screens.

list_submission_summaries_for_student() returns every finished exam (status is SUBMITTED) for one Student, newest first.
Each exam has its two tasks, and for each task the latest grade: the task's overall band and its four criteria bands.

Both take the Student's plan rules (see services/subscription_usage.py). Exams outside the plan's history limits are left out
of the list, and opening one raises SubmissionHistoryLimitedError. Without detailed feedback, the per-criterion breakdown (bands,
comments and annotations) is left out, so the Student sees each task's overall band and feedback summary.

get_submission_detail_for_student() returns one finished exam with everything needed to show its feedback: the task
questions, the Student's writing, and for each task the latest grade's feedback summary, criteria comments and annotations.
An exam that does not exist, belongs to another Student, or has not been submitted yet raises SubmissionResultsNotFoundError,
so the route can answer 404 without revealing whether the exam exists. The detail also includes the exam's active teacher 
review request, if there is one (see services/review_requests.py).

list_submission_summaries_for_teacher() and get_submission_detail_for_teacher() are the Teacher's versions of the same two
screens. They work on every Student's exams, and each exam also carries who the Student is. The list can be narrowed to one
Student and is paged (limit/offset), and each row carries the exam's review request status. The detail carries the Teacher's
version of the review request, which also says which teacher has each task (see services/teacher_reviews.py).

The procedure for both is the same:

1) Load the submitted exams (the Student's own, or for a Teacher, everyone's).
2) Load their responses, together with each response's task, task type and grading job.
3) Load every result revision for those responses, and keep only the latest revision for each response. Grades are never
overwritten: a teacher's review is saved as a new revision, so the latest revision is always the one to show.
4) Work out each task's grading_state and the exam's grading_state (see _task_grading_state and _submission_grading_state).
5) Work out the exam's overall band once both tasks have a grade. In IELTS Writing, Task 2 counts twice as much as Task 1.

Each exam must have exactly two responses (one per task). An exam that does not is left out of the history list and logged,
so one bad exam cannot break a Student's whole dashboard. For the detail view, it raises SubmissionResultsUnavailableError.
"""

import logging
from collections import defaultdict
from dataclasses import dataclass, fields, replace
from datetime import datetime
from decimal import Decimal

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.tables import ResultsDetail, ResultsOverall, SubmissionResponses, Submissions, Tasks
from app.schemas.grading import CRITERIA_IDS
from app.schemas.review_requests import ReviewRequestStatus
from app.schemas.submission import ExamType, SubmissionStatusEnum
from app.schemas.submission_results import SubmissionGradingState, TaskGradingState
from app.services.grading import round_to_half_band
from app.services.submissions import TASK_TYPE_IDS_BY_EXAM_TYPE
from app.services.review_requests import ReviewRequestSummary, get_active_review_request
from app.services.subscription_usage import HistoryRules, history_cutoff
from app.services.teacher_reviews import (
    TeacherReviewRequestSummary,
    UserSummary,
    get_review_request_for_teacher,
    get_review_request_statuses,
    to_user_summary
)


logger = logging.getLogger("uvicorn.error")

# results_criteria.id -> the criterion's field name, e.g. 1 -> "task_response"
CRITERIA_FIELDS = {criteria_id: field for field, criteria_id in CRITERIA_IDS.items()}

# The first criterion is called Task Achievement in Task 1 and Task Response in Task 2. Both are stored as criteria_id 1.
TASK_1_FIRST_CRITERION_NAME = "Task Achievement"

FAILED_JOB_STATUSES = {"failed", "dead"}

# EXCEPTION TYPES

class SubmissionResultsNotFoundError(Exception):
    pass

class SubmissionHistoryLimitedError(Exception):
    pass

class SubmissionResultsUnavailableError(Exception):
    pass

# INTERNAL DATA CLASSES

@dataclass(frozen=True)
class CriteriaBands:
    task_response: float
    coherence_cohesion: float
    lexical_resource: float
    grammatical_range_accuracy: float

@dataclass(frozen=True)
class TaskSummary:
    response_id: int
    task_id: int
    task_type_id: int
    task_type_name: str
    task_number: int
    word_count: int
    grading_state: TaskGradingState
    overall_band: float | None
    criteria: CriteriaBands | None

@dataclass(frozen=True)
class SubmissionSummary:
    submission_id: int
    exam_type: ExamType | None
    started_at: datetime
    submitted_at: datetime
    grading_state: SubmissionGradingState
    overall_band: float | None
    task_1: TaskSummary
    task_2: TaskSummary

@dataclass(frozen=True)
class AnnotationResult:
    start_offset: int
    end_offset: int
    quoted_text: str
    feedback: str

@dataclass(frozen=True)
class CriterionResult:
    criterion: str
    name: str
    band: float
    comment: str | None
    annotations: tuple[AnnotationResult, ...]

@dataclass(frozen=True)
class Reviewer:
    user_id: int
    first_name: str
    last_name: str

@dataclass(frozen=True)
class TaskResult:
    revision: int
    grader_type: str
    reviewed_by: Reviewer | None
    graded_at: datetime
    overall_band: float
    feedback_summary: str | None
    criteria: tuple[CriterionResult, ...]

@dataclass(frozen=True)
class TaskDetail(TaskSummary):
    instruction: str
    image_url: str | None
    min_words: int
    response_text: str
    result: TaskResult | None

@dataclass(frozen=True)
class SubmissionDetail:
    submission_id: int
    exam_type: ExamType | None
    started_at: datetime
    submitted_at: datetime
    grading_state: SubmissionGradingState
    overall_band: float | None
    task_1: TaskDetail
    task_2: TaskDetail
    review_request: ReviewRequestSummary | None = None

@dataclass(frozen=True)
class TeacherSubmissionSummary(SubmissionSummary):
    student: UserSummary
    review_request_status: ReviewRequestStatus | None

@dataclass(frozen=True)
class TeacherSubmissionDetail(SubmissionDetail):
    # Replaces the Student's version of the review request, adding which teacher has each task
    review_request: TeacherReviewRequestSummary | None = None
    student: UserSummary | None = None

# EXAM HISTORY PROCEDURE

def list_submission_summaries_for_student(
        db: Session,
        *,
        student_id: int,
        rules: HistoryRules | None = None
) -> list[SubmissionSummary]:
    query = (
        select(Submissions)
        .where(
            Submissions.user_id == student_id,
            Submissions.status == SubmissionStatusEnum.SUBMITTED
        )
        .order_by(Submissions.submitted_at.desc(), Submissions.id.desc())
    )

    if rules is not None:
        cutoff = history_cutoff(rules)
        if cutoff is not None:
            query = query.where(Submissions.submitted_at >= cutoff)
        if rules.limit is not None:
            query = query.limit(rules.limit)

    summaries = _build_summaries(db, db.scalars(query).all())

    if rules is not None and not rules.detailed_feedback:
        summaries = [
            replace(summary, task_1=replace(summary.task_1, criteria=None), task_2=replace(summary.task_2, criteria=None))
            for summary in summaries
        ]

    return summaries

def list_submission_summaries_for_teacher(
        db: Session,
        *,
        student_id: int | None = None,
        limit: int = 50,
        offset: int = 0
) -> list[TeacherSubmissionSummary]:
    query = (
        select(Submissions)
        .options(joinedload(Submissions.user))
        .where(Submissions.status == SubmissionStatusEnum.SUBMITTED)
    )
    if student_id is not None:
        query = query.where(Submissions.user_id == student_id)

    submissions = db.scalars(
        query
        .order_by(Submissions.submitted_at.desc(), Submissions.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    summaries = _build_summaries(db, submissions)
    students = {submission.id: to_user_summary(submission.user) for submission in submissions}
    review_statuses = get_review_request_statuses(db, [summary.submission_id for summary in summaries])

    return [
        TeacherSubmissionSummary(
            **_field_values(summary),
            student=students[summary.submission_id],
            review_request_status=review_statuses.get(summary.submission_id)
        )
        for summary in summaries
    ]

def _build_summaries(db: Session, submissions: list[Submissions]) -> list[SubmissionSummary]:
    if not submissions:
        return []

    responses_by_submission = _load_responses(db, [submission.id for submission in submissions])
    all_responses = [response for responses in responses_by_submission.values() for response in responses]
    latest_results = _load_latest_results(db, [response.id for response in all_responses], with_feedback=False)

    summaries: list[SubmissionSummary] = []
    for submission in submissions:
        try:
            response_1, response_2 = _split_by_task_number(responses_by_submission.get(submission.id, []))
        except SubmissionResultsUnavailableError:
            logger.warning("Submission %s does not have exactly one response per task, leaving it out of the history", submission.id)
            continue

        task_1 = _to_task_summary(response_1, latest_results.get(response_1.id))
        task_2 = _to_task_summary(response_2, latest_results.get(response_2.id))

        summaries.append(
            SubmissionSummary(
                submission_id=submission.id,
                exam_type=_infer_exam_type(response_1, response_2),
                started_at=submission.started_at,
                submitted_at=submission.submitted_at,
                grading_state=_submission_grading_state(task_1.grading_state, task_2.grading_state),
                overall_band=_exam_overall_band(task_1.overall_band, task_2.overall_band),
                task_1=task_1,
                task_2=task_2
            )
        )

    return summaries

# EXAM FEEDBACK PROCEDURE

def get_submission_detail_for_student(
        db: Session,
        *,
        student_id: int,
        submission_id: int,
        rules: HistoryRules | None = None
) -> SubmissionDetail:
    submission = db.scalar(
        select(Submissions)
        .where(
            Submissions.id == submission_id,
            Submissions.user_id == student_id,
            Submissions.status == SubmissionStatusEnum.SUBMITTED
        )
    )

    if submission is None:
        raise SubmissionResultsNotFoundError()

    if rules is not None and not _visible_in_history(db, submission, rules):
        raise SubmissionHistoryLimitedError()

    detail = _build_detail(db, submission)
    review_request = get_active_review_request(
        db,
        submission_id=submission.id,
        response_1_id=detail.task_1.response_id,
        response_2_id=detail.task_2.response_id
    )

    detail = replace(detail, review_request=review_request)

    if rules is not None and not rules.detailed_feedback:
        detail = replace(detail, task_1=_without_criteria(detail.task_1), task_2=_without_criteria(detail.task_2))

    return detail

def _visible_in_history(db: Session, submission: Submissions, rules: HistoryRules) -> bool:
    # The same rules as the history list: submitted since the cutoff, and among the Student's most recent N exams
    cutoff = history_cutoff(rules)
    if cutoff is not None and submission.submitted_at < cutoff:
        return False

    if rules.limit is None:
        return True

    newer = db.scalar(
        select(func.count(Submissions.id))
        .where(
            Submissions.user_id == submission.user_id,
            Submissions.status == SubmissionStatusEnum.SUBMITTED,
            or_(
                Submissions.submitted_at > submission.submitted_at,
                and_(Submissions.submitted_at == submission.submitted_at, Submissions.id > submission.id)
            )
        )
    )
    return newer < rules.limit

def _without_criteria(task: TaskDetail) -> TaskDetail:
    result = replace(task.result, criteria=()) if task.result is not None else None
    return replace(task, criteria=None, result=result)

def get_submission_detail_for_teacher(db: Session, *, submission_id: int) -> TeacherSubmissionDetail:
    submission = db.scalar(
        select(Submissions)
        .options(joinedload(Submissions.user))
        .where(
            Submissions.id == submission_id,
            Submissions.status == SubmissionStatusEnum.SUBMITTED
        )
    )

    if submission is None:
        raise SubmissionResultsNotFoundError()

    detail = _build_detail(db, submission)

    return TeacherSubmissionDetail(
        **_field_values(detail, exclude={"review_request"}),
        review_request=get_review_request_for_teacher(db, submission_id=submission.id),
        student=to_user_summary(submission.user)
    )

def _build_detail(db: Session, submission: Submissions) -> SubmissionDetail:
    # Everything on the feedback screen except the review request, which differs between the Student's and Teacher's views
    responses = _load_responses(db, [submission.id]).get(submission.id, [])
    response_1, response_2 = _split_by_task_number(responses)
    latest_results = _load_latest_results(db, [response_1.id, response_2.id], with_feedback=True)

    task_1 = _to_task_detail(response_1, latest_results.get(response_1.id))
    task_2 = _to_task_detail(response_2, latest_results.get(response_2.id))

    return SubmissionDetail(
        submission_id=submission.id,
        exam_type=_infer_exam_type(response_1, response_2),
        started_at=submission.started_at,
        submitted_at=submission.submitted_at,
        grading_state=_submission_grading_state(task_1.grading_state, task_2.grading_state),
        overall_band=_exam_overall_band(task_1.overall_band, task_2.overall_band),
        task_1=task_1,
        task_2=task_2,
        review_request=None
    )

# LOADING HELPERS

def _load_responses(db: Session, submission_ids: list[int]) -> dict[int, list[SubmissionResponses]]:
    responses = db.scalars(
        select(SubmissionResponses)
        .options(
            joinedload(SubmissionResponses.task).joinedload(Tasks.task_type),
            joinedload(SubmissionResponses.grading_jobs)
        )
        .where(SubmissionResponses.submission_id.in_(submission_ids))
    ).unique().all()

    by_submission: dict[int, list[SubmissionResponses]] = defaultdict(list)
    for response in responses:
        by_submission[response.submission_id].append(response)
    return by_submission

def _load_latest_results(db: Session, response_ids: list[int], *, with_feedback: bool) -> dict[int, ResultsOverall]:
    if not response_ids:
        return {}

    details_option = selectinload(ResultsOverall.results_detail)
    if with_feedback:
        details_option = details_option.options(
            joinedload(ResultsDetail.criteria),
            selectinload(ResultsDetail.results_annotations)
        )

    query = (
        select(ResultsOverall)
        .options(details_option)
        .where(ResultsOverall.response_id.in_(response_ids))
    )
    if with_feedback:
        query = query.options(joinedload(ResultsOverall.users))

    latest: dict[int, ResultsOverall] = {}
    for result in db.scalars(query).unique().all():
        current = latest.get(result.response_id)
        if current is None or result.revision > current.revision:
            latest[result.response_id] = result
    return latest

def _split_by_task_number(responses: list[SubmissionResponses]) -> tuple[SubmissionResponses, SubmissionResponses]:
    by_task_number = {response.task.task_type.task_number: response for response in responses}

    if len(responses) != 2 or set(by_task_number) != {1, 2}:
        # Internal Detail: Submission does not have exactly one response for each Task.
        raise SubmissionResultsUnavailableError("Unable to load this submission. Please try again later, or contact an administrator. (6ea242)")

    return by_task_number[1], by_task_number[2]

# CONVERSION HELPERS

def _field_values(obj, *, exclude: set[str] = frozenset()) -> dict:
    # A dataclass's fields as a dict, without converting nested dataclasses (unlike dataclasses.asdict)
    return {field.name: getattr(obj, field.name) for field in fields(obj) if field.name not in exclude}

def _to_task_summary(response: SubmissionResponses, result: ResultsOverall | None) -> TaskSummary:
    return TaskSummary(**_task_summary_fields(response, result))

def _to_task_detail(response: SubmissionResponses, result: ResultsOverall | None) -> TaskDetail:
    task = response.task
    return TaskDetail(
        **_task_summary_fields(response, result),
        instruction=task.instruction,
        image_url=task.image_url,
        min_words=task.task_type.min_words,
        response_text=response.response_text,
        result=_to_task_result(result, task.task_type.task_number) if result else None
    )

def _task_summary_fields(response: SubmissionResponses, result: ResultsOverall | None) -> dict:
    task = response.task
    job = response.grading_jobs

    return {
        "response_id": response.id,
        "task_id": task.id,
        "task_type_id": task.task_type_id,
        "task_type_name": task.task_type.name,
        "task_number": task.task_type.task_number,
        "word_count": response.word_count,
        "grading_state": _task_grading_state(job.status if job else None, result),
        "overall_band": float(result.overall_band) if result else None,
        "criteria": _to_criteria_bands(result) if result else None
    }

def _to_criteria_bands(result: ResultsOverall) -> CriteriaBands | None:
    bands = {CRITERIA_FIELDS[detail.criteria_id]: float(detail.band) for detail in result.results_detail}
    if set(bands) != set(CRITERIA_IDS):
        return None
    return CriteriaBands(**bands)

def _to_task_result(result: ResultsOverall, task_number: int) -> TaskResult:
    reviewer = None
    if result.grader_type == "human" and result.users is not None:
        reviewer = Reviewer(user_id=result.users.id, first_name=result.users.first_name, last_name=result.users.last_name)

    criteria = tuple(
        CriterionResult(
            criterion=CRITERIA_FIELDS[detail.criteria_id],
            name=_criterion_name(detail, task_number),
            band=float(detail.band),
            comment=detail.comment,
            annotations=tuple(
                AnnotationResult(
                    start_offset=annotation.start_offset,
                    end_offset=annotation.end_offset,
                    quoted_text=annotation.quoted_text,
                    feedback=annotation.feedback
                )
                for annotation in sorted(detail.results_annotations, key=lambda a: (a.start_offset, a.end_offset))
            )
        )
        for detail in sorted(result.results_detail, key=lambda d: d.criteria.sort_order)
    )

    return TaskResult(
        revision=result.revision,
        grader_type=result.grader_type,
        reviewed_by=reviewer,
        graded_at=result.graded_at,
        overall_band=float(result.overall_band),
        feedback_summary=result.feedback_summary,
        criteria=criteria
    )

def _criterion_name(detail: ResultsDetail, task_number: int) -> str:
    if task_number == 1 and CRITERIA_FIELDS[detail.criteria_id] == "task_response":
        return TASK_1_FIRST_CRITERION_NAME
    return detail.criteria.name

# STATE AND BAND HELPERS

def _task_grading_state(job_status: str | None, result: ResultsOverall | None) -> TaskGradingState:
    # A saved grade always wins, e.g. a teacher may grade a task that the AI failed on
    if result is not None:
        return TaskGradingState.human_reviewed if result.grader_type == "human" else TaskGradingState.ai_graded
    if job_status in FAILED_JOB_STATUSES:
        return TaskGradingState.failed
    return TaskGradingState.pending

def _submission_grading_state(state_1: TaskGradingState, state_2: TaskGradingState) -> SubmissionGradingState:
    states = {state_1, state_2}

    if TaskGradingState.failed in states:
        return SubmissionGradingState.failed
    if TaskGradingState.pending in states:
        return SubmissionGradingState.pending
    if states == {TaskGradingState.human_reviewed}:
        return SubmissionGradingState.human_reviewed
    if TaskGradingState.human_reviewed in states:
        return SubmissionGradingState.partially_reviewed
    return SubmissionGradingState.ai_graded

def _exam_overall_band(task_1_band: float | None, task_2_band: float | None) -> float | None:
    # IELTS Writing: Task 2 counts twice as much as Task 1
    if task_1_band is None or task_2_band is None:
        return None
    weighted = (Decimal(str(task_1_band)) + 2 * Decimal(str(task_2_band))) / 3
    return float(round_to_half_band(weighted))

def _infer_exam_type(response_1: SubmissionResponses, response_2: SubmissionResponses) -> ExamType | None:
    task_type_ids = {response_1.task.task_type_id, response_2.task.task_type_id}
    for exam_type, ids in TASK_TYPE_IDS_BY_EXAM_TYPE.items():
        if task_type_ids == set(ids):
            return exam_type
    return None