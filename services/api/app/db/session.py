"""
The purpose of this file is to create a reusable database connection, from which each API request will receive a temporary
SQLAlchemy Session for chatting with the db.

The engine is the database access object, and sessionmaker is a factory for creating these short-lived Session objects, which
use database connections from a pool owned by the engine.

Audit logging: database triggers write a row to audit_log whenever an audited table changes (see migrations 0001 and 0008).
The trigger records who made the change from the app.user_id setting. Once a request knows who is signed in, set_audit_user()
sets app.user_id for the transaction in progress, and an after_begin hook sets it again for every later transaction in that
request, so no service has to remember to. The setting only lasts for its transaction, so a pooled connection never carries
one user's id into another request. Background workers never set it, so their changes are logged with no user (the system).
A request doing a worker's job first (see as_system) clears it for those changes.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Connection, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.settings import get_settings

settings = get_settings()

# pool_pre_ping=True allows us to check that the DB connection has not gone stale
engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

AUDIT_USER_ID = "audit_user_id"

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def set_audit_user(db: Session, user_id: int) -> None:
    db.info[AUDIT_USER_ID] = user_id
    if db.in_transaction():
        _set_app_user_id(db.connection(), user_id)

@event.listens_for(SessionLocal, "after_begin")
def _tag_new_transaction(session: Session, transaction, connection: Connection) -> None:
    user_id = session.info.get(AUDIT_USER_ID)
    if user_id is not None:
        _set_app_user_id(connection, user_id)

@contextmanager
def as_system(db: Session) -> Iterator[None]:
    # Changes flushed inside this block are logged as made by the system, not the signed-in user. For work a background
    # worker would normally do that a request does first (renewing a subscription term that has ended). Flush before
    # leaving the block: the audit trigger runs when the change reaches the database.
    connection = db.connection()
    connection.execute(text("SELECT set_config('app.user_id', '', true)"))
    try:
        yield
    finally:
        user_id = db.info.get(AUDIT_USER_ID)
        if user_id is not None:
            _set_app_user_id(connection, user_id)

def _set_app_user_id(connection: Connection, user_id: int) -> None:
    connection.execute(text("SELECT set_config('app.user_id', :user_id, true)"), {"user_id": str(user_id)})