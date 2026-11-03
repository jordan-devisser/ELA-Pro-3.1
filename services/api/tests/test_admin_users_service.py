from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.tables import Users
from app.schemas.admin_users import (
    FetchedSubscriptionSummaryResponse,
    FetchedUserSummaryResponse,
    PreregisterUserRequest
)
from app.schemas.me import SubscriptionStatusEnum, UserRoleEnum
from app.services.admin_users import (
    list_users_for_admin,
    preregister_user
)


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
    ("requested_role", "role_id"),
    [
        ("teacher", 2),
        ("admin", 3),
    ],
)
def test_preregister_user_creates_requested_privileged_user(
    requested_role,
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
    role_statement = db.scalar_statements[1]
    role_query = str(role_statement.compile())

    assert role_id in role_statement.compile().params.values()
    assert "WHERE user_roles.id" in role_query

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
    ("requested_role", "expected_role_id"),
    [
        ("teacher", 2),
        ("admin", 3),
    ],
)
def test_preregister_user_fails_when_database_role_is_missing(
    requested_role,
    expected_role_id,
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
        f"Database role ID not configured: {expected_role_id}"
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

def test_list_users_for_admin_returns_all_users():
    created_at = datetime(
        2026,
        1,
        2,
        3,
        4,
        5,
        tzinfo=timezone.utc,
    )
    updated_at = datetime(
        2026,
        2,
        3,
        4,
        5,
        6,
        tzinfo=timezone.utc,
    )
    subscription_started_at = datetime(
        2026,
        1,
        1,
        tzinfo=timezone.utc,
    )

    rows = [
        {
            "id": 10,
            "email": "student@example.com",
            "first_name": "Ada",
            "last_name": "Lovelace",
            "role_id": 1,
            "role_name": "Student",
            "is_active": True,
            "entra_identity_linked": True,
            "created_at": created_at,
            "updated_at": updated_at,
            "subscription_id": 1,
            "subscription_plan_id": 1,
            "subscription_plan_name": "Free",
            "subscription_billing_interval": "month",
            "subscription_interval_count": 1,
            "subscription_status_id": 1,
            "subscription_started_at": (
                subscription_started_at
            ),
            "subscription_ended_at": None,
            "subscription_cancelled_at": None,
            "subscription_status_name": "Active",
        },
        {
            "id": 11,
            "email": "teacher@example.com",
            "first_name": "Grace",
            "last_name": "Hopper",
            "role_id": 2,
            "role_name": "Teacher",
            "is_active": False,
            "entra_identity_linked": False,
            "created_at": created_at,
            "updated_at": updated_at,
            "subscription_id": None,
            "subscription_started_at": None,
            "subscription_ended_at": None,
            "subscription_cancelled_at": None,
            "subscription_status_name": None,
        },
    ]

    result = MagicMock()
    result.mappings.return_value.all.return_value = rows

    db = MagicMock(spec=Session)
    db.execute.return_value = result

    users = list_users_for_admin(db=db)

    assert users == [
        FetchedUserSummaryResponse(
            id=10,
            email="student@example.com",
            first_name="Ada",
            last_name="Lovelace",
            role_id=1,
            role=UserRoleEnum.STUDENT,
            is_active=True,
            entra_identity_linked=True,
            created_at=created_at,
            updated_at=updated_at,
            subscription=FetchedSubscriptionSummaryResponse(
                id=1,
                plan_id=1,
                plan_name="Free",
                started_at=subscription_started_at,
                ended_at=None,
                cancelled_at=None,
                status_name=SubscriptionStatusEnum.ACTIVE,
            ),
        ),
        FetchedUserSummaryResponse(
            id=11,
            email="teacher@example.com",
            first_name="Grace",
            last_name="Hopper",
            role_id=2,
            role=UserRoleEnum.TEACHER,
            is_active=False,
            entra_identity_linked=False,
            created_at=created_at,
            updated_at=updated_at,
            subscription=None,
        ),
    ]

    statement = db.execute.call_args.args[0]
    sql = str(statement)

    assert "EXISTS" in sql.upper()
    assert "ROW_NUMBER()" in sql.upper()
    assert "LEFT OUTER JOIN" in sql.upper()
    assert (
        "ORDER BY users.last_name ASC, "
        "users.first_name ASC, users.id ASC"
    ) in sql

def test_list_users_for_admin_returns_empty_list():
    result = MagicMock()
    result.mappings.return_value.all.return_value = []

    db = MagicMock(spec=Session)
    db.execute.return_value = result

    assert list_users_for_admin(db=db) == []


def test_list_users_for_admin_rejects_unknown_database_role():
    timestamp = datetime(
        2026, 1, 2,
        tzinfo=timezone.utc,
    )

    result = MagicMock()
    result.mappings.return_value.all.return_value = [
        {
            "id": 12,
            "email": "owner@example.com",
            "first_name": "Unknown",
            "last_name": "Role",
            "role_id": 4,
            "role_name": "Owner",
            "is_active": True,
            "entra_identity_linked": False,
            "created_at": timestamp,
            "updated_at": timestamp,
        }
    ]

    db = MagicMock(spec=Session)
    db.execute.return_value = result

    with pytest.raises(HTTPException) as exc_info:
        list_users_for_admin(db=db)

    assert (
        exc_info.value.status_code
        == status.HTTP_500_INTERNAL_SERVER_ERROR
    )

def test_list_users_for_admin_returns_none_when_student_has_no_subscription():
    timestamp = datetime(
        2026,
        1,
        2,
        3,
        4,
        5,
        tzinfo=timezone.utc,
    )

    result = MagicMock()
    result.mappings.return_value.all.return_value = [
        {
            "id": 12,
            "email": "student@example.com",
            "first_name": "Ada",
            "last_name": "Lovelace",
            "role_id": 1,
            "role_name": "Student",
            "is_active": True,
            "entra_identity_linked": False,
            "created_at": timestamp,
            "updated_at": timestamp,
            "subscription_id": None,
            "subscription_started_at": None,
            "subscription_ended_at": None,
            "subscription_cancelled_at": None,
            "subscription_status_name": None,
        }
    ]

    db = MagicMock(spec=Session)
    db.execute.return_value = result

    users = list_users_for_admin(db=db)

    assert users == [
        FetchedUserSummaryResponse(
            id=12,
            email="student@example.com",
            first_name="Ada",
            last_name="Lovelace",
            role_id=1,
            role=UserRoleEnum.STUDENT,
            is_active=True,
            entra_identity_linked=False,
            created_at=timestamp,
            updated_at=timestamp,
            subscription=None,
        )
    ]

def test_list_users_for_admin_ignores_subscription_for_non_student():
    timestamp = datetime(
        2026,
        1,
        2,
        3,
        4,
        5,
        tzinfo=timezone.utc,
    )

    result = MagicMock()
    result.mappings.return_value.all.return_value = [
        {
            "id": 13,
            "email": "teacher@example.com",
            "first_name": "Grace",
            "last_name": "Hopper",
            "role_id": 2,
            "role_name": "Teacher",
            "is_active": True,
            "entra_identity_linked": False,
            "created_at": timestamp,
            "updated_at": timestamp,
            "subscription_id": 99,
            "subscription_plan_id": 2,
            "subscription_plan_name": "Starter",
            "subscription_billing_interval": "month",
            "subscription_interval_count": 1,
            "subscription_status_id": 1,
            "subscription_started_at": timestamp,
            "subscription_ended_at": None,
            "subscription_cancelled_at": None,
            "subscription_status_name": "Active",
        }
    ]

    db = MagicMock(spec=Session)
    db.execute.return_value = result

    users = list_users_for_admin(db=db)

    assert users[0].role is UserRoleEnum.TEACHER
    assert users[0].subscription == FetchedSubscriptionSummaryResponse(
        id=99,
        plan_id=2,
        plan_name="Starter",
        started_at=timestamp,
        expires_at=datetime(2026, 2, 2, tzinfo=timezone.utc),
        ended_at=None,
        cancelled_at=None,
        status_name=SubscriptionStatusEnum.ACTIVE,
    )
