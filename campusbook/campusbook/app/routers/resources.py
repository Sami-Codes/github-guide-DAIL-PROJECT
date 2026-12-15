import uuid
from typing import Annotated

from fastapi import APIRouter, Query

from app.dependencies import CurrentUser, DbSession, PageParams
from app.models import ResourceStatus, ResourceType
from app.schemas import NO_NUL, Page, ResourceOut, TimeSlot
from app.services import resources

router = APIRouter(prefix="/resources", tags=["resources"])

Search = Annotated[str | None, Query(max_length=100, pattern=NO_NUL)]
MinCapacity = Annotated[int | None, Query(ge=1, le=10_000)]


@router.get("", response_model=Page[ResourceOut])
def browse_resources(
    _: CurrentUser,
    db: DbSession,
    pagination: PageParams,
    type: ResourceType | None = None,
    search: Search = None,
    min_capacity: MinCapacity = None,
):
    return resources.list_resources(
        db,
        pagination,
        status=ResourceStatus.AVAILABLE,
        resource_type=type,
        search=search,
        min_capacity=min_capacity,
    )


@router.get("/{resource_id}", response_model=ResourceOut)
def read_resource(resource_id: uuid.UUID, user: CurrentUser, db: DbSession):
    return resources.get_resource(db, resource_id, user)


@router.get("/{resource_id}/schedule", response_model=list[TimeSlot])
def read_schedule(resource_id: uuid.UUID, user: CurrentUser, db: DbSession):
    return resources.get_booked_slots(db, resource_id, user)
