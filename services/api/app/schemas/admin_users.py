from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, EmailStr, StringConstraints

Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=50)
]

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