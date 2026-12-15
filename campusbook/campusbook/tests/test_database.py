"""Integrity rules that must hold even if application code is wrong or bypassed."""

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError

from app.database import violated_constraint
from app.models import Reservation, ReservationStatus, Resource
from tests.helpers import reservation_row


def assert_rejected(db, row, constraint):
    db.add(row)
    with pytest.raises(IntegrityError) as error:
        db.commit()
    db.rollback()
    assert violated_constraint(error.value) == constraint


def test_database_rejects_overlap_without_help_from_the_application(db, student, room):
    db.add(reservation_row(student, room, 10, 12))
    db.commit()

    assert_rejected(db, reservation_row(student, room, 11, 13), "excl_reservations_no_overlap")


def test_cancelled_rows_do_not_block_a_slot(db, student, room):
    db.add(reservation_row(student, room, status=ReservationStatus.CANCELLED))
    db.add(reservation_row(student, room, status=ReservationStatus.CANCELLED))
    db.add(reservation_row(student, room))
    db.commit()


def test_database_rejects_reversed_times(db, student, room):
    # PostgreSQL cannot even build a range that ends before it starts, so use an empty one,
    # which the CHECK constraint has to catch.
    assert_rejected(db, reservation_row(student, room, 10, 10), "ck_reservations_time_order")


def test_resources_with_history_cannot_be_hard_deleted(db, student, room):
    db.add(reservation_row(student, room))
    db.commit()

    with pytest.raises(IntegrityError) as error:
        db.execute(delete(Resource).where(Resource.id == room.id))
    db.rollback()

    assert violated_constraint(error.value) == "fk_reservations_resource_id_resources"
    assert db.query(Reservation).count() == 1


def test_database_rejects_mixed_case_emails(db, student):
    student.email = "Upper@example.edu"

    with pytest.raises(IntegrityError) as error:
        db.commit()
    db.rollback()

    assert violated_constraint(error.value) == "ck_users_email_lowercase"


def test_models_match_migrations():
    command.check(Config("alembic.ini"))  # raises if a model change lacks a migration
