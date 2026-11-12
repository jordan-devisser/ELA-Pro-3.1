"""
The purpose of this file is to provide a service that creates a new exam for a student, including loading the appropriate Tasks and beginning the timer.

This class defines two classes: PreparedSubmissionTask and PreparedSubmission. Currently, these exactly mirror the output shape of the response objects
of SubmissionTaskResponse and SubmissionBeginResponse. Rather than reusing that schema, I have defined an internal schema here in case there is ever a need
to store data in these classes (or similar internal classes) that should not be sent to the client.

begin_submission_for_student() is the function that attempts to initialise a new exam. The procedure is as follows:

1) Create an advisory lock on this transaction using the student's ID. This prevents a near-simultaneous transaction from creating a new exam for the same student
while the first one is being created. This lock is removed automatically when the transaction is over.

2) Look for any existing submissions with status 'open' for this student. If any such open submissions are found, we reject the attempt with a 
SubmissionAlreadyInProgressError. Then check the student's plan still has exams left this month (QuotaExceededError if not, see services/subscription_usage.py).

3) Get the correct task_id for Tasks 1 and 2 according to the exam type. Currently, Academic Tasks 1 and 2 are '1' and '2' respectively in our tables, and General
Tasks 1 and 2 are '3' and '4'. Use these IDs to fetch two random Tasks within our specifications. If a suitable Task can't be found, we raise a 
SubmissionPreparationUnavailableError.

4) Record the started_at time for the exam, in UTC. Add the time_limit_mins for both Task types together and convert into seconds to get a total duration_seconds,
since Students should be free to spend the combined time across Tasks however they like. In other words, the time_limit_mins per Task are recommendations. Finally,
record an ends_at time in UTC in case the client application wants to use it.

5) Create a row in the submission table with status 'open' and an empty submitted_at time, and add+flush this row so that we can get the generated ID for this row.

6) Use the ID from the submission table row in order to create a submission_drafts row for EACH task.

7) Return a PreparedSubmission object containing 2x PreparedSubmissionTasks. This gets returned to the caller, and it is the caller (the API route handler) who will
finally commit this whole transaction, or roll it back if there are any errors in the process. The caller will then convert the PreparedSubmission object into a
SubmissionBeginResponse object and pass it back to the requester.

---

TODO: EXPAND DOCS

"""

import re

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, joinedload

from app.models.tables import GradingJobs, SubmissionDrafts, SubmissionResponses, Submissions, Tasks
from app.schemas.submission import ExamType, SubmissionFinalizationReason, SubmissionStatusEnum
from app.services.subscription_usage import check_exam_allowance

TASK_TYPE_IDS_BY_EXAM_TYPE = {
    ExamType.academic: (1, 2),
    ExamType.general: (3, 4)
}

WORD_COUNT_REGEX = re.compile(r"\b[\w'-]+\b")

# EXCEPTION TYPES

class SubmissionAlreadyInProgressError(Exception):
    pass

class SubmissionPreparationUnavailableError(Exception):
    pass

class SubmissionDraftNotFoundError(Exception):
    pass

class SubmissionAbandonmentNotFoundError(Exception):
    pass

class SubmissionDraftConflictError(Exception):
    def __init__(self, current_server_saved_at: datetime, current_word_count: int):
        self.current_server_saved_at = current_server_saved_at
        self.current_word_count = current_word_count
        super().__init__("Rejected stale autosave")

class OpenSubmissionNotFoundError(Exception):
    pass

class SubmissionFinalizationNotFoundError(Exception):
    pass

class SubmissionAlreadyFinalizedError(Exception):
    def __init__(self, submitted_at: datetime):
        self.submitted_at = submitted_at
        super().__init__("Submission is already finalized")

class SubmissionFinalizationUnavailableError(Exception):
    pass

class SubmissionNotExpiredError(Exception):
    def __init__(self, ends_at: datetime):
        self.ends_at = ends_at
        super().__init__("Submission has not reached its ends_at time")

class SubmissionExpiredError(Exception):
    def __init__(self, ends_at: datetime):
        self.ends_at = ends_at
        super().__init__("Submission deadline has passed")

# INTERNAL DATA CLASSES

@dataclass(frozen=True)
class PreparedSubmissionTask:
    task_id: int
    task_type_id: int
    task_type_name: str
    task_number: int
    instruction: str
    image_url: str | None
    min_words: int
    draft_text: str
    word_count: int
    server_saved_at: datetime

@dataclass(frozen=True)
class PreparedSubmission:
    submission_id: int
    exam_type: ExamType | None
    started_at: datetime
    duration_seconds: int
    ends_at: datetime
    task_1: PreparedSubmissionTask
    task_2: PreparedSubmissionTask

@dataclass(frozen=True)
class SavedSubmissionDraft:
    submission_id: int
    task_id: int
    word_count: int
    server_saved_at: datetime

@dataclass(frozen=True)
class FinalizedSubmissionTask:
    task_id: int
    response_id: int
    grading_job_id: int
    word_count: int

@dataclass(frozen=True)
class FinalizedSubmission:
    submission_id: int
    submitted_at: datetime
    finalization_reason: SubmissionFinalizationReason
    responses: tuple[FinalizedSubmissionTask, ...]

# BEGIN EXAM PROCEDURE & HELPERS

def begin_submission_for_student(
        db: Session,
        *,
        student_id: int,
        exam_type: ExamType
) -> PreparedSubmission:
    _lock_student_submission_start(db, student_id)

    open_submission_id = db.scalar(
        select(Submissions.id)
        .where(
            Submissions.user_id == student_id,
            Submissions.status == SubmissionStatusEnum.OPEN
        )
        .limit(1)
    )
    if open_submission_id is not None:
        raise SubmissionAlreadyInProgressError()

    # Raises QuotaExceededError when the plan's exams for this month are used up
    check_exam_allowance(db, student_id=student_id)

    task_type_1_id, task_type_2_id = TASK_TYPE_IDS_BY_EXAM_TYPE[exam_type]

    task_1 = _select_random_active_task(db, task_type_1_id)
    task_2 = _select_random_active_task(db, task_type_2_id)

    started_at = datetime.now(timezone.utc)
    duration_seconds = _total_duration_seconds(task_1, task_2)
    ends_at = started_at + timedelta(seconds=duration_seconds)

    submission = Submissions(
        user_id=student_id,
        started_at=started_at,
        submitted_at=None,
        status=SubmissionStatusEnum.OPEN
    )
    db.add(submission)
    db.flush()

    draft_saved_at = datetime.now(timezone.utc)

    draft_1 = SubmissionDrafts(
        submission_id=submission.id,
        task_id=task_1.id,
        draft_text="",
        word_count=0,
        server_saved_at=draft_saved_at
    )
    draft_2 = SubmissionDrafts(
        submission_id=submission.id,
        task_id=task_2.id,
        draft_text="",
        word_count=0,
        server_saved_at=draft_saved_at
    )
    db.add_all([draft_1, draft_2])
    db.flush()

    return PreparedSubmission(
        submission_id=submission.id,
        exam_type=exam_type,
        started_at=started_at,
        duration_seconds=duration_seconds,
        ends_at=ends_at,
        task_1=_to_prepared_task(task_1, draft_1),
        task_2=_to_prepared_task(task_2, draft_2)
    )

def _lock_student_submission_start(db: Session, student_id: int) -> None:
    db.execute(
        text("SELECT pg_advisory_xact_lock(:lock_key)"),
        {"lock_key": student_id}
    )

def _select_random_active_task(db: Session, task_type_id: int) -> Tasks:
    task = db.scalar(
        select(Tasks)
        .options(joinedload(Tasks.task_type))
        .where(
            Tasks.task_type_id == task_type_id,
            Tasks.is_active.is_(True)
        )
        .order_by(func.random())
        .limit(1)
    )
    if task is None:
        # Internal Detail: No active Task was found for the given task_type_id
        raise SubmissionPreparationUnavailableError("Unable to start an exam right now. Please try again later. (8c120a)")
    return task

def _total_duration_seconds(task_1: Tasks, task_2: Tasks) -> int:
    return (
        task_1.task_type.time_limit_mins
        + task_2.task_type.time_limit_mins
    ) * 60

def _infer_exam_type(task_1: Tasks, task_2: Tasks) -> ExamType | None:
    task_type_ids = {task_1.task_type_id, task_2.task_type_id}

    if task_type_ids == set(TASK_TYPE_IDS_BY_EXAM_TYPE[ExamType.academic]):
        return ExamType.academic

    if task_type_ids == set(TASK_TYPE_IDS_BY_EXAM_TYPE[ExamType.general]):
        return ExamType.general

    return None

def _to_prepared_task(task: Tasks, draft: SubmissionDrafts) -> PreparedSubmissionTask:
    return PreparedSubmissionTask(
        task_id=task.id,
        task_type_id=task.task_type_id,
        task_type_name=task.task_type.name,
        task_number=task.task_type.task_number,
        instruction=task.instruction,
        image_url=task.image_url,
        min_words=task.task_type.min_words,
        draft_text=draft.draft_text,
        word_count=draft.word_count,
        server_saved_at=draft.server_saved_at
    )

# GET ACTIVE EXAM DATA PROCEDURE & HELPERS

def get_current_submission_for_student(
        db: Session,
        *,
        student_id: int
) -> PreparedSubmission:
    submission = db.scalar(
        select(Submissions)
        .where(
            Submissions.user_id == student_id,
            Submissions.status == SubmissionStatusEnum.OPEN
        )
        .order_by(Submissions.started_at.desc())
        .limit(1)
    )

    if submission is None:
        raise OpenSubmissionNotFoundError()

    rows = db.execute(
        select(SubmissionDrafts, Tasks)
        .join(Tasks, SubmissionDrafts.task_id == Tasks.id)
        .options(joinedload(Tasks.task_type))
        .where(SubmissionDrafts.submission_id == submission.id)
        .order_by(Tasks.task_type_id)
    ).all()

    if len(rows) != 2:
        # Internal Detail: Open submission does not have exactly two task drafts.
        raise SubmissionPreparationUnavailableError("Unable to load your current exam. Please try again, or contact an administrator. (526bf7)")

    draft_1, task_1 = rows[0]
    draft_2, task_2 = rows[1]

    duration_seconds = _total_duration_seconds(task_1, task_2)
    ends_at = submission.started_at + timedelta(seconds=duration_seconds)

    return PreparedSubmission(
        submission_id=submission.id,
        exam_type=_infer_exam_type(task_1, task_2),
        started_at=submission.started_at,
        duration_seconds=duration_seconds,
        ends_at=ends_at,
        task_1=_to_prepared_task(task_1, draft_1),
        task_2=_to_prepared_task(task_2, draft_2)
    )

def get_submission_task_draft_for_student(
        db: Session,
        *,
        student_id: int,
        submission_id: int,
        task_id: int
) -> PreparedSubmissionTask:
    row = db.execute(
        select(SubmissionDrafts, Tasks)
        .join(Submissions, SubmissionDrafts.submission_id == Submissions.id)
        .join(Tasks, SubmissionDrafts.task_id == Tasks.id)
        .options(joinedload(Tasks.task_type))
        .where(
            SubmissionDrafts.submission_id == submission_id,
            SubmissionDrafts.task_id == task_id,
            Submissions.user_id == student_id,
            Submissions.status == SubmissionStatusEnum.OPEN
        )
    ).one_or_none()

    if row is None:
        raise SubmissionDraftNotFoundError()

    draft, task = row
    return _to_prepared_task(task, draft)

# AUTOSAVE DRAFT PROCEDURE & HELPERS

def autosave_submission_draft_for_student(
        db: Session,
        *,
        student_id: int,
        submission_id: int,
        task_id: int,
        draft_text: str,
        base_server_saved_at: datetime
) -> SavedSubmissionDraft:
    submission = db.scalar(
        select(Submissions)
        .where(
            Submissions.id == submission_id,
            Submissions.user_id == student_id
        )
        .with_for_update()
    )

    if submission is None or submission.status != SubmissionStatusEnum.OPEN:
        raise SubmissionDraftNotFoundError()

    rows = db.execute(
        select(SubmissionDrafts, Tasks)
        .join(Tasks, SubmissionDrafts.task_id == Tasks.id)
        .options(joinedload(Tasks.task_type))
        .where(SubmissionDrafts.submission_id == submission.id)
        .order_by(Tasks.task_type_id)
        .with_for_update(of=SubmissionDrafts)
    ).all()

    if len(rows) != 2:
        # Internal Detail: Submission does not contain exactly two task drafts.
        raise SubmissionPreparationUnavailableError("Unable to save your draft. Contact your administrator if the problem persists. (cdccd8)")

    draft = next(
        (draft for draft, _task in rows if draft.task_id == task_id),
        None
    )

    if draft is None:
        raise SubmissionDraftNotFoundError()

    task_1 = rows[0][1]
    task_2 = rows[1][1]
    ends_at = submission.started_at + timedelta(seconds=_total_duration_seconds(task_1, task_2))

    saved_at = datetime.now(timezone.utc)

    if saved_at >= ends_at:
        raise SubmissionExpiredError(ends_at)

    if draft.server_saved_at != base_server_saved_at:
        raise SubmissionDraftConflictError(
            current_server_saved_at=draft.server_saved_at,
            current_word_count=draft.word_count
        )

    draft.draft_text = draft_text
    draft.word_count = _count_words(draft_text)
    draft.server_saved_at = saved_at
    db.flush()

    return SavedSubmissionDraft(
        submission_id=submission.id,
        task_id=draft.task_id,
        word_count=draft.word_count,
        server_saved_at=draft.server_saved_at
    )

def _count_words(text: str) -> int:
    return len(WORD_COUNT_REGEX.findall(text))

# FINALIZE & SUBMIT AN EXAM PROCEDURE & HELPERS

def submit_submission_for_student(
        db: Session,
        *,
        student_id: int,
        submission_id: int,
        final_drafts_by_task_id: dict[int, str],
        now: datetime | None = None
) -> FinalizedSubmission:
    return _finalize_submission(
        db,
        submission_id=submission_id,
        student_id=student_id,
        final_drafts_by_task_id=final_drafts_by_task_id,
        requested_reason=SubmissionFinalizationReason.student_submitted,
        require_expired=False,
        now=now
    )

def finalize_timed_out_submission(
        db: Session,
        *,
        submission_id: int,
        now: datetime | None = None
) -> FinalizedSubmission:
    return _finalize_submission(
        db,
        submission_id=submission_id,
        student_id=None,
        final_drafts_by_task_id=None,
        requested_reason=SubmissionFinalizationReason.timed_out,
        require_expired=True,
        now=now
    )

def _finalize_submission(
        db: Session,
        *,
        submission_id: int,
        student_id: int | None,
        final_drafts_by_task_id: dict[int, str] | None,
        requested_reason: SubmissionFinalizationReason,
        require_expired: bool,
        now: datetime | None
) -> FinalizedSubmission:
    submission_query = select(Submissions).where(Submissions.id == submission_id)

    if student_id is not None:
        submission_query = submission_query.where(Submissions.user_id == student_id)

    submission = db.scalar(submission_query.with_for_update())

    if submission is None:
        raise SubmissionFinalizationNotFoundError()

    if submission.status == SubmissionStatusEnum.SUBMITTED:
        raise SubmissionAlreadyFinalizedError(submission.submitted_at)

    if submission.status != SubmissionStatusEnum.OPEN:
        # e.g. abandoned: there is nothing left to submit
        raise SubmissionFinalizationNotFoundError()

    rows = db.execute(
        select(SubmissionDrafts, Tasks)
        .join(Tasks, SubmissionDrafts.task_id == Tasks.id)
        .options(joinedload(Tasks.task_type))
        .where(SubmissionDrafts.submission_id == submission.id)
        .order_by(Tasks.task_type_id)
        .with_for_update(of=SubmissionDrafts)
    ).all()

    if len(rows) != 2:
        # Internal Detail: Submission does not contain exactly two drafts.
        raise SubmissionFinalizationUnavailableError("Unable to submit your exam. Please try again, or contact your administrator. (16e372)")

    task_1 = rows[0][1]
    task_2 = rows[1][1]
    ends_at = submission.started_at + timedelta(seconds=_total_duration_seconds(task_1, task_2))

    now = now or datetime.now(timezone.utc)
    is_timed_out = now >= ends_at

    if require_expired and not is_timed_out:
        # TODO: Log this behaviour: the submission is being queued for grading by a timeout procedure despite having time on the clock
        raise SubmissionNotExpiredError(ends_at)

    # In the case of non-timed-out Submit actions, push a final autosave before submission
    if final_drafts_by_task_id is not None and not is_timed_out:
        actual_task_ids = {draft.task_id for draft, _task in rows}
        submitted_task_ids = set(final_drafts_by_task_id)

        if submitted_task_ids != actual_task_ids:
            # Internal Detail: Submitted final drafts do not match this exam's tasks.
            raise SubmissionFinalizationUnavailableError("The submitted tasks do not match this exam. Refresh the page and try again. (b80991)")

        for draft, _task in rows:
            draft_text = final_drafts_by_task_id[draft.task_id]
            draft.draft_text = draft_text
            draft.word_count = _count_words(draft_text)
            draft.server_saved_at = now

        db.flush()

    if is_timed_out:
        submitted_at = ends_at
        finalization_reason = SubmissionFinalizationReason.timed_out
    else:
        submitted_at = now
        finalization_reason = requested_reason

    responses: list[SubmissionResponses] = []

    for draft, _task in rows:
        response = SubmissionResponses(
            submission_id=submission.id,
            task_id=draft.task_id,
            response_text=draft.draft_text,
            word_count=draft.word_count,
            duration_sec=None # TODO: What should go here?
        )
        db.add(response)
        responses.append(response)

    db.flush()

    jobs: list[GradingJobs] = []
    for response in responses:
        job = GradingJobs(
            response_id=response.id,
            status="pending", # TODO: Need a cleaner Enum somewhere for these status values
            next_attempt_at=submitted_at
        )
        db.add(job)
        jobs.append(job)

    submission.submitted_at = submitted_at
    submission.status = SubmissionStatusEnum.SUBMITTED
    db.flush()

    return FinalizedSubmission(
        submission_id=submission.id,
        submitted_at=submitted_at,
        finalization_reason=finalization_reason,
        responses=tuple(
            FinalizedSubmissionTask(
                task_id=response.task_id,
                response_id=response.id,
                grading_job_id=job.id,
                word_count=response.word_count
            )
            for response, job in zip(responses, jobs)
        )
    )

def abandon_submission_for_student(
        db: Session,
        *,
        student_id: int,
        submission_id: int
) -> None:
    submission = db.scalar(
        select(Submissions)
        .where(
            Submissions.id == submission_id,
            Submissions.user_id == student_id
        )
        .with_for_update()
    )

    if submission is None or submission.status != SubmissionStatusEnum.OPEN:
        raise SubmissionAbandonmentNotFoundError()

    submission.status = SubmissionStatusEnum.ABANDONED
    db.flush()