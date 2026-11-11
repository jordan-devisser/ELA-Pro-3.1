import logging
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.core.auth import AuthenticatedUser, require_role
from app.db.session import get_db
from app.schemas.admin_activity import (
    ActivityFilterParams,
    ActivityItemResponse,
    ActivityListParams
)
from app.schemas.me import UserRoleEnum
from app.services.admin_activity import ActivityFilters, list_activity
from app.services.admin_activity_pdf import render_activity_report
from app.services.admin_activity_reports import ActivityReportTooLarge, build_activity_report

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/admin/activity", tags=["admin"])

def _service_filters(params: ActivityFilterParams) -> ActivityFilters:
    return ActivityFilters(
        table=params.table,
        actor_id=params.actor_id,
        since=params.since,
        until=params.until,
        include_system=params.include_system
    )

@router.get(
    "",
    response_model=list[ActivityItemResponse]
)
def get_activity(
    params: Annotated[ActivityListParams, Query()],
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.ADMIN)),
    db: Session = Depends(get_db)
) -> list[ActivityItemResponse]:
    return list_activity(
        db,
        limit=params.limit,
        offset=params.offset,
        table=params.table,
        actor_id=params.actor_id,
        since=params.since,
        until=params.until,
        include_system=params.include_system
    )

@router.get(
    "/report.pdf",
    response_class=Response,
    responses={
        200: {
            "description": "Aggregated activity report",
            "content": {"application/pdf": {}}
        },
        422: {
            "description": "Invalid filters or too many matching events"
        }
    }
)
def export_activity_report(
    params: Annotated[ActivityFilterParams, Query()],
    current: AuthenticatedUser = Depends(require_role(UserRoleEnum.ADMIN)),
    db: Session = Depends(get_db)
) -> Response:
    generated_at = datetime.now(timezone.utc)

    try:
        report = build_activity_report(
            db,
            filters=_service_filters(params),
            generated_by=f"{current.user.first_name} {current.user.last_name}",
            timezone_name=current.user.timezone,
            generated_at=generated_at
        )
    except ActivityReportTooLarge as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(f"Selected filters matched {exc.matched} events, maximum is: {exc.maximum}")
        ) from exc

    pdf = render_activity_report(report)
    filename = f"admin-activity-{generated_at.strftime('%Y%m%dT%H%M%SZ')}.pdf"

    logger.info(
        "Admin activity report exported",
        extra={
            "admin_user_id": current.user.id,
            "event_count": report.total_events,
            "table_filter": params.table.value if params.table else None,
            "actor_filter": params.actor_id,
            "since": params.since.isoformat() if params.since else None,
            "until": params.until.isoformat() if params.until else None,
            "include_system": params.include_system
        }
    )

    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff"
        }
    )