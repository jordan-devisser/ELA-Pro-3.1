import pytest
from fastapi import HTTPException, status

from app.core.auth import (
    _extract_scopes,
    _get_email_from_claims,
    _get_required_name_parts_from_claims,
    _get_stable_entra_user_id
)

def test_extract_scopes_from_space_separated_scp():
    assert _extract_scopes({"scp": "openid profile access-as-user"}) == {
        "openid",
        "profile",
        "access-as-user"
    }

def test_extract_scopes_returns_empty_set_when_missing():
    assert _extract_scopes({}) == set()

def test_extract_scopes_returns_empty_set_when_scp_is_not_string():
    assert _extract_scopes({"scp": ["access_as_user"]}) == set()

def test_get_stable_entra_user_id_prefers_oid():
    claims = {"oid": "oid-value", "sub": "sub-value"}

    assert _get_stable_entra_user_id(claims) == "oid-value"

def test_get_stable_entra_user_id_falls_back_to_sub():
    claims = {"sub": "sub-value"}

    assert _get_stable_entra_user_id(claims) == "sub-value"

def test_get_stable_entra_user_id_rejects_missing_identifier():
    with pytest.raises(HTTPException) as exc_info:
        _get_stable_entra_user_id({})

    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED

def test_get_email_from_claims_normalises_email():
    claims = {"email": "   STUDENT@EXAMPLE.COM   "}

    assert _get_email_from_claims(claims) == "student@example.com"

@pytest.mark.parametrize(
    "claims",
    [
        {},
        {"email": ""},
        {"email": "    "},
        {"email": None},
        {"email": "not-an-email"},
        {"email": "malformed-email @ address.com"}
    ]
)
def test_get_email_from_claims_rejects_invalid_email(claims):
    with pytest.raises(HTTPException) as exc_info:
        _get_email_from_claims(claims)

    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED

def test_get_required_name_parts_accepts_family_name():
    claims = {
        "given_name": "  Foo  ",
        "family_name": "  Bar  "
    }

    assert _get_required_name_parts_from_claims(claims) == ("Foo", "Bar")

def test_get_required_name_parts_accepts_surname_fallback():
    claims = {
        "given_name": "  Foo  ",
        "surname": "  Bar  "
    }

    assert _get_required_name_parts_from_claims(claims) == ("Foo", "Bar")

@pytest.mark.parametrize(
    "claims",
    [
        {"family_name": "Bar"},
        {"given_name": "", "family_name": "Bar"},
        {"given_name": "   ", "family_name": "Bar"}
    ]
)
def test_get_required_name_parts_rejects_missing_first_name(claims):
    with pytest.raises(HTTPException) as exc_info:
        _get_required_name_parts_from_claims(claims)

    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED

@pytest.mark.parametrize(
    "claims",
    [
        {"given_name": "Foo"},
        {"given_name": "Foo", "family_name": ""},
        {"given_name": "Foo", "family_name": "   "},
        {"given_name": "Foo", "surname": ""}
    ]
)
def test_get_required_name_parts_rejects_missing_last_name(claims):
    with pytest.raises(HTTPException) as exc_info:
        _get_required_name_parts_from_claims(claims)

    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED