from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app.core.auth import require_any_role, require_role


@pytest.mark.parametrize("required, actual, allowed", [
    ("student", "student", True),
    ("teacher", "teacher", True),
    ("student", "teacher", False),
    ("student", "admin", False),
])
def test_require_role(required, actual, allowed):
    current = Mock()
    current.to_response.return_value = SimpleNamespace(role=actual)
    dependency = require_role(required)

    if allowed:
        assert dependency(current=current) is current
    else:
        with pytest.raises(HTTPException) as exc:
            dependency(current=current)
        assert exc.value.status_code == 403


@pytest.mark.parametrize("roles, actual, allowed", [
    (["student", "teacher"], "student", True),
    (["student", "teacher"], "teacher", True),
    (["student", "teacher"], "admin", False),
    ([], "student", False),
])
def test_require_any_role(roles, actual, allowed):
    current = Mock()
    current.to_response.return_value = SimpleNamespace(role=actual)
    dependency = require_any_role(iter(roles))

    if allowed:
        # Calling twice also checks that an iterator isn't consumed per request.
        assert dependency(current=current) is current
        assert dependency(current=current) is current
    else:
        with pytest.raises(HTTPException) as exc:
            dependency(current=current)
        assert exc.value.status_code == 403