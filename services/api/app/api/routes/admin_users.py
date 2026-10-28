from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.auth import AuthenticatedUser, require_role
from app.db.session import get_db
from app.schemas.me import UserRoleEnum
from app.schemas.admin_users import (
    PreregisterUserRequest,
    PreregisterUserResponse,
    FetchedUserSummaryResponse
)
from app.services.admin_users import (
    preregister_user,
    list_users_for_admin
)

router = APIRouter(prefix="/admin/users", tags=["admin"])

@router.get(
        "",
        response_model=list[FetchedUserSummaryResponse]
)
def list_admin_users(
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.ADMIN)),
    db: Session = Depends(get_db)
) -> list[FetchedUserSummaryResponse]:
    users = list_users_for_admin(db=db)

    return [
        FetchedUserSummaryResponse.model_validate(user)
        for user in users
    ]

@router.post(
    "",
    response_model=PreregisterUserResponse,
    status_code=status.HTTP_201_CREATED
)
def create_preregistered_user(
    request: PreregisterUserRequest,
    db: Session = Depends(get_db),
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.ADMIN))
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