import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import violated_constraint
from app.errors import ConflictError, NotFoundError
from app.models import (
    Reservation,
    ReservationStatus,
    Resource,
    ResourceStatus,
    ResourceType,
    Role,
    User,
)
from app.pagination import Pagination, paginate
from app.schemas import ResourceCreate, ResourceUpdate
from app.services.reservations import cancel_upcoming_reservations


def list_resources(
    db: Session,
    pagination: Pagination,
    *,
    status: ResourceStatus | None = None,
    resource_type: ResourceType | None = None,
    search: str | None = None,
    min_capacity: int | None = None,
) -> dict[str, Any]:
    statement = select(Resource).order_by(Resource.name, Resource.id)
    if status:
        statement = statement.where(Resource.status == status)
    if resource_type:
        statement = statement.where(Resource.type == resource_type)
    if search:
        # autoescape makes % and _ in user input match literally
        statement = statement.where(
            or_(
                Resource.name.icontains(search, autoescape=True),
                Resource.location.icontains(search, autoescape=True),
            )
        )
    if min_capacity:
        statement = statement.where(Resource.capacity >= min_capacity)
    return paginate(db, statement, pagination)


def get_resource(db: Session, resource_id: uuid.UUID, viewer: User) -> Resource:
    resource = db.get(Resource, resource_id)
    hidden = resource is not None and resource.status == ResourceStatus.RETIRED
    if resource is None or (hidden and viewer.role != Role.ADMIN):
        raise NotFoundError("Resource not found")
    return resource


def get_booked_slots(db: Session, resource_id: uuid.UUID, viewer: User) -> Sequence[Reservation]:
    """Current and upcoming bookings. The response schema exposes times only, not who booked."""
    get_resource(db, resource_id, viewer)
    statement = (
        select(Reservation)
        .where(
            Reservation.resource_id == resource_id,
            Reservation.status == ReservationStatus.CONFIRMED,
            Reservation.ends_at > func.now(),
        )
        .order_by(Reservation.starts_at)
        .limit(200)
    )
    return db.scalars(statement).all()


def create_resource(db: Session, data: ResourceCreate) -> Resource:
    resource = Resource(**data.model_dump())
    db.add(resource)
    _commit_checking_name(db)
    return resource


def update_resource(db: Session, resource_id: uuid.UUID, data: ResourceUpdate) -> Resource:
    resource = _lock_resource(db, resource_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(resource, field, value)
    _commit_checking_name(db)
    return resource


def retire_resource(db: Session, resource_id: uuid.UUID) -> None:
    """Soft-delete: history is kept, and upcoming reservations are cancelled atomically."""
    resource = _lock_resource(db, resource_id)
    resource.status = ResourceStatus.RETIRED
    cancel_upcoming_reservations(db, Reservation.resource_id == resource.id)
    db.commit()


def _lock_resource(db: Session, resource_id: uuid.UUID) -> Resource:
    resource = db.get(
        Resource, resource_id, with_for_update={"key_share": True}, populate_existing=True
    )
    if resource is None:
        raise NotFoundError("Resource not found")
    return resource


def _commit_checking_name(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        if violated_constraint(error) != "uq_resources_name":
            raise
        raise ConflictError("A resource with this name already exists", "name_taken") from error
