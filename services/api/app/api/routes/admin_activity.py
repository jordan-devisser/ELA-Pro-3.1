from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import AuthenticatedUser, require_role
from app.db.session import get_db
from app.schemas.admin_activity import ActivityItemResponse, AuditedTable
from app.schemas.me import UserRoleEnum
from app.services.admin_activity import list_activity

router = APIRouter(prefix="/admin/activity", tags=["admin"])

@router.get(
    "",
    response_model=list[ActivityItemResponse]
)
def get_activity(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    table: AuditedTable | None = Query(None, description="Only changes to this table"),
    actor_id: int | None = Query(None, ge=1, description="Only changes made by this user"),
    since: datetime | None = Query(None, description="Only changes at or after this time"),
    until: datetime | None = Query(None, description="Only changes before this time"),
    include_system: bool = Query(False, description="Include changes made by background workers"),
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.ADMIN)),
    db: Session = Depends(get_db)
) -> list[ActivityItemResponse]:
    return list_activity(
        db,
        limit=limit,
        offset=offset,
        table=table,
        actor_id=actor_id,
        since=since,
        until=until,
        include_system=include_system
    )