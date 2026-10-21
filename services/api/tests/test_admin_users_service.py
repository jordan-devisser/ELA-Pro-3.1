from types import SimpleNamespace as NS

import pytest
from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError

from app.models.tables import Users
from app.schemas.admin_users import PreregisterUserRequest
from app.services.admin_users import preregister_user


class FakeDb:
    """Minimal Session replacement for preregister_user unit tests."""

    def __init__(self, scalar_results, *, commit_error=None):
        self.scalar_results = list(scalar_results)
        self.commit_error = commit_error

        self.scalar_statements = []
        self.executed = []
        self.added = []
        self.refreshed = []

        self.commits = 0
        self.rollbacks = 0

    def scalar(self, statement):
        self.scalar_statements.append(statement)
        return self.scalar_results.pop(0)

    def execute(self, statement, params):
        self.executed.append((statement, params))

    def add(self, obj):
        self.added.append(obj)

    def commit(self):
        self.commits += 1
        if self.commit_error is not None:
            raise self.commit_error

    def rollback(self):
        self.rollbacks += 1

    def refresh(self, obj):
        # Simulate the database-populated primary key.
        if obj.id is None:
            obj.id = 123

        self.refreshed.append(obj)


def make_request(role="teacher"):
    return PreregisterUserRequest(
        email="Teacher@Example.COM",
        first_name="  Ada  ",
        last_name="  Lovelace  ",
        role=role,
    )


def make_integrity_error(constraint_name):
    original_error = NS(
        diag=NS(constraint_name=constraint_name),
    )
    return IntegrityError(
        statement="INSERT INTO users ...",
        params={},
        orig=original_error,
    )


@pytest.mark.parametrize(
    ("requested_role", "database_role_name", "role_id"),
    [
        ("teacher", "Teacher", 2),
        ("admin", "Administrator", 3),
    ],
)
def test_preregister_user_creates_requested_privileged_user(
    requested_role,
    database_role_name,
    role_id,
):
    db = FakeDb([
        None,            # No existing user
        NS(id=role_id),  # Matching database role
    ])

    result = preregister_user(
        db=db,
        request=make_request(requested_role),
        created_by_user_id=99,
    )

    assert isinstance(result, Users)
    assert result.id == 123
    assert result.email == "teacher@example.com"
    assert result.first_name == "Ada"
    assert result.last_name == "Lovelace"
    assert result.role_id == role_id
    assert result.is_active is True
    assert result.created_by == 99
    assert result.updated_by == 99

    assert db.added == [result]
    assert db.commits == 1
    assert db.rollbacks == 0
    assert db.refreshed == [result]

    # First query checks the normalized email.
    email_query_params = db.scalar_statements[0].compile().params
    assert "teacher@example.com" in email_query_params.values()

    # Second query looks up the correct database role.
    role_query_params = db.scalar_statements[1].compile().params
    assert database_role_name in role_query_params.values()

    # The audit actor is configured before the insert.
    assert len(db.executed) == 1
    audit_statement, audit_params = db.executed[0]
    assert str(audit_statement) == (
        "SELECT set_config('app.user_id', :actor_id, true)"
    )
    assert audit_params == {"actor_id": "99"}


def test_preregister_user_rejects_existing_email_before_writing():
    db = FakeDb([456])

    with pytest.raises(HTTPException) as exc_info:
        preregister_user(
            db=db,
            request=make_request(),
            created_by_user_id=99,
        )

    assert exc_info.value.status_code == status.HTTP_409_CONFLICT
    assert exc_info.value.detail == (
        "A user with this email already exists"
    )

    assert len(db.scalar_statements) == 1
    assert db.executed == []
    assert db.added == []
    assert db.commits == 0
    assert db.rollbacks == 0
    assert db.refreshed == []


@pytest.mark.parametrize(
    ("requested_role", "expected_database_name"),
    [
        ("teacher", "Teacher"),
        ("admin", "Administrator"),
    ],
)
def test_preregister_user_fails_when_database_role_is_missing(
    requested_role,
    expected_database_name,
):
    db = FakeDb([
        None,  # No existing user
        None,  # Role is not configured
    ])

    with pytest.raises(HTTPException) as exc_info:
        preregister_user(
            db=db,
            request=make_request(requested_role),
            created_by_user_id=99,
        )

    assert (
        exc_info.value.status_code
        == status.HTTP_500_INTERNAL_SERVER_ERROR
    )
    assert exc_info.value.detail == (
        f"Database role name {expected_database_name} is not configured"
    )

    assert db.executed == []
    assert db.added == []
    assert db.commits == 0
    assert db.rollbacks == 0


def test_preregister_user_maps_email_race_to_conflict():
    # This covers the race where the initial duplicate check succeeds,
    # but another transaction inserts the same email before our commit.
    commit_error = make_integrity_error("users_email_key")
    db = FakeDb(
        [
            None,
            NS(id=2),
        ],
        commit_error=commit_error,
    )

    with pytest.raises(HTTPException) as exc_info:
        preregister_user(
            db=db,
            request=make_request(),
            created_by_user_id=99,
        )

    assert exc_info.value.status_code == status.HTTP_409_CONFLICT
    assert exc_info.value.detail == (
        "A user with this email already exists"
    )
    assert exc_info.value.__cause__ is commit_error

    assert db.commits == 1
    assert db.rollbacks == 1
    assert db.refreshed == []


@pytest.mark.parametrize(
    "constraint_name",
    [
        "users_role_id_fkey",
        None,
    ],
)
def test_preregister_user_hides_other_integrity_errors(
    constraint_name,
):
    commit_error = make_integrity_error(constraint_name)
    db = FakeDb(
        [
            None,
            NS(id=2),
        ],
        commit_error=commit_error,
    )

    with pytest.raises(HTTPException) as exc_info:
        preregister_user(
            db=db,
            request=make_request(),
            created_by_user_id=99,
        )

    assert (
        exc_info.value.status_code
        == status.HTTP_500_INTERNAL_SERVER_ERROR
    )
    assert exc_info.value.detail == "Unable to preregister user"
    assert exc_info.value.__cause__ is commit_error

    assert db.commits == 1
    assert db.rollbacks == 1
    assert db.refreshed == []