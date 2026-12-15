import uuid
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, Enum, ForeignKey, Index, String, Text, func, text
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

OVERLAP_CONSTRAINT = "excl_reservations_no_overlap"


class Role(StrEnum):
    STUDENT = "student"
    ADMIN = "admin"


class ResourceType(StrEnum):
    STUDY_ROOM = "study_room"
    COMPUTER_LAB = "computer_lab"
    MEETING_ROOM = "meeting_room"
    EQUIPMENT = "equipment"


class ResourceStatus(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"  # temporarily closed to new bookings
    RETIRED = "retired"  # soft-deleted


class ReservationStatus(StrEnum):
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"


def string_enum(enum_class: type[StrEnum], name: str) -> Enum:
    """Store enum values as VARCHAR + CHECK, which is easier to migrate than a native type."""
    return Enum(
        enum_class,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=20,
        values_callable=lambda members: [member.value for member in members],
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class User(TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("email = lower(email)", name="email_lowercase"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    full_name: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(string_enum(Role, "role"), default=Role.STUDENT)
    is_active: Mapped[bool] = mapped_column(default=True, server_default=text("true"))


class Resource(TimestampMixin, Base):
    __tablename__ = "resources"
    __table_args__ = (
        CheckConstraint("capacity > 0", name="capacity_positive"),
        Index(None, "status", "type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str] = mapped_column(Text, default="")
    type: Mapped[ResourceType] = mapped_column(string_enum(ResourceType, "type"))
    location: Mapped[str] = mapped_column(String(100))
    capacity: Mapped[int | None]
    status: Mapped[ResourceStatus] = mapped_column(
        string_enum(ResourceStatus, "status"), default=ResourceStatus.AVAILABLE
    )


class Reservation(Base):
    __tablename__ = "reservations"
    __table_args__ = (
        CheckConstraint("ends_at > starts_at", name="time_order"),
        # No two confirmed reservations of one resource may overlap. The range is
        # half-open, so 10:00-12:00 and 12:00-13:00 do not conflict.
        ExcludeConstraint(
            ("resource_id", "="),
            (text("tstzrange(starts_at, ends_at, '[)')"), "&&"),
            where=text("status = 'confirmed'"),
            using="gist",
            name=OVERLAP_CONSTRAINT,
        ),
        Index(None, "user_id", "starts_at"),
        Index(None, "resource_id", "starts_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    resource_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("resources.id", ondelete="RESTRICT"))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[ReservationStatus] = mapped_column(
        string_enum(ReservationStatus, "status"), default=ReservationStatus.CONFIRMED
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    user: Mapped[User] = relationship()
    resource: Mapped[Resource] = relationship()

    @property
    def is_cancellable(self) -> bool:
        """Whether the owner may still cancel: confirmed and not yet started."""
        return self.status == ReservationStatus.CONFIRMED and self.starts_at > datetime.now(UTC)
