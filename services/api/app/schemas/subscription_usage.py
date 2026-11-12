"""
The purpose of this file is to define the response for GET /student/me/subscriptions/usage: how much of their plan a Student
has used this month, and what their plan includes. A null limit means unlimited.

Usage months are counted from the start of the current term (see services/subscription_usage.py), so usage_period_end is when
the monthly allowances reset. term_end is when the term itself renews, ends, or moves to the scheduled plan.
"""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel


class QuotaUsageResponse(BaseModel):
    used: int
    limit: int | None


class ReviewUsageResponse(QuotaUsageResponse):
    # limit = included + extra_purchased
    included: int | None
    extra_purchased: int
    can_buy_extra: bool
    extra_price: Decimal | None


class HistoryAllowanceResponse(BaseModel):
    # The Student sees their most recent visible_exams exams, from the last visible_months months
    visible_exams: int | None
    visible_months: int | None


class QuotaExceededResponse(BaseModel):
    # The detail of the 403 returned when starting an exam or requesting a review is over the plan's monthly limit
    code: Literal["quota_exceeded"] = "quota_exceeded"
    quota: Literal["submissions", "reviews"]
    message: str
    used: int
    limit: int
    resets_at: datetime
    can_buy_extra: bool
    extra_price: Decimal | None


class SubscriptionUsageResponse(BaseModel):
    subscription_id: int
    plan_id: int
    plan_name: str
    billing_interval: str
    term_start: datetime
    term_end: datetime
    cancels_at_period_end: bool
    scheduled_plan_id: int | None
    usage_period_start: datetime
    usage_period_end: datetime
    submissions: QuotaUsageResponse
    reviews: ReviewUsageResponse
    history: HistoryAllowanceResponse
    detailed_feedback: bool