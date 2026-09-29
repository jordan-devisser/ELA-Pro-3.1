from types import SimpleNamespace

import pytest
from fastapi import HTTPException, status
from jwt.exceptions import InvalidTokenError

import app.core.auth as auth

@pytest.fixture
def token_settings():
    return SimpleNamespace(
        entra_jwks_url="https://login.microsoftonline.com/test/discovery/v2.0/keys",
        entra_api_audience="api://test-api",
        entra_issuer="https://login.microsoftonline.com/test/v2.0",
        entra_required_scope="access_as_user"
    )

@pytest.fixture
def jwt_mocks(mocker, token_settings):
    mocker.patch("app.core.auth.get_settings", return_value=token_settings)

    jwk_client_cls = mocker.patch("app.core.auth.PyJWKClient")
    jwk_client = jwk_client_cls.return_value
    jwk_client.get_signing_key_from_jwt.return_value = SimpleNamespace(key="public-key")

    decode = mocker.patch("app.core.auth.jwt.decode")

    return jwk_client_cls, jwk_client, decode

def test_validate_access_token_returns_claims_for_valid_token(jwt_mocks, token_settings):
    jwk_client_cls, jwk_client, decode = jwt_mocks
    claims = {
        "exp": 999999999,
        "iss": token_settings.entra_issuer,
        "aud": token_settings.entra_api_audience,
        "scp": "openid access_as_user",
        "oid": "entra-user-id",
        "email": "student@example.com"
    }
    decode.return_value = claims

    result = auth._validate_access_token("raw.jwt.token")

    assert result == claims
    jwk_client_cls.assert_called_once_within(token_settings.entra_jwks_url)
    jwk_client.get_signing_key_from_jwt.assert_called_once_with("raw.jwt.token")
    decode.assert_called_once_with(
        "raw.jwt.token",
        "public-key",
        algorithms=["RS256"],
        audience=token_settings.entra_api_audience,
        issuer=token_settings.entra_issuer,
        options={"require": ["exp", "iss", "aud"]}
    )

def test_validate_access_token_rejects_decode_failure(jwt_mocks):
    unused_a, unused_b, decode = jwt_mocks
    decode.side_effect = InvalidTokenError("bad token")

    with pytest.raises(HTTPException) as exc_info:
        auth._validate_access_token("raw.jwt.token")

    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
    assert exc_info.value.headers == {"WWW-Authenticate": "Bearer"}

def test_validate_access_token_rejects_signing_key_failure(jwt_mocks):
    unused_a, jwk_client, unused_c = jwt_mocks
    jwk_client.get_signing_key_from_jwt.side_effect = InvalidTokenError("missing key")

    with pytest.raises(HTTPException) as exc_info:
        auth._validate_access_token("raw.jwt.token")

    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED

def test_validate_access_token_rejects_missing_required_scope(jwt_mocks):
    unused_a, unused_b, decode = jwt_mocks
    decode.return_value = {
        "exp": 999999999,
        "iss": "https://login.microsoftonline.com/test/v2.0",
        "aud": "api://test-api",
        "scp": "openid profile"
    }

    with pytest.raises(HTTPException) as exc_info:
        auth._validate_access_token("raw.jwt.token")

    assert exc_info.value.status_code == status.HTTP_403_FORBIDDEN