from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    StringConstraints
)

Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=50)
]

class FetchedUserRole(StrEnum):
    STUDENT = "student"
    TEACHER = "teacher"
    ADMIN = "admin"

class PrivilegedUserRole(StrEnum):
    TEACHER = "teacher"
    ADMIN = "admin"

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
    role: PrivilegedUserRole
    is_active: bool
    entra_identity_linked: Literal[False] = False

class FetchedSubscriptionSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    started_at: datetime
    ended_at: datetime | None
    cancelled_at: datetime | None
    status_name: str
    is_active: bool

class FetchedUserSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    first_name: str
    last_name: str
    role_id: int
    role: FetchedUserRole
    is_active: bool
    entra_identity_linked: bool
    created_at: datetime
    updated_at: datetime
    subscription: FetchedSubscriptionSummaryResponse | None