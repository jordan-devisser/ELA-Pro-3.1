from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.auth import (
    AuthenticatedUser,
    require_role
)
from app.db.session import get_db
from app.schemas.admin_users import (
    FetchedSubscriptionSummaryResponse,
    SubscriptionPlanRequest,
    SubscriptionPlanResponse
)
from app.schemas.me import UserRoleEnum
from app.schemas.subscription_usage import SubscriptionUsageResponse
from app.services.subscription_usage import NoActiveSubscriptionError, build_usage_response, get_plan_usage
from app.services.subscriptions import (
    cancel_paid_subscription,
    change_subscription_plan,
    get_current_subscription_for_student,
    list_active_subscription_plans,
    list_visible_subscription_history,
    resume_subscription
)

router = APIRouter(prefix="/student", tags=["student"])

@router.get(
    "/me/subscriptions/current",
    response_model=FetchedSubscriptionSummaryResponse
)
def get_current_subscription(
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.STUDENT)),
    db: Session = Depends(get_db)
) -> FetchedSubscriptionSummaryResponse:
    return get_current_subscription_for_student(db, student_id=current.user.id)

@router.get(
    "/me/subscriptions/usage",
    response_model=SubscriptionUsageResponse
)
def get_subscription_usage(
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.STUDENT)),
    db: Session = Depends(get_db)
) -> SubscriptionUsageResponse:
    try:
        usage = get_plan_usage(db, student_id=current.user.id)

    except NoActiveSubscriptionError as exc:
        # Internal Detail: Active Student does not have a current Subscription.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to load your plan usage. Please contact support. (8f52c1)"
        ) from exc

    response = build_usage_response(usage)
    # Saves a term that get_plan_usage rolled over because the renewal worker hadn't yet, so the id above is real
    db.commit()

    return response

@router.get(
    "/me/subscriptions",
    response_model=list[FetchedSubscriptionSummaryResponse]
)
def get_subscription_history(
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.STUDENT)),
    db: Session = Depends(get_db)
) -> list[FetchedSubscriptionSummaryResponse]:
    return list_visible_subscription_history(db, user_id=current.user.id)

@router.get(
    "/subscription-plans",
    response_model=list[SubscriptionPlanResponse]
)
def get_subscription_plans(
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.STUDENT)),
    db: Session = Depends(get_db)
) -> list[SubscriptionPlanResponse]:
    return list_active_subscription_plans(db)

@router.post(
    "/me/subscriptions/change-plan",
    response_model=FetchedSubscriptionSummaryResponse
)
def change_current_subscription_plan(
    request: SubscriptionPlanRequest,
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.STUDENT)),
    db: Session = Depends(get_db)
) -> FetchedSubscriptionSummaryResponse:
    return change_subscription_plan(
        db,
        user_id=current.user.id,
        new_plan_id=request.plan_id
    )

@router.post(
    "/me/subscriptions/{subscription_id}/cancel",
    response_model=FetchedSubscriptionSummaryResponse
)
def cancel_current_subscription(
    subscription_id: int,
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.STUDENT)),
    db: Session = Depends(get_db)
) -> FetchedSubscriptionSummaryResponse:
    return cancel_paid_subscription(
        db,
        user_id=current.user.id,
        subscription_id=subscription_id
    )


@router.post(
    "/me/subscriptions/{subscription_id}/resume",
    response_model=FetchedSubscriptionSummaryResponse
)
def resume_current_subscription(
    subscription_id: int,
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.STUDENT)),
    db: Session = Depends(get_db)
) -> FetchedSubscriptionSummaryResponse:
    return resume_subscription(
        db,
        user_id=current.user.id,
        subscription_id=subscription_id
    )