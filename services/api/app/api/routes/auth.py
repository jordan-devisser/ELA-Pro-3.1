from fastapi import APIRouter, Depends, HTTPException, status

from app.core.auth import AuthenticatedUser, get_current_user
from app.schemas.me import CurrentUserResponse

router = APIRouter(prefix="/auth")

ROLE_SLUGS = {
    "Student": "student",
    "Teacher": "teacher",
    "Administrator": "admin"
}

def build_current_user_response(current: AuthenticatedUser) -> CurrentUserResponse:
    user = current.user

    if user.role is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Fatal - No role configured for user"
        )

    role_slug = ROLE_SLUGS.get(user.role.name)
    if role_slug is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Fatal - Unknown role configured for the user"
        )

    return CurrentUserResponse(
        id=user.id,
        email=user.email,
        first_name=user.first_name,
        last_name=user.last_name,
        role_id=user.role_id,
        role=role_slug,
        is_active=user.is_active
    )

@router.post(
    "/sync-profile",
    response_model=CurrentUserResponse,
    status_code=status.HTTP_200_OK
)
def sync_profile(
    current: AuthenticatedUser = Depends(get_current_user)
) -> CurrentUserResponse:
    return build_current_user_response(current)

@router.post("/logout", status_code=status.HTTP_200_OK)
def logout() -> dict[str, str]:
    # TODO: If necessary, log this event. Actual log out is handled by the frontend/MSAL, not by the backend.
    return {"status": "ok"}