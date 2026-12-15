import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import violated_constraint
from app.errors import AuthenticationError, ConflictError, NotFoundError
from app.models import Reservation, Role, User
from app.pagination import Pagination, paginate
from app.schemas import AdminUserUpdate, ProfileUpdate, RegisterRequest
from app.security import DUMMY_HASH, hash_password, verify_password
from app.services.reservations import cancel_upcoming_reservations


def register_student(db: Session, data: RegisterRequest) -> User:
    return _create_user(db, data, Role.STUDENT)


def create_admin(db: Session, data: RegisterRequest) -> User:
    """Only the command-line tool calls this; no HTTP route does."""
    return _create_user(db, data, Role.ADMIN)


def authenticate(db: Session, email: str, password: str) -> User:
    user = db.scalar(select(User).where(User.email == email))
    password_matches = verify_password(password, user.password_hash if user else DUMMY_HASH)
    if user is None or not password_matches or not user.is_active:
        raise AuthenticationError("Incorrect email or password", code="invalid_credentials")
    return user


def update_profile(db: Session, user: User, data: ProfileUpdate) -> User:
    user.full_name = data.full_name
    db.commit()
    return user


def list_users(db: Session, pagination: Pagination) -> dict[str, Any]:
    return paginate(db, select(User).order_by(User.created_at, User.id), pagination)


def update_user_as_admin(
    db: Session, admin: User, user_id: uuid.UUID, data: AdminUserUpdate
) -> User:
    if user_id == admin.id:
        raise ConflictError(
            "Administrators cannot change their own role or status", code="self_modification"
        )
    user = db.get(User, user_id, with_for_update={"key_share": True}, populate_existing=True)
    if user is None:
        raise NotFoundError("User not found")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(user, field, value)
    if data.is_active is False:
        cancel_upcoming_reservations(db, Reservation.user_id == user.id)
    db.commit()
    return user


def _create_user(db: Session, data: RegisterRequest, role: Role) -> User:
    user = User(
        email=data.email,
        full_name=data.full_name,
        password_hash=hash_password(data.password),
        role=role,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        if violated_constraint(error) != "uq_users_email":
            raise
        raise ConflictError("An account with this email already exists", "email_taken") from error
    return user
