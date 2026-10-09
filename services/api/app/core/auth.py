"""
The most important internal function in this file is _validate_access_token() which accepts Entra JWT tokens from the frontend and validates them.

The next most important internal function in this file is _sync_user_from_entra_claims(), which is responsible for linking Entra identities with user rows from our database.

API routes will use Depends(get_current_user) to unpack JWT tokens from HTTP Requests into Python Dictionary objects that can then be trusted and read:

- These `AuthenticatedUser` objects store both the ELA Pro user data (an SQLA ORM object) as `user`, and the token claims (from Entra) as a dict[str, Any] called `claims`
- API routes can operate on `AuthenticatedUser` objects, but will need to call `AuthenticatedUser.to_response()` in order to prepare a frontend-safe `CurrentUserResponse` object

Under the hood, this file validates those tokens before returning their local user row and claims. Each token consists of three parts: header.payload.signature. Header contains some metadata
about the token, as well as the id of the private key that Microsoft used to sign the token. The payload contains the token's claims about its issuer, API scope and the
preferred username (email address) of the user it purports to authenticate. And then the signature is verified with the public key indicated by the id in the header.

Tokens have an expiry, but they cannot be revoked. And an unencrypted token would allow someone to use our platform as an authenticated user. TLS means that these tokens
will be encrypted over HTTPS, but tokens may still be exposed in other ways (like accidentally logging them, or malware extracting them from the browser). As such, it's
important that these tokens only ever have a short expiry.

Because Microsoft has signed the entire token, any changes to its internal claims would cause the signature verification to fail. If a token is found to have a valid
signature, matches our Entra tenant issuer, targets the correct API with the correct scope, and is within its expiry time, the oid (Entra ID) can be trusted. Apart from
checking the API scope, all of this critical work is being done by the PyJWT library during jwt.decode().

---

The methods require_role() and require_any_role() allow endpoints to define RBAC, providing a single mandatory role in the first case and any role from a list of acceptable
roles in the second. These can be used in the pattern: current: AuthenticatedUser = Depends(require_role("student")) to, for example, gate a certain endpoint as only being
available to student users.

These RBAC methods use Depends(get_current_user) to validate JWT token claims and turn them into an AuthenticatedUser containing the SQLAlchemy ORM object for that user from
the database. This means that these authorization methods cannot be called inappropriately in a way that would circumvent authentication.

"""

from typing import Any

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
from app.db.session import get_db
from app.models.tables import Users, UserIdentities, UserRoles
from app.schemas.me import CurrentUserResponse

PROVIDER_NAME = "microsoft"
ROLE_SLUGS = {
    "Student": "student",
    "Teacher": "teacher",
    "Administrator": "admin"
}

bearer_scheme = HTTPBearer(auto_error=False)
email_adapter = TypeAdapter(EmailStr)

class AuthenticatedUser:
    def __init__(self, user: Users, claims: dict[str, Any]):
        self.user = user
        self.claims = claims

    def to_response(self) -> CurrentUserResponse:
        if self.user.role is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Fatal - No role configured for user"
            )

        role_slug = ROLE_SLUGS.get(self.user.role.name)
        if role_slug is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Fatal - Unknown role configured for user"
            )

        return CurrentUserResponse(
            id=self.user.id,
            email=self.user.email,
            first_name=self.user.first_name,
            last_name=self.user.last_name,
            role_id=self.user.role_id,
            role=role_slug,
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

def require_role(required_role: str) -> Callable[..., AuthenticatedUser]:
    def dependency(current: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
        if current.to_response().role != required_role:
            raise _forbidden("Role mismatch, requires role: " + str(current.to_response().role) + ".")
        return current

    return dependency

def require_any_role(allowed_roles: Iterable[str]) -> Callable[..., AuthenticatedUser]:
    allowed = set(allowed_roles)

    def dependency(current: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
        if current.to_response().role not in allowed:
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
        # TODO: Log the precise cause of this token being rejected, but never share this with the client
        raise _unauthorized("Invalid access token") from exc

    scopes = _extract_scopes(claims)
    if settings.entra_required_scope not in scopes:
        # TODO: Log misconfigured API scope.
        raise _forbidden("Access token is missing the required API scope")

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
            # TODO: Log Microsoft identity clash on email, but failed to find identity by provider_subject
            raise _forbidden("A Microsoft identity is already linked to this ELA Pro user")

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
        # TODO: Log misconfigured Roles in DB
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Fatal - Student role is not configured"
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

    return user

def _extract_scopes(claims: dict[str, Any]) -> set[str]:
    scope_string = claims.get("scp", "")
    if not isinstance(scope_string, str):
        return set()
    return set(scope_string.split())

def _get_stable_entra_user_id(claims: dict[str, Any]) -> str:
    user_id = claims.get("oid") or claims.get("sub")
    if not user_id:
        # TODO: Log provider_subject not found in JWT token?
        raise _unauthorized("Access token does not contain a valid user identifier")
    return str(user_id)

def _get_email_from_claims(claims: dict[str, Any]) -> str:
    raw_email = claims.get("email")
    if not isinstance(raw_email, str) or not raw_email.strip():
        # TODO: Log email/username not found in JWT token?
        raise _unauthorized("Access token does not contain an email/username")

    try:
        return email_adapter.validate_python(raw_email.strip()).lower()
    except ValidationError as exc:
        # TODO: Log valid email not found in JWT token email claim?
        raise _unauthorized("Access token does not contain a valid email address") from exc

def _get_required_name_parts_from_claims(claims: dict[str, Any]) -> tuple[str, str]:
    first_name = claims.get("given_name")
    last_name = claims.get("family_name") or claims.get("surname")
    if not isinstance(first_name, str) or not first_name.strip():
        # TODO: Log given name / first name not found in JWT token?
        raise _unauthorized("Access token does not contain a given name")
    if not isinstance(last_name, str) or not last_name.strip():
        # TODO: Log last name / family name / surname not found in JWT token?
        raise _unauthorized("Access token does not contain a family name")
    return first_name.strip(), last_name.strip()