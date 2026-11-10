from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException, status

import app.core.auth as auth
from app.models.tables import UserIdentities, Users

class FakeDb:
    def __init__(self, scalar_results):
        self.scalar_results = list(scalar_results)
        self.added = []
        self.commits = 0
        self.flushes = 0
        self.refreshed = []

    def scalar(self, _statement):
        return self.scalar_results.pop(0)

    def add(self, obj):
        self.added.append(obj)

    def flush(self):
        self.flushes += 1

        for obj in self.added:
            if isinstance(obj, Users) and obj.id is None:
                obj.id = 123

    def commit(self):
        self.commits += 1

    def refresh(self, obj):
        self.refreshed.append(obj)

def claims(**overrides):
    base = {
        "oid": "entra-user-id",
        "email": "Student@Example.com",
        "given_name": "Foo",
        "family_name": "Bar"
    }
    base.update(overrides)
    return base

def make_user(**overrides):
    base = {
        "id": 42,
        "email": "student@example.com",
        "first_name": "Foo",
        "last_name": "Bar",
        "role_id": 1,
        "is_active": True
    }
    base.update(overrides)
    return SimpleNamespace(**base)

def test_sync_returns_active_user_for_existing_identity():
    user = make_user()
    identity = SimpleNamespace(user=user)
    db = FakeDb([identity])

    result = auth._sync_user_from_entra_claims(db, claims())

    assert result is user
    assert db.added == []
    assert db.commits == 0

def test_sync_rejects_inactive_user_for_existing_identity():
    user = make_user(is_active=False)
    identity = SimpleNamespace(user=user)
    db = FakeDb([identity])

    with pytest.raises(HTTPException) as exc_info:
        auth._sync_user_from_entra_claims(db, claims())

    assert exc_info.value.status_code == status.HTTP_403_FORBIDDEN

def test_sync_links_existing_email_user_without_existing_microsoft_identity():
    user = make_user()
    db = FakeDb([
        None,
        user,
        None
    ])

    result = auth._sync_user_from_entra_claims(db, claims())

    assert result is user
    assert db.commits == 1
    assert db.refreshed == [user]

    added_identity = db.added[0]
    assert isinstance(added_identity, UserIdentities)
    assert added_identity.user_id == 42
    assert added_identity.provider == "microsoft"
    assert added_identity.provider_subject == "entra-user-id"
    assert added_identity.password_hash is None

def test_sync_rejects_existing_email_user_with_different_microsoft_identity():
    user = make_user()
    existing_identity = SimpleNamespace(id=99)
    db = FakeDb([
        None,
        user,
        existing_identity
    ])

    with pytest.raises(HTTPException) as exc_info:
        auth._sync_user_from_entra_claims(db, claims())

    assert exc_info.value.status_code == status.HTTP_403_FORBIDDEN
    assert db.added == []
    assert db.commits == 0

def test_sync_links_existing_email_user_then_rejects_if_inactive():
    user = make_user(is_active=False)
    db = FakeDb([
        None,
        user,
        None
    ])

    with pytest.raises(HTTPException) as exc_info:
        auth._sync_user_from_entra_claims(db, claims())

    assert exc_info.value.status_code == status.HTTP_403_FORBIDDEN
    assert db.commits == 1
    assert len(db.added) == 1
    assert isinstance(db.added[0], UserIdentities)

def test_sync_creates_student_user_identity_and_free_subscription_for_new_email(
    monkeypatch,
):
    student_role = SimpleNamespace(id=1, name="Student")
    db = FakeDb([
        None,
        None,
        student_role
    ])
    create_free = Mock()
    monkeypatch.setattr(auth, "create_free_subscription", create_free)
    set_audit_user = Mock()
    monkeypatch.setattr(auth, "set_audit_user", set_audit_user)

    result = auth._sync_user_from_entra_claims(db, claims())

    assert isinstance(result, Users)
    assert result.id == 123
    assert result.email == "student@example.com"
    assert result.first_name == "Foo"
    assert result.last_name == "Bar"
    assert result.role_id == 1

    added_user = db.added[0]
    added_identity = db.added[1]

    assert added_user is result
    assert isinstance(added_identity, UserIdentities)
    assert added_identity.user_id == 123
    assert added_identity.provider == "microsoft"
    assert added_identity.provider_subject == "entra-user-id"
    assert added_identity.password_hash is None

    create_free.assert_called_once()
    assert create_free.call_args.args == (db,)
    assert create_free.call_args.kwargs["user_id"] == 123
    assert create_free.call_args.kwargs["start_date"].tzinfo is not None

    # The Free subscription is logged as made by the new Student
    set_audit_user.assert_called_once_with(db, 123)

    assert db.flushes == 1
    assert db.commits == 1
    assert db.refreshed == [result]

def test_sync_rejects_new_user_when_student_role_missing():
    db = FakeDb([
        None,
        None,
        None
    ])

    with pytest.raises(HTTPException) as exc_info:
        auth._sync_user_from_entra_claims(db, claims())

    assert exc_info.value.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert db.added == []
    assert db.commits == 0
