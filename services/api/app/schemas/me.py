from typing import Self
from enum import StrEnum

from pydantic import BaseModel, EmailStr

class UserRoleEnum(StrEnum):
    STUDENT = "student"
    TEACHER = "teacher"
    ADMIN = "admin"

    @property
    def database_id(self) -> int:
        match self:
            case UserRoleEnum.STUDENT:
                return 1
            case UserRoleEnum.TEACHER:
                return 2
            case UserRoleEnum.ADMIN:
                return 3

    @classmethod
    def from_database_id(cls, role_id: int) -> Self:
        for role in cls:
            if role.database_id == role_id:
                return role

        raise ValueError("Unsupported database role ID: " + str(role_id))

class CurrentUserResponse(BaseModel):
    id: int
    email: EmailStr
    first_name: str
    last_name: str
    role_id: int
    role: UserRoleEnum
    is_active: bool