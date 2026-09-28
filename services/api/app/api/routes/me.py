from fastapi import APIRouter, Depends

from app.core.auth import AuthenticatedUser, get_current_user
from app.schemas.me import CurrentUserResponse

router = APIRouter(prefix="/me", tags=["me"])

@router.get("", response_model=CurrentUserResponse)
def read_me(current: AuthenticatedUser = Depends(get_current_user)) -> CurrentUserResponse:
    return current.to_response()