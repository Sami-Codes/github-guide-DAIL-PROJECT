from fastapi import APIRouter

from app.dependencies import CurrentUser, DbSession
from app.schemas import ProfileUpdate, UserOut
from app.services import users

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=UserOut)
def read_profile(user: CurrentUser):
    return user


@router.patch("/me", response_model=UserOut)
def update_profile(data: ProfileUpdate, user: CurrentUser, db: DbSession):
    return users.update_profile(db, user, data)
