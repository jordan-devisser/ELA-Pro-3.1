from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.auth import AuthenticatedUser, require_role
from app.db.session import get_db
from app.schemas.me import UserRoleEnum
from app.schemas.admin_users import (
    FetchedSubscriptionSummaryResponse,
    FetchedUserSummaryResponse,
    PreregisterUserRequest,
    PreregisterUserResponse,
    SubscriptionPlanRequest,
    SubscriptionPlanResponse,
    UpdateUserActiveStateRequest,
    UpdateUserRoleRequest
)
from app.services.admin_users import (
    change_subscription_plan,
    change_user_role,
    create_subscription,
    cancel_subscription,
    get_user_for_admin,
    list_active_subscription_plans,
    list_user_subscriptions_for_admin,
    list_users_for_admin,
    preregister_user,
    resume_subscription,
    set_user_active_state
)

router = APIRouter(prefix="/admin/users", tags=["admin"])
subscription_plans_router = APIRouter(prefix="/admin/subscription-plans", tags=["admin"])

@router.get(
        "",
        response_model=list[FetchedUserSummaryResponse]
)
def list_users(
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.ADMIN)),
    db: Session = Depends(get_db)
) -> list[FetchedUserSummaryResponse]:
    return list_users_for_admin(db=db)

@router.post(
    "",
    response_model=PreregisterUserResponse,
    status_code=status.HTTP_201_CREATED
)
def create_preregistered_user(
    request: PreregisterUserRequest,
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.ADMIN)),
    db: Session = Depends(get_db)
) -> PreregisterUserResponse:
    user = preregister_user(
        db=db,
        request=request,
        created_by_user_id=current.user.id
    )

    return PreregisterUserResponse(
        id=user.id,
        email=user.email,
        first_name=user.first_name,
        last_name=user.last_name,
        role_id=user.role_id,
        role=request.role,
        is_active=user.is_active,
        entra_identity_linked=False
    )

@router.get(
    "/{user_id}",
    response_model=FetchedUserSummaryResponse
)
def get_user(
    user_id: int,
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.ADMIN)),
    db: Session = Depends(get_db)
) -> FetchedUserSummaryResponse:
    return get_user_for_admin(db=db, user_id=user_id)

@router.get(
    "/{user_id}/subscriptions",
    response_model=list[FetchedSubscriptionSummaryResponse]
)
def get_user_subscriptions(
    user_id: int,
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.ADMIN)),
    db: Session = Depends(get_db)
) -> list[FetchedSubscriptionSummaryResponse]:
    return list_user_subscriptions_for_admin(db=db, user_id=user_id)

@router.patch(
    "/{user_id}/active-state",
    response_model=FetchedUserSummaryResponse
)
def update_user_active_state(
    user_id: int,
    request: UpdateUserActiveStateRequest,
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.ADMIN)),
    db: Session = Depends(get_db)
) -> FetchedUserSummaryResponse:
    return set_user_active_state(
        db=db,
        user_id=user_id,
        is_active=request.is_active,
        updated_by_user_id=current.user.id
    )

@router.patch(
    "/{user_id}/role",
    response_model=FetchedUserSummaryResponse
)
def update_user_role(
    user_id: int,
    request: UpdateUserRoleRequest,
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.ADMIN)),
    db: Session = Depends(get_db)
) -> FetchedUserSummaryResponse:
    return change_user_role(
        db=db,
        user_id=user_id,
        new_role=request.role,
        updated_by_user_id=current.user.id
    )

@router.post(
    "/{user_id}/subscriptions",
    response_model=FetchedSubscriptionSummaryResponse,
    status_code=status.HTTP_201_CREATED
)
def create_user_subscription(
    user_id: int,
    request: SubscriptionPlanRequest,
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.ADMIN)),
    db: Session = Depends(get_db)
) -> FetchedSubscriptionSummaryResponse:
    return create_subscription(
        db=db,
        user_id=user_id,
        plan_id=request.plan_id
    )

@router.post(
    "/{user_id}/subscriptions/{subscription_id}/cancel",
    response_model=FetchedSubscriptionSummaryResponse
)
def cancel_user_subscription(
    user_id: int,
    subscription_id: int,
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.ADMIN)),
    db: Session = Depends(get_db)
) -> FetchedSubscriptionSummaryResponse:
    return cancel_subscription(
        db=db,
        user_id=user_id,
        subscription_id=subscription_id
    )

@router.post(
    "/{user_id}/subscriptions/change-plan",
    response_model=FetchedSubscriptionSummaryResponse
)
def change_user_subscription_plan(
    user_id: int,
    request: SubscriptionPlanRequest,
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.ADMIN)),
    db: Session = Depends(get_db)
) -> FetchedSubscriptionSummaryResponse:
    return change_subscription_plan(
        db=db,
        user_id=user_id,
        new_plan_id=request.plan_id
    )

@subscription_plans_router.get(
    "",
    response_model=list[SubscriptionPlanResponse]
)
def get_subscription_plans(
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.ADMIN)),
    db: Session = Depends(get_db)
) -> list[SubscriptionPlanResponse]:
    return list_active_subscription_plans(db=db)

@router.post(
    "/{user_id}/subscriptions/{subscription_id}/resume",
    response_model=FetchedSubscriptionSummaryResponse
)
def resume_user_subscription(
    user_id: int,
    subscription_id: int,
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.ADMIN)),
    db: Session = Depends(get_db)
) -> FetchedSubscriptionSummaryResponse:
    return resume_subscription(
        db=db,
        user_id=user_id,
        subscription_id=subscription_id
    )