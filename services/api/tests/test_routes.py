import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.core.auth import get_current_user
from app.db.session import get_db
from app.main import app
from app.schemas.me import CurrentUserResponse

class FakeAuthenticatedUser:
    def to_response(self):
        return CurrentUserResponse(
            id=42,
            email="student@example.com",
            first_name="Foo",
            last_name="Bar",
            role_id=1,
            role="student",
            is_active=True
        )

class HealthyDb:
    def execute(self, _statement):
        return None

class FailingDb:
    def execute(self, _statement):
        raise SQLAlchemyError("database unavailable")

@pytest.fixture(autouse=True)
def clear_dependency_overrides():
    # Before each test, clear overrides
    app.dependency_overrides.clear()

    # Wait for test to complete
    yield

    # After each test, clear overrides
    app.dependency_overrides.clear()

@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client

def override_current_user():
    return FakeAuthenticatedUser()

def test_health_returns_ok(client):
    response = client.get("/api/v1/health")

    assert response.status_code == 200

def test_ready_returns_ok_when_database_responds(client):
    app.dependency_overrides[get_db] = lambda: HealthyDb()

    response = client.get("/api/v1/health/ready")

    assert response.status_code == 200

def test_ready_returns_503_when_database_unreachable(client):
    app.dependency_overrides[get_db] = lambda: FailingDb()

    response = client.get("/api/v1/health/ready")

    assert response.status_code == 503

def test_me_returns_current_user(client):
    app.dependency_overrides[get_current_user] = override_current_user

    response = client.get("/api/v1/me")

    assert response.status_code == 200
    assert response.json() == {
        "id": 42,
        "email": "student@example.com",
        "first_name": "Foo",
        "last_name": "Bar",
        "role_id": 1,
        "role": "student",
        "is_active": True
    }

def test_sync_profile_returns_current_user(client):
    app.dependency_overrides[get_current_user] = override_current_user

    response = client.post("/api/v1/auth/sync-profile")

    assert response.status_code == 200
    assert response.json() == {
        "id": 42,
        "email": "student@example.com",
        "first_name": "Foo",
        "last_name": "Bar",
        "role_id": 1,
        "role": "student",
        "is_active": True
    }

def test_logout_returns_ok(client):
    response = client.post("/api/v1/auth/logout")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}