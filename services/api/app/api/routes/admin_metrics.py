from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.auth import AuthenticatedUser, require_role
from app.db.session import get_db
from app.schemas.admin_metrics import (
    AdminDashboardMetricsResponse,
)
from app.schemas.me import UserRoleEnum
from app.services.admin_metrics import (
    build_admin_dashboard_metrics,
)


router = APIRouter(
    prefix="/admin/metrics",
    tags=["admin"],
)


@router.get(
    "",
    response_model=AdminDashboardMetricsResponse,
)
def get_admin_dashboard_metrics(
    response: Response,
    months: int = Query(
        default=6,
        ge=1,
        le=24,
    ),
    window_days: int = Query(
        default=30,
        ge=7,
        le=365,
    ),
    current: AuthenticatedUser = Depends(
        require_role(UserRoleEnum.ADMIN)
    ),
    db: Session = Depends(get_db),
) -> AdminDashboardMetricsResponse:
    response.headers["Cache-Control"] = (
        "private, max-age=60"
    )

    return build_admin_dashboard_metrics(
        db,
        months=months,
        window_days=window_days,
    )