"""
The purpose of this file is to provide a service that creates a new exam for a student, including loading the appropriate Tasks and beginning the timer.

This class defines two classes: PreparedSubmissionTask and PreparedSubmission. Currently, these exactly mirror the output shape of the response objects
of SubmissionTaskResponse and SubmissionBeginResponse. Rather than reusing that schema, I have defined an internal schema here in case there is ever a need
to store data in these classes (or similar internal classes) that should not be sent to the client.

begin_submission_for_student() is the function that attempts to initialise a new exam. The procedure is as follows:

1) Create an advisory lock on this transaction using the student's ID. This prevents a near-simultaneous transaction from creating a new exam for the same student
while the first one is being created. This lock is removed automatically when the transaction is over.

2) Look for any existing submissions that are not closed (i.e. do not have a submitted_at time recorded) for this student. If any such open submissions are found,
we reject the attempt with a SubmissionAlreadyInProgressError.

3) Get the correct task_id for Tasks 1 and 2 according to the exam type. Currently, Academic Tasks 1 and 2 are '1' and '2' respectively in our tables, and General
Tasks 1 and 2 are '3' and '4'. Use these IDs to fetch two random Tasks within our specifications. If a suitable Task can't be found, we raise a 
SubmissionPreparationUnavailableError.

4) Record the started_at time for the exam, in UTC. Add the time_limit_mins for both Task types together and convert into seconds to get a total duration_seconds,
since Students should be free to spend the combined time across Tasks however they like. In other words, the time_limit_mins per Task are recommendations. Finally,
record an ends_at time in UTC in case the client application wants to use it.

5) Create a row in the submission table, with an empty submitted_at time (i.e., an "open" exam) and add+flush this row so that we can get the generated ID for this row.

6) Use the ID from the submission table row in order to create a submission_responses row for EACH task. Add+flush both submission_responses rows to get their IDs.

7) Return a PreparedSubmission object containing 2x PreparedSubmissionTasks. This gets returned to the caller, and it is the caller (the API route handler) who will
finally commit this whole transaction, or roll it back if there are any errors in the process. The caller will then convert the PreparedSubmission object into a
SubmissionBeginResponse object and pass it back to the requester.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, joinedload

from app.models.tables import SubmissionResponses, Submissions, Tasks
from app.schemas.submission import ExamType

TASK_TYPE_IDS_BY_EXAM_TYPE = {
    ExamType.academic: (1, 2),
    ExamType.general: (3, 4)
}

class SubmissionAlreadyInProgressError(Exception):
    pass

class SubmissionPreparationUnavailableError(Exception):
    pass

@dataclass(frozen=True)
class PreparedSubmissionTask:
    response_id: int
    task_id: int
    task_type_id: int
    task_type_name: str
    task_number: int
    instruction: str
    image_url: str | None
    min_words: int

@dataclass(frozen=True)
class PreparedSubmission:
    submission_id: int
    exam_type: ExamType
    started_at: datetime
    duration_seconds: int
    ends_at: datetime
    task_1: PreparedSubmissionTask
    task_2: PreparedSubmissionTask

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
            Submissions.submitted_at.is_(None)
        )
        .limit(1)
    )
    if open_submission_id is not None:
        raise SubmissionAlreadyInProgressError()

    task_type_1_id, task_type_2_id = TASK_TYPE_IDS_BY_EXAM_TYPE[exam_type]

    task_1 = _select_random_active_task(db, task_type_1_id)
    task_2 = _select_random_active_task(db, task_type_2_id)

    started_at = datetime.now(timezone.utc)
    duration_seconds = _total_duration_seconds(task_1, task_2)
    ends_at = started_at + timedelta(seconds=duration_seconds)

    submission = Submissions(
        user_id=student_id,
        started_at=started_at,
        submitted_at=None
    )
    db.add(submission)
    db.flush()

    response_1 = SubmissionResponses(
        submission_id=submission.id,
        task_id=task_1.id,
        response_text="",
        word_count=0,
        duration_sec=None
    )
    response_2 = SubmissionResponses(
        submission_id=submission.id,
        task_id=task_2.id,
        response_text="",
        word_count=0,
        duration_sec=None
    )
    db.add_all([response_1, response_2])
    db.flush()

    return PreparedSubmission(
        submission_id=submission.id,
        exam_type=exam_type,
        started_at=started_at,
        duration_seconds=duration_seconds,
        ends_at=ends_at,
        task_1=_to_prepared_task(task_1, response_1.id),
        task_2=_to_prepared_task(task_2, response_2.id)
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
        # TODO: Log this event so that we can investigate issues with Task availability.
        raise SubmissionPreparationUnavailableError("No active Task was found for task_type_id: " + str(task_type_id))
    return task

def _total_duration_seconds(task_1: Tasks, task_2: Tasks) -> int:
    return (
        task_1.task_type.time_limit_mins
        + task_2.task_type.time_limit_mins
    ) * 60

def _to_prepared_task(task: Tasks, response_id: int) -> PreparedSubmissionTask:
    return PreparedSubmissionTask(
        response_id=response_id,
        task_id=task.id,
        task_type_id=task.task_type_id,
        task_type_name=task.task_type.name,
        task_number=task.task_type.task_number,
        instruction=task.instruction,
        image_url=task.image_url,
        min_words=task.task_type.min_words
    )