"""Administrator operations. The router-level dependency guards every route below."""

import uuid

from fastapi import APIRouter, Depends, Response, status

from app.dependencies import AdminUser, DbSession, PageParams, require_admin
from app.models import ReservationStatus, ResourceStatus, ResourceType
from app.routers.resources import MinCapacity, Search
from app.schemas import (
    AdminReservationOut,
    AdminUserUpdate,
    Page,
    ReservationStatusUpdate,
    ResourceCreate,
    ResourceOut,
    ResourceUpdate,
    UserOut,
)
from app.services import reservations, resources, users

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])


@router.get("/users", response_model=Page[UserOut])
def list_users(db: DbSession, pagination: PageParams):
    return users.list_users(db, pagination)


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: uuid.UUID, data: AdminUserUpdate, admin: AdminUser, db: DbSession):
    return users.update_user_as_admin(db, admin, user_id, data)


@router.get("/resources", response_model=Page[ResourceOut])
def list_all_resources(
    db: DbSession,
    pagination: PageParams,
    status: ResourceStatus | None = None,
    type: ResourceType | None = None,
    search: Search = None,
    min_capacity: MinCapacity = None,
):
    return resources.list_resources(
        db,
        pagination,
        status=status,
        resource_type=type,
        search=search,
        min_capacity=min_capacity,
    )


@router.post("/resources", response_model=ResourceOut, status_code=status.HTTP_201_CREATED)
def create_resource(data: ResourceCreate, db: DbSession):
    return resources.create_resource(db, data)


@router.patch("/resources/{resource_id}", response_model=ResourceOut)
def update_resource(resource_id: uuid.UUID, data: ResourceUpdate, db: DbSession):
    return resources.update_resource(db, resource_id, data)


@router.delete("/resources/{resource_id}", status_code=status.HTTP_204_NO_CONTENT)
def retire_resource(resource_id: uuid.UUID, db: DbSession) -> Response:
    resources.retire_resource(db, resource_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/reservations", response_model=Page[AdminReservationOut])
def list_all_reservations(
    db: DbSession,
    pagination: PageParams,
    resource_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    status: ReservationStatus | None = None,
):
    return reservations.list_reservations(
        db, pagination, resource_id=resource_id, user_id=user_id, status=status
    )


@router.patch("/reservations/{reservation_id}", response_model=AdminReservationOut)
def update_reservation_status(
    reservation_id: uuid.UUID, data: ReservationStatusUpdate, db: DbSession
):
    return reservations.set_reservation_status(db, reservation_id, data.status)
