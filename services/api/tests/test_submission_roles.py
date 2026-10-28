from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.core.auth import require_any_role, require_role
from app.schemas.me import UserRoleEnum


@pytest.mark.parametrize(
    ("required", "actual", "allowed"),
    [
        (UserRoleEnum.STUDENT, UserRoleEnum.STUDENT, True),
        (UserRoleEnum.TEACHER, UserRoleEnum.TEACHER, True),
        (UserRoleEnum.STUDENT, UserRoleEnum.TEACHER, False),
        (UserRoleEnum.STUDENT, UserRoleEnum.ADMIN, False),
    ],
)
def test_require_role(required, actual, allowed):
    current = SimpleNamespace(
        user=SimpleNamespace(role_id=actual.database_id)
    )
    dependency = require_role(required)

    if allowed:
        assert dependency(current=current) is current
    else:
        with pytest.raises(HTTPException) as exc:
            dependency(current=current)
        assert exc.value.status_code == 403
        assert exc.value.detail == (
            "Role mismatch, requires role: "
            + required.value
        )


@pytest.mark.parametrize(
    ("roles", "actual", "allowed"),
    [
        (
            [UserRoleEnum.STUDENT, UserRoleEnum.TEACHER],
            UserRoleEnum.STUDENT,
            True,
        ),
        (
            [UserRoleEnum.STUDENT, UserRoleEnum.TEACHER],
            UserRoleEnum.TEACHER,
            True,
        ),
        (
            [UserRoleEnum.STUDENT, UserRoleEnum.TEACHER],
            UserRoleEnum.ADMIN,
            False,
        ),
        ([], UserRoleEnum.STUDENT, False),
    ],
)
def test_require_any_role(roles, actual, allowed):
    current = SimpleNamespace(
        user=SimpleNamespace(role_id=actual.database_id)
    )
    dependency = require_any_role(iter(roles))

    if allowed:
        # Calling twice proves the iterator is not consumed per request.
        assert dependency(current=current) is current
        assert dependency(current=current) is current
    else:
        with pytest.raises(HTTPException) as exc:
            dependency(current=current)
        assert exc.value.status_code == 403
        assert exc.value.detail == "Role mismatch."
