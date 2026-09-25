"""
The most important function in this file is validate_access_token() which accepts Entra JWT tokens from the frontend and validates them.

API routes will use Depends(get_current_token_claims) to unpack JWT tokens from HTTP Requests into Python Dictionary objects that can then be trusted and read.

Under the hood, this file validates those tokens before returning their claims. Each token consists of three parts: header.payload.signature. Header contains some metadata
about the token, as well as the id of the private key that Microsoft used to sign the token. The payload contains the token's claims about its issuer, API scope and the
preferred username (email address) of the user it purports to authenticate. And then the signature is verified with the public key indicated by the id in the header.

Tokens have an expiry, but they cannot be revoked. And an unencrypted token would allow someone to use our platform as an authenticated user. TLS means that these tokens
will be encrypted over HTTPS, but tokens may still be exposed in other ways (like accidentally logging them, or malware extracting them from the browser). As such, it's
important that these tokens only ever have a short expiry.

Because Microsoft has signed the entire token, any changes to its internal claims would cause the signature verification to fail. If a token is found to have a valid
signature, matches our Entra tenant issuer, targets the correct API with the correct scope, and is within its expiry time, the oid (Entra ID) can be trusted. Apart from
checking the API scope, all of this critical work is being done by the PyJWT library during jwt.decode().
"""

from typing import Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from jwt.exceptions import PyJWTError

from app.core.settings import get_settings

bearer_scheme = HTTPBearer(auto_error=False)

def unauthorized(message: str = "Not authenticated") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=message,
        headers={"WWW-Authenticate": "Bearer"}
    )

def forbidden(message: str = "Forbidden") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=message
    )

def extract_scopes(claims: dict[str, Any]) -> set[str]:
    scope_string = claims.get("scp", "")
    if not isinstance(scope_string, str):
        return set()
    return set(scope_string.split())

def validate_access_token(token: str) -> dict[str, Any]:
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
        raise unauthorized("Invalid access token") from exc

    scopes = extract_scopes(claims)
    if settings.entra_required_scope not in scopes:
        raise forbidden("Access token is missing the required API scope")

    return claims

def get_stable_entra_user_id(claims: dict[str, Any]) -> str:
    user_id = claims.get("oid")
    if not user_id:
        raise unauthorized("Access token does not contain a valid user identifier")
    return str(user_id)

def get_email_from_claims(claims: dict[str, Any]) -> str:
    email = claims.get("email") or claims.get("preferred_username") or claims.get("upn")
    if not isinstance(email, str) or not email.strip():
        raise unauthorized("Access token does not contain an email/username")
    return email.strip().lower()

def get_current_token_claims(
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme)
) -> dict[str, Any]:
    if credentials is None:
        raise unauthorized()

    return validate_access_token(credentials.credentials)