from typing import Any
from datetime import datetime, timezone

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from jwt.exceptions import PyJWTError
from sqlalchemy import select
from sqlalchemy.orm import Session
from pydantic import EmailStr, TypeAdapter, ValidationError
from collections.abc import Iterable
from typing import Callable

from app.core.settings import get_settings
from app.db.session import get_db, set_audit_user
from app.services.subscriptions import create_free_subscription
from app.models.tables import Users, UserIdentities, UserRoles
from app.schemas.me import (
    CurrentUserResponse,
    UserRoleEnum
)

PROVIDER_NAME = "microsoft"

bearer_scheme = HTTPBearer(auto_error=False)
email_adapter = TypeAdapter(EmailStr)

class AuthenticatedUser:
    def __init__(self, user: Users, claims: dict[str, Any]):
        self.user = user
        self.claims = claims

    def to_response(self) -> CurrentUserResponse:
        try:
            role = UserRoleEnum.from_database_id(self.user.role_id)
        except ValueError as exc:
            # Internal Detail: Unrecognised or missing role_id found.
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Unable to load your account. Please contact an administrator. (56aa46)"
            ) from exc

        return CurrentUserResponse(
            id=self.user.id,
            email=self.user.email,
            first_name=self.user.first_name,
            last_name=self.user.last_name,
            role_id=self.user.role_id,
            role=role,
            is_active=self.user.is_active
        )

def get_current_user(
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
        db: Session = Depends(get_db)
) -> AuthenticatedUser:
    if credentials is None:
        # TODO: Consider logging? Although logging requests with no auth token may be overkill.
        raise _unauthorized()

    claims = _validate_access_token(credentials.credentials)
    user = _sync_user_from_entra_claims(db, claims)

    # Every change this request makes from here on is logged as made by this user
    set_audit_user(db, user.id)

    return AuthenticatedUser(user=user, claims=claims)

def _unauthorized(message: str = "Not authenticated") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=message,
        headers={"WWW-Authenticate": "Bearer"}
    )

def _forbidden(message: str = "Forbidden") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=message
    )

def require_role(required_role: UserRoleEnum) -> Callable[..., AuthenticatedUser]:
    def dependency(current: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
        if current.user.role_id != required_role.database_id:
            raise _forbidden("You do not have permission to perform this action.")
        return current

    return dependency

def require_any_role(allowed_roles: Iterable[UserRoleEnum]) -> Callable[..., AuthenticatedUser]:
    allowed_role_ids = {
        role.database_id
        for role in allowed_roles
    }

    def dependency(current: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
        if current.user.role_id not in allowed_role_ids:
            raise _forbidden("Role mismatch.")
        return current

    return dependency

def _validate_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()

    try:
        jwk_client = PyJWKClient(settings.entra_jwks_url)
        signing_key = jwk_client.get_signing_key_from_jwt(token)

        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=settings.entra_api_audience,
            issuer=settings.entra_issuer,
            options={"require": ["exp", "iss", "aud"]}
        )
    except PyJWTError as exc:
        raise _unauthorized("Invalid access token.") from exc

    scopes = _extract_scopes(claims)
    if settings.entra_required_scope not in scopes:
        # Internal Detail: Misconfigured API scope.
        raise _forbidden("You do not have permission to perform this action. Please sign in again. (f679b5)")

    return claims

def _sync_user_from_entra_claims(db: Session, claims: dict[str, Any]) -> Users:
    provider_subject = _get_stable_entra_user_id(claims)
    email = _get_email_from_claims(claims)

    # Step 1: Check for existing Microsoft identities for the provider_subject (Entra ID) in claims
    identity = db.scalar(
        select(UserIdentities).where(
            UserIdentities.provider == PROVIDER_NAME,
            UserIdentities.provider_subject == provider_subject
        )
    )

    # Step 2: If an existing Microsoft identity was found with that provider_subject:
    # - Fetch the ELA Pro user associated to that identity
    # - Deny the request if the user account is inactive
    # - Return the local user if they are active
    if identity:
        user = identity.user
        if not user.is_active:
            # TODO: Log inactive user login attempt?
            raise _forbidden("User account is disabled, please contact an administrator")
        return user

    # Step 3: If no matching Microsoft identity was found, search for a local ELA Pro user with a matching email
    user = db.scalar(select(Users).where(Users.email == email))

    # Step 4: If a user row was found with matching email, create and link a Microsoft identity for that account, but guard against duplicates. Then return that user
    if user:
        existing_identity = db.scalar(
            select(UserIdentities).where(
                UserIdentities.user_id == user.id,
                UserIdentities.provider == PROVIDER_NAME
            )
        )

        if existing_identity:
            # Internal Detail: Microsoft identity already linked to user, but failed to find identity by provider_subject
            raise _forbidden("Unable to link this account. Please contact an administrator. (c4976e)")

        db.add(
            UserIdentities(
                user_id=user.id,
                provider=PROVIDER_NAME,
                provider_subject=provider_subject,
                password_hash=None
            )
        )
        db.commit()
        db.refresh(user)

        if not user.is_active:
            # TODO: Log inactive user login attempt?
            raise _forbidden("User account is disabled, please contact an administrator")

        return user

    # Step 5: If no user row was found with matching email, assume this is a newly registered Student user. Create and link a local user row + identity and return the user
    student_role = db.scalar(select(UserRoles).where(UserRoles.name == "Student"))
    if not student_role:
        # Internal Detail: Misconfigured Student role in database
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to create your account. Please contact support. (f33e30)"
        )

    first_name, last_name = _get_required_name_parts_from_claims(claims)
    
    user = Users(
        email=email,
        first_name=first_name,
        last_name=last_name,
        role_id=student_role.id
    )
    db.add(user)
    db.flush()

    # The account row is written before anyone is signed in, so it is logged with no user. From here on (their Free
    # subscription), changes are logged as made by the new Student.
    set_audit_user(db, user.id)

    db.add(
        UserIdentities(
            user_id=user.id,
            provider=PROVIDER_NAME,
            provider_subject=provider_subject,
            password_hash=None
        )
    )

    create_free_subscription(
        db,
        user_id=user.id,
        start_date=datetime.now(timezone.utc)
    )

    db.commit()
    db.refresh(user)

    return user

def _extract_scopes(claims: dict[str, Any]) -> set[str]:
    scope_string = claims.get("scp", "")
    if not isinstance(scope_string, str):
        return set()
    return set(scope_string.split())

def _get_stable_entra_user_id(claims: dict[str, Any]) -> str:
    user_id = claims.get("oid") or claims.get("sub")
    if not user_id:
        # Internal Detail: provider_subject not found in JWT token
        raise _unauthorized("Unable to verify your account. Please sign in again. (194ebc)")
    return str(user_id)

def _get_email_from_claims(claims: dict[str, Any]) -> str:
    raw_email = claims.get("email")
    if not isinstance(raw_email, str) or not raw_email.strip():
        # Internal Detail: email/username not found in JWT token
        raise _unauthorized("Unable to verify your account. Please sign in again. (d8022e)")

    try:
        return email_adapter.validate_python(raw_email.strip()).lower()
    except ValidationError as exc:
        # Internal Detail: Valid email not found in JWT token email claim
        raise _unauthorized("Unable to verify your account. Please sign in again. (60bd59)") from exc

def _get_required_name_parts_from_claims(claims: dict[str, Any]) -> tuple[str, str]:
    first_name = claims.get("given_name")
    last_name = claims.get("family_name") or claims.get("surname")
    if not isinstance(first_name, str) or not first_name.strip():
        # Internal Detail: Given Name / First Name not found in JWT token
        raise _unauthorized("Your Microsoft account profile is missing required information. Please contact an administrator. (5d199f)")
    if not isinstance(last_name, str) or not last_name.strip():
        # Internal Detail: Last Name / Family Name / Surname not found in JWT token
        raise _unauthorized("Your Microsoft account profile is missing required information. Please contact an administrator. (8b62c2)")
    return first_name.strip(), last_name.strip()