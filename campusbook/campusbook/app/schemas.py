import uuid
from datetime import datetime
from typing import Annotated, ClassVar, Literal, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    model_validator,
)

from app.models import ReservationStatus, ResourceStatus, ResourceType, Role

# PostgreSQL text cannot hold NUL bytes, so reject them here instead of failing in the database.
NO_NUL = r"^[^\x00]*$"

Email = Annotated[EmailStr, AfterValidator(str.lower)]
Password = Annotated[str, StringConstraints(min_length=8, max_length=128)]
Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100, pattern=NO_NUL)
]
Description = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=1000, pattern=NO_NUL)
]
Capacity = Annotated[int, Field(ge=1, le=10_000)]
# Retiring is done with DELETE, which also cancels upcoming reservations.
EditableStatus = Literal[ResourceStatus.AVAILABLE, ResourceStatus.UNAVAILABLE]


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PatchModel(RequestModel):
    """Partial update: omitted fields are unchanged; `null` is valid only where listed."""

    nullable_fields: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def check_provided_fields(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Provide at least one field to update")
        nulls = sorted(
            name
            for name in self.model_fields_set - self.nullable_fields
            if getattr(self, name) is None
        )
        if nulls:
            raise ValueError(f"Fields cannot be null: {', '.join(nulls)}")
        return self


class ResponseModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page[Item](BaseModel):
    items: list[Item]
    total: int
    page: int
    page_size: int


# Authentication and users


class RegisterRequest(RequestModel):
    email: Email
    full_name: Name
    password: Password


class LoginRequest(RequestModel):
    email: Email
    password: Annotated[str, StringConstraints(max_length=128)]


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class UserSummary(ResponseModel):
    id: uuid.UUID
    email: str
    full_name: str


class UserOut(UserSummary):
    role: Role
    is_active: bool
    created_at: datetime


class ProfileUpdate(RequestModel):
    full_name: Name


class AdminUserUpdate(PatchModel):
    role: Role | None = None
    is_active: bool | None = None


# Resources


class ResourceCreate(RequestModel):
    name: Name
    description: Description = ""
    type: ResourceType
    location: Name
    capacity: Capacity | None = None
    status: EditableStatus = ResourceStatus.AVAILABLE


class ResourceUpdate(PatchModel):
    nullable_fields: ClassVar[frozenset[str]] = frozenset({"capacity"})

    name: Name | None = None
    description: Description | None = None
    type: ResourceType | None = None
    location: Name | None = None
    capacity: Capacity | None = None
    status: EditableStatus | None = None


class ResourceSummary(ResponseModel):
    id: uuid.UUID
    name: str
    location: str


class ResourceOut(ResourceSummary):
    description: str
    type: ResourceType
    capacity: int | None
    status: ResourceStatus
    created_at: datetime
    updated_at: datetime


class TimeSlot(ResponseModel):
    starts_at: datetime
    ends_at: datetime


# Reservations


class ReservationCreate(RequestModel):
    resource_id: uuid.UUID
    starts_at: AwareDatetime
    ends_at: AwareDatetime

    @model_validator(mode="after")
    def check_time_order(self) -> Self:
        if self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be after starts_at")
        return self


class ReservationOut(ResponseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    resource: ResourceSummary
    starts_at: datetime
    ends_at: datetime
    status: ReservationStatus
    created_at: datetime
    is_cancellable: bool


class AdminReservationOut(ReservationOut):
    user: UserSummary


class ReservationStatusUpdate(RequestModel):
    status: ReservationStatus
