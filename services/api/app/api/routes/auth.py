from fastapi import APIRouter, Depends, status

from app.core.auth import AuthenticatedUser, get_current_user
from app.schemas.me import CurrentUserResponse

router = APIRouter(prefix="/auth", tags=["auth"])

@router.post("/sync-profile", response_model=CurrentUserResponse, status_code=status.HTTP_200_OK)
def sync_profile(
    current: AuthenticatedUser = Depends(get_current_user)
) -> CurrentUserResponse:
    return current.to_response()

@router.post("/logout", status_code=status.HTTP_200_OK)
def logout() -> dict[str, str]:
    # TODO: If necessary, log this event. Actual log out is handled by the frontend/MSAL, not by the backend.
    return {"status": "ok"}