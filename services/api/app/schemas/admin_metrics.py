from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class MetricsPeriodResponse(BaseModel):
    timezone: Literal["UTC"] = "UTC"
    months: int
    window_days: int
    window_start: datetime
    window_end: datetime


class AdminMetricsOverviewResponse(BaseModel):
    total_students: int = Field(ge=0)
    total_teachers: int = Field(ge=0)
    active_subscriptions: int = Field(ge=0)
    mrr_aud: Decimal = Field(ge=0)
    new_signups: int = Field(ge=0)

    churn_rate_percent: float | None = Field(
        default=None,
        ge=0,
        le=100,
    )

    churn_change_percentage_points: float | None = None


class AdminMetricsSeriesPointResponse(BaseModel):
    month: date
    exam_active_students: int = Field(ge=0)
    mrr_aud: Decimal = Field(ge=0)
    disputed_responses: int = Field(ge=0)


class AdminKeyMetricsResponse(BaseModel):
    average_exam_completion_seconds: int | None = Field(
        default=None,
        ge=0,
    )

    submissions_per_active_student_per_week: float | None = Field(
        default=None,
        ge=0,
    )

    average_band_score: float | None = Field(
        default=None,
        ge=0,
        le=9,
    )

    dispute_rate_percent: float | None = Field(
        default=None,
        ge=0,
        le=100,
    )

    resolution_rate_percent: float | None = Field(
        default=None,
        ge=0,
        le=100,
    )

    nps_score: int | None = Field(
        default=None,
        ge=-100,
        le=100,
    )


class AdminDashboardMetricsResponse(BaseModel):
    generated_at: datetime
    currency: Literal["AUD"] = "AUD"
    period: MetricsPeriodResponse
    overview: AdminMetricsOverviewResponse
    series: list[AdminMetricsSeriesPointResponse]
    key_metrics: AdminKeyMetricsResponse

    unavailable_metrics: list[str] = Field(
        default_factory=list,
    )