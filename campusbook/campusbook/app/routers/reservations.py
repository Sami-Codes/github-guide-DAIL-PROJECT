import uuid

from fastapi import APIRouter, status

from app.dependencies import CurrentUser, DbSession, PageParams
from app.models import ReservationStatus
from app.schemas import Page, ReservationCreate, ReservationOut
from app.services import reservations

router = APIRouter(prefix="/reservations", tags=["reservations"])


@router.post("", response_model=ReservationOut, status_code=status.HTTP_201_CREATED)
def create_reservation(data: ReservationCreate, user: CurrentUser, db: DbSession):
    return reservations.create_reservation(db, user, data)


@router.get("", response_model=Page[ReservationOut])
def list_my_reservations(
    user: CurrentUser,
    db: DbSession,
    pagination: PageParams,
    status: ReservationStatus | None = None,
):
    return reservations.list_reservations(db, pagination, user_id=user.id, status=status)


@router.get("/{reservation_id}", response_model=ReservationOut)
def read_reservation(reservation_id: uuid.UUID, user: CurrentUser, db: DbSession):
    return reservations.get_reservation(db, reservation_id, user)


@router.post("/{reservation_id}/cancel", response_model=ReservationOut)
def cancel_reservation(reservation_id: uuid.UUID, user: CurrentUser, db: DbSession):
    return reservations.cancel_reservation(db, reservation_id, user)
