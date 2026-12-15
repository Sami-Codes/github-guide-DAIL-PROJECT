"""Booking rules and the transactions that enforce them.

Lock order, followed by every operation to avoid deadlocks: user, resource, reservation.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.database import violated_constraint
from app.errors import ConflictError, NotFoundError, PermissionDeniedError, RuleViolationError
from app.models import (
    OVERLAP_CONSTRAINT,
    Reservation,
    ReservationStatus,
    Resource,
    ResourceStatus,
    Role,
    User,
)
from app.pagination import Pagination, paginate
from app.schemas import ReservationCreate


def create_reservation(db: Session, user: User, data: ReservationCreate) -> Reservation:
    _check_booking_window(data.starts_at, data.ends_at)
    lock_for_booking(db, user.id, data.resource_id)
    reservation = Reservation(
        user_id=user.id,
        resource_id=data.resource_id,
        starts_at=data.starts_at,
        ends_at=data.ends_at,
    )
    db.add(reservation)
    _commit_checking_overlap(db)
    return reservation


def get_reservation(
    db: Session, reservation_id: uuid.UUID, viewer: User, *, lock: bool = False
) -> Reservation:
    """Fetch a reservation the viewer may see. Other users' reservations look nonexistent."""
    reservation = db.get(Reservation, reservation_id, with_for_update=lock)
    if reservation is None or (reservation.user_id != viewer.id and viewer.role != Role.ADMIN):
        raise NotFoundError("Reservation not found")
    return reservation


def cancel_reservation(db: Session, reservation_id: uuid.UUID, user: User) -> Reservation:
    reservation = get_reservation(db, reservation_id, user, lock=True)
    if reservation.user_id != user.id:
        raise PermissionDeniedError("Use the admin API to manage another user's reservation")
    if reservation.status == ReservationStatus.CANCELLED:
        raise ConflictError("Reservation is already cancelled", code="already_cancelled")
    if not reservation.is_cancellable:
        raise ConflictError(
            "A reservation that has started cannot be cancelled", code="already_started"
        )
    reservation.status = ReservationStatus.CANCELLED
    db.commit()
    return reservation


def set_reservation_status(
    db: Session, reservation_id: uuid.UUID, status: ReservationStatus
) -> Reservation:
    """Administrative status change. Reinstating is checked like a new booking."""
    reservation = db.get(Reservation, reservation_id)
    if reservation is None:
        raise NotFoundError("Reservation not found")
    if status == ReservationStatus.CONFIRMED:
        lock_for_booking(db, reservation.user_id, reservation.resource_id)
        if reservation.ends_at <= datetime.now(UTC):
            raise ConflictError("A past reservation cannot be reinstated", code="already_ended")
    reservation.status = status
    _commit_checking_overlap(db)
    return reservation


def list_reservations(
    db: Session,
    pagination: Pagination,
    *,
    user_id: uuid.UUID | None = None,
    resource_id: uuid.UUID | None = None,
    status: ReservationStatus | None = None,
) -> dict[str, Any]:
    statement = (
        select(Reservation)
        .options(selectinload(Reservation.resource), selectinload(Reservation.user))
        .order_by(Reservation.starts_at.desc(), Reservation.id)
    )
    if user_id:
        statement = statement.where(Reservation.user_id == user_id)
    if resource_id:
        statement = statement.where(Reservation.resource_id == resource_id)
    if status:
        statement = statement.where(Reservation.status == status)
    return paginate(db, statement, pagination)


def cancel_upcoming_reservations(db: Session, *criteria: ColumnElement[bool]) -> None:
    """Cancel matching reservations that have not started. The caller commits."""
    db.execute(
        update(Reservation)
        .where(
            Reservation.status == ReservationStatus.CONFIRMED,
            Reservation.starts_at > func.now(),
            *criteria,
        )
        .values(status=ReservationStatus.CANCELLED)
    )


def _check_booking_window(starts_at: datetime, ends_at: datetime) -> None:
    settings = get_settings()
    now = datetime.now(UTC)
    if starts_at <= now:
        raise RuleViolationError("Reservations must start in the future", code="start_in_past")
    if ends_at - starts_at > timedelta(hours=settings.max_reservation_hours):
        raise RuleViolationError(
            f"Reservations are limited to {settings.max_reservation_hours} hours",
            code="duration_too_long",
        )
    if ends_at > now + timedelta(days=settings.max_advance_days):
        raise RuleViolationError(
            f"Bookings open {settings.max_advance_days} days in advance", code="too_far_ahead"
        )


def lock_for_booking(db: Session, user_id: uuid.UUID, resource_id: uuid.UUID) -> None:
    """Lock the user and resource rows until commit, then check both allow a booking.

    The user lock (FOR SHARE) makes a concurrent deactivation wait. The resource lock
    (FOR NO KEY UPDATE) queues bookings of one resource behind each other and behind
    admin changes. `populate_existing` re-reads rows the session had already loaded.
    """
    user = db.get(User, user_id, with_for_update={"read": True}, populate_existing=True)
    resource = db.get(
        Resource, resource_id, with_for_update={"key_share": True}, populate_existing=True
    )
    if resource is None or resource.status == ResourceStatus.RETIRED:
        raise NotFoundError("Resource not found")
    if resource.status != ResourceStatus.AVAILABLE:
        raise ConflictError("Resource is not open for booking", code="resource_unavailable")
    if not user.is_active:
        raise ConflictError("This account is deactivated", code="user_inactive")


def _commit_checking_overlap(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        if violated_constraint(error) != OVERLAP_CONSTRAINT:
            raise
        raise ConflictError(
            "This time slot overlaps an existing reservation", code="time_slot_taken"
        ) from error
