"""
The purpose of this file is to define the shape of the API response that is sent to the frontend for display.
"""

from pydantic import BaseModel, EmailStr

class CurrentUserResponse(BaseModel):
    id: int
    email: EmailStr
    first_name: str
    last_name: str
    role_id: int
    role: str
    is_active: bool