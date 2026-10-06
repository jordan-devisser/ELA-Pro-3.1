from types import SimpleNamespace

import pytest
from fastapi import HTTPException, status

from app.core.auth import AuthenticatedUser

# Make a mock User object that mirrors the SQLA ORM object
def make_user(role_name):
    role = SimpleNamespace(name=role_name) if role_name is not None else None

    return SimpleNamespace(
        id=42,
        email="student@example.com",
        first_name="Foo",
        last_name="Bar",
        role_id=1,
        role=role,
        is_active=True
    )

@pytest.mark.parametrize(
    ("role_name", "expected_slug"),
    [
        ("Student", "student"),
        ("Teacher", "teacher"),
        ("Administrator", "admin")
    ]
)
def test_to_response_maps_known_roles(role_name, expected_slug):
    authenticated = AuthenticatedUser(user=make_user(role_name), claims={"oid": "entra_user_id"})

    response = authenticated.to_response()

    assert response.id == 42
    assert response.email == "student@example.com"
    assert response.first_name == "Foo"
    assert response.last_name == "Bar"
    assert response.role_id == 1
    assert response.role == expected_slug
    assert response.is_active is True

def test_to_response_does_not_expose_claims_or_identity_details():
    authenticated = AuthenticatedUser(user=make_user("Student"), claims={"secret": "do-not-return"})

    response = authenticated.to_response()

    assert set(response.model_dump().keys()) == {
        "id",
        "email",
        "first_name",
        "last_name",
        "role_id",
        "role",
        "is_active"
    }

def test_to_response_rejects_missing_role():
    authenticated = AuthenticatedUser(user=make_user(None), claims={})

    with pytest.raises(HTTPException) as exc_info:
        authenticated.to_response()

    assert exc_info.value.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR

def test_to_response_rejects_unknown_role():
    authenticated = AuthenticatedUser(user=make_user("SuperUser"), claims={})

    with pytest.raises(HTTPException) as exc_info:
        authenticated.to_response()

    assert exc_info.value.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR