from types import SimpleNamespace

import pytest
from fastapi import HTTPException, status

from app.core.auth import AuthenticatedUser
from app.schemas.me import UserRoleEnum


def make_user(role_id: int, role_name: str | None = None):
    role = (
        SimpleNamespace(name=role_name)
        if role_name is not None
        else None
    )
    return SimpleNamespace(
        id=42,
        email="student@example.com",
        first_name="Foo",
        last_name="Bar",
        role_id=role_id,
        role=role,
        is_active=True,
    )


@pytest.mark.parametrize("role", list(UserRoleEnum))
def test_to_response_maps_known_role_ids(role):
    authenticated = AuthenticatedUser(
        user=make_user(role.database_id),
        claims={"oid": "entra_user_id"},
    )

    response = authenticated.to_response()

    assert response.id == 42
    assert response.email == "student@example.com"
    assert response.first_name == "Foo"
    assert response.last_name == "Bar"
    assert response.role_id == role.database_id
    assert response.role is role
    assert response.is_active is True


def test_to_response_uses_role_id_not_mutable_role_name():
    authenticated = AuthenticatedUser(
        user=make_user(
            UserRoleEnum.ADMIN.database_id,
            role_name="Sys Admin",
        ),
        claims={},
    )

    assert authenticated.to_response().role is UserRoleEnum.ADMIN


def test_to_response_does_not_require_loaded_role_relationship():
    authenticated = AuthenticatedUser(
        user=make_user(UserRoleEnum.STUDENT.database_id),
        claims={},
    )

    assert authenticated.to_response().role is UserRoleEnum.STUDENT


def test_to_response_does_not_expose_claims_or_identity_details():
    authenticated = AuthenticatedUser(
        user=make_user(UserRoleEnum.STUDENT.database_id),
        claims={"secret": "do-not-return"},
    )

    response = authenticated.to_response()

    assert set(response.model_dump().keys()) == {
        "id",
        "email",
        "first_name",
        "last_name",
        "role_id",
        "role",
        "is_active",
    }
    assert response.model_dump(mode="json")["role"] == "student"


def test_to_response_rejects_unknown_role_id():
    authenticated = AuthenticatedUser(
        user=make_user(999),
        claims={},
    )

    with pytest.raises(HTTPException) as exc_info:
        authenticated.to_response()

    assert exc_info.value.status_code == (
        status.HTTP_500_INTERNAL_SERVER_ERROR
    )
    assert exc_info.value.detail == (
        "Fatal - unknown role configured for user"
    )
    assert isinstance(exc_info.value.__cause__, ValueError)
