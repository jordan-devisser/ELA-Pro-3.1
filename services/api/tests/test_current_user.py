from types import SimpleNamespace

import pytest
from fastapi import HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials

import app.core.auth as auth

def test_get_current_user_rejects_missing_credentials():
    with pytest.raises(HTTPException) as exc_info:
        auth.get_current_user(credentials=None, db=object())

    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
    assert exc_info.value.headers == {"WWW-Authenticate": "Bearer"}

def test_get_current_user_validates_token_and_syncs_user(mocker):
    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer",
        credentials="raw.jwt.token"
    )
    claims = {"oid": "entra-user-id", "email": "student@example.com"}
    user = SimpleNamespace(id=42)
    db = object()

    validate = mocker.patch("app.core.auth._validate_access_token", return_value=claims)
    sync = mocker.patch("app.core.auth._sync_user_from_entra_claims", return_value=user)
    audit = mocker.patch("app.core.auth.set_audit_user")

    result = auth.get_current_user(credentials=credentials, db=db)

    validate.assert_called_once_with("raw.jwt.token")
    sync.assert_called_once_with(db, claims)
    audit.assert_called_once_with(db, 42)
    assert isinstance(result, auth.AuthenticatedUser)
    assert result.user is user
    assert result.claims == claims