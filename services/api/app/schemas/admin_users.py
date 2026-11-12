from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints
)

from app.schemas.me import UserRoleEnum, SubscriptionStatusEnum

Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=50)
]

PrivilegedUserRole = Literal[
    UserRoleEnum.TEACHER,
    UserRoleEnum.ADMIN
]

class PreregisterUserRequest(BaseModel):
    email: EmailStr
    first_name: Name
    last_name: Name
    role: PrivilegedUserRole

class PreregisterUserResponse(BaseModel):
    id: int
    email: EmailStr
    first_name: str
    last_name: str
    role_id: int
    role: UserRoleEnum
    is_active: bool
    entra_identity_linked: Literal[False] = False

class FetchedSubscriptionSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    plan_id: int
    plan_name: str
    start_date: datetime
    expires_at: datetime | None = None
    end_date: datetime
    cancelled_at: datetime | None
    # True when the subscription has been cancelled and ends at end_date (the student then moves to Free)
    cancels_at_period_end: bool = False
    # The plan the next term starts on, when a plan change is waiting for the end of this term
    scheduled_plan_id: int | None = None
    status_name: SubscriptionStatusEnum

class FetchedUserSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    first_name: str
    last_name: str
    role_id: int
    role: UserRoleEnum
    is_active: bool
    entra_identity_linked: bool
    created_at: datetime
    updated_at: datetime
    subscription: FetchedSubscriptionSummaryResponse | None

class UpdateUserActiveStateRequest(BaseModel):
    is_active: bool

class UpdateUserRoleRequest(BaseModel):
    role: UserRoleEnum

class SubscriptionPlanRequest(BaseModel):
    plan_id: int = Field(gt=0)

class SubscriptionPlanResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    price: Decimal
    billing_interval: str
    interval_count: int
    submissions_per_month: int | None
    reviews_per_month: int | None
    extra_review_price: Decimal | None
    submission_history_limit: int | None
    submission_history_months: int | None
    detailed_feedback: bool
    tier: int
    is_active: bool