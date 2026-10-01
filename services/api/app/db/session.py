"""
The purpose of this file is to create a reusable database connection, from which each API request will receive a temporary
SQLAlchemy Session for chatting with the db.

The engine is the database access object, and sessionmaker is a factory for creating these short-lived Session objects, which
use database connections from a pool owned by the engine.
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.settings import get_settings

settings = get_settings()

# pool_pre_ping=True allows us to check that the DB connection has not gone stale
engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()