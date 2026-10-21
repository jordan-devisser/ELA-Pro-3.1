from fastapi import HTTPException, status
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.tables import Users, UserRoles
from app.schemas.admin_users import (
    PreregisterUserRequest,
    PrivilegedUserRole
)

ROLE_DATABASE_NAMES = {
    PrivilegedUserRole.TEACHER: "Teacher",
    PrivilegedUserRole.ADMIN: "Administrator"
}

def preregister_user (
        db: Session,
        request: PreregisterUserRequest,
        created_by_user_id: int
) -> Users:
    email = str(request.email).strip().lower()

    existing_user_id = db.scalar(
        select(Users.id).where(Users.email == email)
    )

    if existing_user_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email already exists"
        )

    database_role_name = ROLE_DATABASE_NAMES[request.role]
    role = db.scalar(
        select(UserRoles).where(UserRoles.name == database_role_name)
    )

    if role is None:
        # TODO: Log this event, an attempt was made to create a user with an unknown role name
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database role name " + str(database_role_name) + " is not configured"
        )

    user = Users(
        email=email,
        first_name=request.first_name,
        last_name=request.last_name,
        role_id=role.id,
        is_active=True,
        created_by=created_by_user_id,
        updated_by=created_by_user_id
    )

    try:
        # Supply creating admin user id for the audit trigger on the users table
        db.execute(
            text("SELECT set_config('app.user_id', :actor_id, true)"),
            {"actor_id": str(created_by_user_id)}
        )

        db.add(user)
        db.commit()

    except IntegrityError as exc:
        db.rollback()

        constraint_name = getattr(
            getattr(exc.orig, "diag", None),
            "constraint_name",
            None
        )

        if constraint_name == "users_email_key":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A user with this email already exists"
            ) from exc

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to preregister user"
        ) from exc

    db.refresh(user)
    return user