"""
TODO: WRITE DOCS FOR THIS FILE
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.auth import AuthenticatedUser, require_role
from app.db.session import get_db
from app.schemas.submission import (
    SubmissionTaskResponse,
    SubmissionBeginRequest,
    SubmissionBeginResponse
)
from app.services.submissions import (
    PreparedSubmissionTask,
    SubmissionAlreadyInProgressError,
    SubmissionPreparationUnavailableError,
    begin_submission_for_student
)

router = APIRouter(prefix="/student/me/submissions", tags=["student"])

@router.post("", response_model=SubmissionBeginResponse, status_code=status.HTTP_201_CREATED)
def begin_submission(
    payload: SubmissionBeginRequest,
    current: AuthenticatedUser = Depends(require_role("student")),
    db: Session = Depends(get_db)
) -> SubmissionBeginResponse:
    try:
        prepared = begin_submission_for_student(
            db,
            student_id=current.user.id,
            exam_type=payload.exam_type
        )
        db.commit()

    except SubmissionAlreadyInProgressError as exc:
        # TODO: ? Should we log denied duplicate events?
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An exam is already in progress for this Student."
        ) from exc

    except SubmissionPreparationUnavailableError as exc:
        # TODO: Log this error so we can determine what has gone wrong with building a new exam.
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc)
        ) from exc

    except Exception:
        db.rollback()
        raise

    return SubmissionBeginResponse(
        submission_id=prepared.submission_id,
        exam_type=prepared.exam_type,
        started_at=prepared.started_at,
        duration_seconds=prepared.duration_seconds,
        ends_at=prepared.ends_at,
        task_1=_task_response(prepared.task_1),
        task_2=_task_response(prepared.task_2)
    )

def _task_response(task: PreparedSubmissionTask) -> SubmissionTaskResponse:
    return SubmissionTaskResponse(
        task_id=task.task_id,
        task_type_id=task.task_type_id,
        task_type_name=task.task_type_name,
        task_number=task.task_number,
        instruction=task.instruction,
        image_url=task.image_url,
        min_words=task.min_words,
        server_saved_at=task.server_saved_at
    )