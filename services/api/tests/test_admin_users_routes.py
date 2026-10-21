from types import SimpleNamespace as NS
from unittest.mock import MagicMock, Mock

import pytest
from fastapi import HTTPException, status
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.api.routes.admin_users as routes
import app.main as main
from app.core.auth import get_current_user
from app.db.session import get_db
from app.schemas.admin_users import PreregisterUserRequest


BASE_URL = "/api/v1/admin/users"


@pytest.fixture
def api(monkeypatch):
    db = MagicMock(spec=Session)

    current = Mock()
    current.user = NS(id=99)
    current.to_response.return_value = NS(role="admin")

    original_overrides = main.app.dependency_overrides.copy()
    main.app.dependency_overrides.clear()
    main.app.dependency_overrides[get_db] = lambda: db
    main.app.dependency_overrides[get_current_user] = lambda: current

    # Prevent background workers from starting in TestClient.
    monkeypatch.setattr(main.settings, "environment", "test")

    try:
        with TestClient(main.app) as client:
            yield NS(client=client, db=db, current=current)
    finally:
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(original_overrides)


@pytest.mark.parametrize(
    ("role", "role_id"),
    [
        ("teacher", 2),
        ("admin", 3),
    ],
)
def test_preregister_endpoint_returns_created_user(
    api,
    monkeypatch,
    role,
    role_id,
):
    created_user = NS(
        id=123,
        email=f"{role}@example.com",
        first_name="Ada",
        last_name="Lovelace",
        role_id=role_id,
        is_active=True,
    )
    service = Mock(return_value=created_user)
    monkeypatch.setattr(routes, "preregister_user", service)

    payload = {
        "email": f"{role}@example.com",
        "first_name": "  Ada  ",
        "last_name": "  Lovelace  ",
        "role": role,
    }

    response = api.client.post(BASE_URL, json=payload)

    assert response.status_code == status.HTTP_201_CREATED
    assert response.json() == {
        "id": 123,
        "email": f"{role}@example.com",
        "first_name": "Ada",
        "last_name": "Lovelace",
        "role_id": role_id,
        "role": role,
        "is_active": True,
        "entra_identity_linked": False,
    }

    service.assert_called_once()
    arguments = service.call_args.kwargs

    assert arguments["db"] is api.db
    assert arguments["created_by_user_id"] == 99

    request = arguments["request"]
    assert isinstance(request, PreregisterUserRequest)
    assert request.first_name == "Ada"
    assert request.last_name == "Lovelace"
    assert request.role.value == role


@pytest.mark.parametrize("actual_role", ["student", "teacher"])
def test_preregister_endpoint_requires_admin_role(
    api,
    monkeypatch,
    actual_role,
):
    service = Mock()
    monkeypatch.setattr(routes, "preregister_user", service)
    api.current.to_response.return_value = NS(role=actual_role)

    response = api.client.post(
        BASE_URL,
        json={
            "email": "teacher@example.com",
            "first_name": "Ada",
            "last_name": "Lovelace",
            "role": "teacher",
        },
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert response.json() == {
        "detail": "Role mismatch, requires role: admin."
    }
    service.assert_not_called()


def test_preregister_endpoint_requires_authentication(
    api,
    monkeypatch,
):
    service = Mock()
    monkeypatch.setattr(routes, "preregister_user", service)

    # Removing this override restores the real bearer-token dependency.
    main.app.dependency_overrides.pop(get_current_user)

    response = api.client.post(
        BASE_URL,
        json={
            "email": "teacher@example.com",
            "first_name": "Ada",
            "last_name": "Lovelace",
            "role": "teacher",
        },
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED
    assert response.headers["www-authenticate"] == "Bearer"
    service.assert_not_called()


@pytest.mark.parametrize(
    "payload",
    [
        {
            "email": "teacher@example.com",
            "first_name": "Ada",
            "last_name": "Lovelace",
            "role": "student",
        },
        {
            "email": "not-an-email",
            "first_name": "Ada",
            "last_name": "Lovelace",
            "role": "teacher",
        },
        {
            "email": "teacher@example.com",
            "first_name": "   ",
            "last_name": "Lovelace",
            "role": "teacher",
        },
        {
            "email": "teacher@example.com",
            "first_name": "Ada",
            "last_name": "x" * 51,
            "role": "admin",
        },
        {
            "email": "teacher@example.com",
            "first_name": "Ada",
            "role": "teacher",
        },
    ],
)
def test_invalid_request_never_calls_service(
    api,
    monkeypatch,
    payload,
):
    service = Mock()
    monkeypatch.setattr(routes, "preregister_user", service)

    response = api.client.post(BASE_URL, json=payload)

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
    service.assert_not_called()


def test_preregister_endpoint_preserves_service_http_error(
    api,
    monkeypatch,
):
    service = Mock(
        side_effect=HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email already exists",
        )
    )
    monkeypatch.setattr(routes, "preregister_user", service)

    response = api.client.post(
        BASE_URL,
        json={
            "email": "teacher@example.com",
            "first_name": "Ada",
            "last_name": "Lovelace",
            "role": "teacher",
        },
    )

    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.json() == {
        "detail": "A user with this email already exists"
    }