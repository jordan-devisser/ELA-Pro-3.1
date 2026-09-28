from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.session import get_db

router = APIRouter(prefix="/health", tags=["health"])

@router.get("")
def health() -> dict[str, str]:
    return {"status": "ok"}

@router.get("/ready")
def ready(db: Session = Depends(get_db)) -> dict[str, str]:
    try:
        # Try arbitrary SQL to test DB is reachable / responding
        db.execute(text("select 1"))
    except SQLAlchemyError as exc:
        # TODO: Log DB unavailable - exc contains original exception chain
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is not reachable"
        ) from exc

    return {"status": "ready", "database": "ok"}