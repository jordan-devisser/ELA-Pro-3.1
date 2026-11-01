"""
Local-development FastAPI launcher.

This module must never be used in a deployed environment. It replaces only
get_current_user. Existing role dependencies, routes, services, workers, and
database access continue to run unchanged.
"""

import json
import os
from typing import Any

from sqlalchemy.engine import make_url


def _required_environment(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"{name} is required by the local API launcher")
    return value


if os.environ.get("ENVIRONMENT") != "local":
    raise RuntimeError(
        "Refusing to enable local authentication unless ENVIRONMENT=local"
    )

if os.environ.get("LOCAL_AUTH_ENABLED", "").lower() != "true":
    raise RuntimeError(
        "Refusing to enable local authentication unless "
        "LOCAL_AUTH_ENABLED=true"
    )

database_url = make_url(_required_environment("DATABASE_URL"))

# This is a fail-closed check against accidentally pointing the local launcher
# at an Azure/production database.
if database_url.host != "db":
    raise RuntimeError(
        "The local API may only connect to the Docker Compose service named 'db'"
    )

try:
    token_to_email: Any = json.loads(
        _required_environment("LOCAL_AUTH_USERS")
    )
except json.JSONDecodeError as exc:
    raise RuntimeError("LOCAL_AUTH_USERS must be valid JSON") from exc

if (
    not isinstance(token_to_email, dict)
    or not token_to_email
    or not all(
        isinstance(token, str) and isinstance(email, str)
        for token, email in token_to_email.items()
    )
):
    raise RuntimeError(
        "LOCAL_AUTH_USERS must be a non-empty JSON object of token/email pairs"
    )


# Import the application only after all local-safety checks pass.
from fastapi import Depends, HTTPException, status  # noqa: E402
from fastapi.security import HTTPAuthorizationCredentials  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.auth import (  # noqa: E402
    AuthenticatedUser,
    bearer_scheme,
    get_current_user,
)
from app.db.session import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.tables import Users  # noqa: E402


def _unauthorized(message: str = "Invalid local development token"):
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=message,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_local_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> AuthenticatedUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized("A local development bearer token is required")

    email = token_to_email.get(credentials.credentials)

    if email is None:
        raise _unauthorized()

    user = db.scalar(
        select(Users).where(Users.email == email)
    )

    if user is None:
        raise _unauthorized(
            f"The seeded local user {email!r} does not exist"
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is disabled, please contact an administrator",
        )

    return AuthenticatedUser(
        user=user,
        claims={
            "sub": f"local:{user.id}",
            "email": user.email,
            "authentication_mode": "local-development",
        },
    )


# This override also applies inside require_role(...) dependencies.
app.dependency_overrides[get_current_user] = get_local_current_user

app.title = f"{app.title} — LOCAL AUTHENTICATION"
app.state.local_authentication = True

print(
    "WARNING: LOCAL AUTHENTICATION IS ACTIVE. "
    "This application must remain bound to loopback."
)