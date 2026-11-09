from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy.orm import Session

from app.core.auth import AuthenticatedUser, require_role
from app.db.session import get_db
from app.schemas.me import UserRoleEnum
from app.schemas.review_requests import ReviewRequestStatus
from app.schemas.teacher import (
    ReviewRequestReassignRequest,
    TeacherListItemResponse,
    TeacherReviewRequestResponse,
    TeacherReviewSubmitRequest,
    TeacherReviewSubmitResponse,
    TeacherSubmissionDetailResponse,
    TeacherSubmissionSummaryResponse
)
from app.services.review_requests import ReviewRequestNotFoundError, ReviewRequestUnavailableError
from app.services.submission_results import (
    SubmissionResultsNotFoundError,
    SubmissionResultsUnavailableError,
    get_submission_detail_for_teacher,
    list_submission_summaries_for_teacher
)
from app.services.teacher_reviews import (
    list_teachers,
    ReviewRequestAlreadyCompletedError,
    ReviewRequestInvalidTeacherError,
    TeacherReviewAlreadyCompletedError,
    TeacherReviewQuotesNotFoundError,
    TeacherReviewLowersGradeError,
    TeacherReviewSubmissionNotFoundError,
    list_review_requests_for_teacher,
    reassign_review_request,
    submit_teacher_review
)

router = APIRouter(prefix="/teacher", tags=["teacher"])

REVIEW_REQUEST_STATUS_FILTERS = {
    "pending": ReviewRequestStatus.pending,
    "completed": ReviewRequestStatus.completed,
    "all": None
}

# VIEWING EXAMS

@router.get("/submissions", response_model=list[TeacherSubmissionSummaryResponse])
def list_submissions(
    student_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.TEACHER)),
    db: Session = Depends(get_db)
) -> list[TeacherSubmissionSummaryResponse]:
    summaries = list_submission_summaries_for_teacher(
        db,
        student_id=student_id,
        limit=limit,
        offset=offset
    )

    return [TeacherSubmissionSummaryResponse.model_validate(summary) for summary in summaries]

@router.get("/submissions/{submission_id}", response_model=TeacherSubmissionDetailResponse)
def get_submission(
    submission_id: int,
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.TEACHER)),
    db: Session = Depends(get_db)
) -> TeacherSubmissionDetailResponse:
    try:
        detail = get_submission_detail_for_teacher(db, submission_id=submission_id)

    except SubmissionResultsNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Submission not found"
        ) from exc

    except SubmissionResultsUnavailableError as exc:
        # Internal Detail: Couldn't load submission because submission responses were not in the expected shape.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to load this submission. Please try again later. (091f1f)"
        ) from exc

    return TeacherSubmissionDetailResponse.model_validate(detail)

# TEACHERS

@router.get("/teachers", response_model=list[TeacherListItemResponse])
def get_teachers(
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.TEACHER)),
    db: Session = Depends(get_db)
) -> list[TeacherListItemResponse]:
    return [TeacherListItemResponse.model_validate(teacher) for teacher in list_teachers(db)]

# REVIEW REQUESTS

@router.get("/review-requests", response_model=list[TeacherReviewRequestResponse])
def list_review_requests(
    status_filter: Literal["pending", "completed", "all"] = Query(default="pending", alias="status"),
    assigned_to: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.TEACHER)),
    db: Session = Depends(get_db)
) -> list[TeacherReviewRequestResponse]:
    summaries = list_review_requests_for_teacher(
        db,
        status=REVIEW_REQUEST_STATUS_FILTERS[status_filter],
        assigned_to=assigned_to,
        limit=limit,
        offset=offset
    )

    return [TeacherReviewRequestResponse.model_validate(summary) for summary in summaries]

@router.patch(
        "/review-requests/{submission_id}/assignee",
        response_model=TeacherReviewRequestResponse
)
def reassign_request(
    submission_id: int,
    payload: ReviewRequestReassignRequest,
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.TEACHER)),
    db: Session = Depends(get_db)
) -> TeacherReviewRequestResponse:
    try:
        summary = reassign_review_request(
            db,
            submission_id=submission_id,
            teacher_id=payload.teacher_id
        )
        db.commit()

    except (TeacherReviewSubmissionNotFoundError, ReviewRequestNotFoundError) as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No active review request for this exam"
        ) from exc

    except ReviewRequestAlreadyCompletedError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "review_already_completed",
                "message": "Both tasks have already been reviewed, so there is nothing left to reassign"
            }
        ) from exc

    except ReviewRequestInvalidTeacherError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "invalid_teacher",
                "message": "teacher_id must belong to an active teacher"
            }
        ) from exc

    except ReviewRequestUnavailableError as exc:
        # Internal Detail: Couldn't reassign review request because rows were not in the expected shape.
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to reassign this review request. Please try again. (a6cff8)"
        ) from exc

    except Exception:
        db.rollback()
        raise

    return TeacherReviewRequestResponse.model_validate(summary)

@router.post(
        "/review-requests/{submission_id}/tasks/{task_number}/review",
        response_model=TeacherReviewSubmitResponse,
        status_code=status.HTTP_201_CREATED
)

def submit_review(
    submission_id: int,
    payload: TeacherReviewSubmitRequest,
    task_number: int = Path(ge=1, le=2),
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.TEACHER)),
    db: Session = Depends(get_db)
) -> TeacherReviewSubmitResponse:
    try:
        saved = submit_teacher_review(
            db,
            teacher_id=current.user.id,
            submission_id=submission_id,
            task_number=task_number,
            review=payload
        )
        db.commit()

    except (TeacherReviewSubmissionNotFoundError, ReviewRequestNotFoundError) as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No active review request for this exam"
        ) from exc

    except TeacherReviewAlreadyCompletedError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "task_already_reviewed",
                "message": "This task has already been reviewed"
            }
        ) from exc

    except TeacherReviewQuotesNotFoundError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "quotes_not_found",
                "message": "Some annotation quotes could not be found in the Student's writing",
                "quotes": exc.quotes
            }
        ) from exc

    except TeacherReviewLowersGradeError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "grade_lowered",
                "message": "A review can keep a band the same or raise it, but not lower it",
                "criteria": [
                    {
                        "criterion": lowered.criterion,
                        "current_band": lowered.current_band,
                        "submitted_band": lowered.submitted_band
                    }
                    for lowered in exc.lowered
                ]
            }
        ) from exc

    except ReviewRequestUnavailableError as exc:
        # Internal Detail: Couldn't save review because review request rows were not in the expected shape.
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to save this review. Please try again. (3420e4)"
        ) from exc

    except Exception:
        db.rollback()
        raise

    return TeacherReviewSubmitResponse.model_validate(saved)