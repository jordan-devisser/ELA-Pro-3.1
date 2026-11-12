from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.core.auth import AuthenticatedUser, require_role
from app.db.session import get_db
from app.schemas.me import UserRoleEnum
from app.schemas.review_requests import ReviewRequestCreateRequest, ReviewRequestResponse
from app.services.review_requests import (
    ReviewRequestAlreadyExistsError,
    ReviewRequestGradingPendingError,
    ReviewRequestNotCancellableError,
    ReviewRequestNotFoundError,
    ReviewRequestSubmissionNotFoundError,
    ReviewRequestUnavailableError,
    cancel_review_request_for_student,
    request_review_for_student
)
from app.services.subscription_usage import NoActiveSubscriptionError, QuotaExceededError

router = APIRouter(prefix="/student/me/submissions", tags=["student"])

@router.post(
        "/{submission_id}/review-request",
        response_model=ReviewRequestResponse,
        status_code=status.HTTP_201_CREATED
)
def request_review(
    submission_id: int,
    payload: ReviewRequestCreateRequest,
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.STUDENT)),
    db: Session = Depends(get_db)
) -> ReviewRequestResponse:
    try:
        summary = request_review_for_student(
            db,
            student_id=current.user.id,
            submission_id=submission_id,
            task_1_comment=payload.task_1_comment,
            task_2_comment=payload.task_2_comment,
            buy_extra=payload.buy_extra
        )
        db.commit()

    except ReviewRequestSubmissionNotFoundError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Submission not found"
        ) from exc

    except ReviewRequestAlreadyExistsError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "review_already_requested",
                "message": "A teacher review has already been requested for this exam"
            }
        ) from exc

    except ReviewRequestGradingPendingError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "grading_in_progress",
                "message": "This exam is still being graded."
            }
        ) from exc

    except QuotaExceededError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=exc.detail()
        ) from exc

    except NoActiveSubscriptionError as exc:
        # Internal Detail: Active Student does not have a current Subscription.
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Teacher review is temporarily unavailable. Please contact an administrator. (c2a5e8)"
        ) from exc

    except ReviewRequestUnavailableError as exc:
        # Internal Detail: No teachers exist, or exam responses are not in the expected shape
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Teacher review is temporarily unavailable. Please try again later. (1b4083)"
        ) from exc

    except Exception:
        db.rollback()
        raise

    return ReviewRequestResponse.model_validate(summary)

@router.delete(
        "/{submission_id}/review-request",
        status_code=status.HTTP_204_NO_CONTENT,
        response_class=Response
)
def cancel_review_request(
    submission_id: int,
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.STUDENT)),
    db: Session = Depends(get_db)
) -> Response:
    try:
        cancel_review_request_for_student(
            db,
            student_id=current.user.id,
            submission_id=submission_id
        )
        db.commit()

    except ReviewRequestSubmissionNotFoundError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Submission not found"
        ) from exc

    except ReviewRequestNotFoundError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No active review request for this exam"
        ) from exc

    except ReviewRequestNotCancellableError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "review_in_progress",
                "message": "A teacher has already reviewed part of this exam, so the request can no longer be cancelled"
            }
        ) from exc

    except Exception:
        db.rollback()
        raise

    return Response(status_code=status.HTTP_204_NO_CONTENT)