from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.core.auth import AuthenticatedUser, require_role
from app.db.session import get_db
from app.schemas.me import UserRoleEnum
from app.schemas.submission import (
    SubmissionTaskDraftResponse,
    SubmissionBeginRequest,
    SubmissionExamResponse,
    SubmissionDraftAutosaveRequest,
    SubmissionDraftAutosaveResponse,
    SubmissionSubmitRequest,
    SubmissionFinalizeResponse,
    SubmissionFinalizedTaskResponse
)
from app.schemas.submission_results import SubmissionDetailResponse, SubmissionSummaryResponse
from app.services.submission_results import (
    SubmissionResultsNotFoundError,
    SubmissionResultsUnavailableError,
    get_submission_detail_for_student,
    list_submission_summaries_for_student
)
from app.services.submissions import (
    PreparedSubmissionTask,
    OpenSubmissionNotFoundError,
    SubmissionAlreadyInProgressError,
    SubmissionPreparationUnavailableError,
    SubmissionDraftConflictError,
    SubmissionDraftNotFoundError,
    SubmissionFinalizationNotFoundError,
    SubmissionFinalizationUnavailableError,
    SubmissionAlreadyFinalizedError,
    SubmissionExpiredError,
    SubmissionAbandonmentNotFoundError,
    abandon_submission_for_student,
    begin_submission_for_student,
    get_current_submission_for_student,
    get_submission_task_draft_for_student,
    autosave_submission_draft_for_student,
    submit_submission_for_student
)

router = APIRouter(prefix="/student/me/submissions", tags=["student"])

@router.get("/current", response_model=SubmissionExamResponse)
def get_current_submission(
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.STUDENT)),
    db: Session = Depends(get_db)
) -> SubmissionExamResponse:
    try:
        prepared = get_current_submission_for_student(
            db,
            student_id=current.user.id
        )

    except OpenSubmissionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No exam is currently in progress for this Student"
        ) from exc

    except SubmissionPreparationUnavailableError as exc:
        # TODO: Log this error, indicating something went wrong with reloading the user's currently-open exam
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc)
        ) from exc

    return SubmissionExamResponse(
        submission_id=prepared.submission_id,
        exam_type=prepared.exam_type,
        started_at=prepared.started_at,
        duration_seconds=prepared.duration_seconds,
        ends_at=prepared.ends_at,
        task_1=_task_response(prepared.task_1),
        task_2=_task_response(prepared.task_2)
    )

@router.get(
        "/{submission_id}/drafts/{task_id}",
        response_model=SubmissionTaskDraftResponse
)
def get_submission_draft(
    submission_id: int,
    task_id: int,
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.STUDENT)),
    db: Session = Depends(get_db)
) -> SubmissionTaskDraftResponse:
    try:
        draft = get_submission_task_draft_for_student(
            db,
            student_id=current.user.id,
            submission_id=submission_id,
            task_id=task_id
        )
    except SubmissionDraftNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Draft not found"
        ) from exc

    return _task_response(draft)

@router.post("", response_model=SubmissionExamResponse, status_code=status.HTTP_201_CREATED)
def begin_submission(
    payload: SubmissionBeginRequest,
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.STUDENT)),
    db: Session = Depends(get_db)
) -> SubmissionExamResponse:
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

    return SubmissionExamResponse(
        submission_id=prepared.submission_id,
        exam_type=prepared.exam_type,
        started_at=prepared.started_at,
        duration_seconds=prepared.duration_seconds,
        ends_at=prepared.ends_at,
        task_1=_task_response(prepared.task_1),
        task_2=_task_response(prepared.task_2)
    )

@router.patch(
        "/{submission_id}/drafts/{task_id}",
        response_model=SubmissionDraftAutosaveResponse
)
def autosave_submission_draft(
    submission_id: int,
    task_id: int,
    payload: SubmissionDraftAutosaveRequest,
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.STUDENT)),
    db: Session = Depends(get_db)
) -> SubmissionDraftAutosaveResponse:
    try:
        saved = autosave_submission_draft_for_student(
            db,
            student_id=current.user.id,
            submission_id=submission_id,
            task_id=task_id,
            draft_text=payload.draft_text,
            base_server_saved_at=payload.base_server_saved_at
        )
        db.commit()

    except SubmissionExpiredError as exc:
        # TODO: Log this autosave attempt for a closed submission
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "submission_expired",
                "message": "This exam has reached its time limit",
                "ends_at": exc.ends_at.isoformat()
            }
        ) from exc

    except SubmissionDraftConflictError as exc:
        # TODO: Log this autosave conflict for investigation
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "draft_conflict",
                "message": "This draft has already been saved more recently.",
                "current_server_saved_at": exc.current_server_saved_at.isoformat(),
                "current_word_count": exc.current_word_count
            }
        ) from exc

    except SubmissionDraftNotFoundError as exc:
        # TODO: Log attempts to publish autosaves for unknown drafts
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Unable to autosave, draft not found"
        ) from exc

    except SubmissionPreparationUnavailableError as exc:
        # TODO: Log misc service issue with autosave
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc)
        ) from exc

    except Exception:
        db.rollback()
        raise

    return SubmissionDraftAutosaveResponse(
        submission_id=saved.submission_id,
        task_id=saved.task_id,
        word_count=saved.word_count,
        server_saved_at=saved.server_saved_at
    )

@router.post(
        "/{submission_id}/abandon",
        status_code=status.HTTP_204_NO_CONTENT,
        response_class=Response
)
def abandon_submission(
    submission_id: int,
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.STUDENT)),
    db: Session = Depends(get_db)
) -> Response:
    try:
        abandon_submission_for_student(
            db,
            student_id=current.user.id,
            submission_id=submission_id
        )
        db.commit()

    except SubmissionAbandonmentNotFoundError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Open submission not found"
        ) from exc

    except Exception:
        db.rollback()
        raise

    return Response(status_code=status.HTTP_204_NO_CONTENT)

@router.post(
        "/{submission_id}/submit",
        response_model=SubmissionFinalizeResponse,
        status_code=status.HTTP_200_OK
)
def submit_submission(
    submission_id: int,
    payload: SubmissionSubmitRequest,
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.STUDENT)),
    db: Session = Depends(get_db)
) -> SubmissionFinalizeResponse:
    try:
        finalized = submit_submission_for_student(
            db,
            student_id=current.user.id,
            submission_id=submission_id,
            final_drafts_by_task_id={
                draft.task_id: draft.draft_text
                for draft in payload.drafts
            }
        )
        db.commit()

    except SubmissionFinalizationNotFoundError as exc:
        db.rollback()
        # TODO: Log event, client submitted an exam that wasn't found
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Open submission not found"
        ) from exc

    except SubmissionAlreadyFinalizedError as exc:
        db.rollback()
        # TODO: Log event, client submitted an exam that is already finalized
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "submission_already_finalized",
                "message": "This submission has already been finalized",
                "submitted_at": exc.submitted_at.isoformat()
            }
        ) from exc

    except SubmissionFinalizationUnavailableError as exc:
        db.rollback()
        # TODO: Log this event, most likely a non-2 number of draft responses were found
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc)
        ) from exc

    except Exception:
        db.rollback()
        raise

    return SubmissionFinalizeResponse(
        submission_id=finalized.submission_id,
        submitted_at=finalized.submitted_at,
        finalization_reason=finalized.finalization_reason,
        responses=[
            SubmissionFinalizedTaskResponse(
                task_id=response.task_id,
                response_id=response.response_id,
                grading_job_id=response.grading_job_id,
                word_count=response.word_count
            )
            for response in finalized.responses
        ]
    )

@router.get("", response_model=list[SubmissionSummaryResponse])
def list_submissions(
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.STUDENT)),
    db: Session = Depends(get_db)
) -> list[SubmissionSummaryResponse]:
    summaries = list_submission_summaries_for_student(
        db,
        student_id=current.user.id
    )

    return [SubmissionSummaryResponse.model_validate(summary) for summary in summaries]

@router.get("/{submission_id}", response_model=SubmissionDetailResponse)
def get_submission(
    submission_id: int,
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.STUDENT)),
    db: Session = Depends(get_db)
) -> SubmissionDetailResponse:
    try:
        detail = get_submission_detail_for_student(
            db,
            student_id=current.user.id,
            submission_id=submission_id
        )

    except SubmissionResultsNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Submission not found"
        ) from exc

    except SubmissionResultsUnavailableError as exc:
        # TODO: Log this error, the submission's responses are not in the expected shape
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc)
        ) from exc

    return SubmissionDetailResponse.model_validate(detail)

def _task_response(task: PreparedSubmissionTask) -> SubmissionTaskDraftResponse:
    return SubmissionTaskDraftResponse(
        task_id=task.task_id,
        task_type_id=task.task_type_id,
        task_type_name=task.task_type_name,
        task_number=task.task_number,
        instruction=task.instruction,
        image_url=task.image_url,
        min_words=task.min_words,
        draft_text=task.draft_text,
        word_count=task.word_count,
        server_saved_at=task.server_saved_at
    )