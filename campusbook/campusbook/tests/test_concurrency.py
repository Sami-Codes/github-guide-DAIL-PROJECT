"""Races, tested with real parallel connections to PostgreSQL."""

import itertools
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx2 as httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_engine, violated_constraint
from app.models import Reservation, ReservationStatus
from app.services import reservations, resources
from tests.helpers import API, auth_headers, booking, reservation_row


def post_simultaneously(base_url, requests):
    """Send all bookings at the same instant; `requests` is a list of (user, payload)."""
    start_line = threading.Barrier(len(requests))

    def send(request):
        user, payload = request
        with httpx.Client(base_url=base_url, trust_env=False, timeout=20) as client:
            start_line.wait(timeout=10)
            return client.post(f"{API}/reservations", json=payload, headers=auth_headers(user))

    with ThreadPoolExecutor(max_workers=len(requests)) as pool:
        return list(pool.map(send, requests))


def confirmed(db):
    statement = (
        select(Reservation)
        .where(Reservation.status == ReservationStatus.CONFIRMED)
        .order_by(Reservation.starts_at)
    )
    return db.scalars(statement).all()


def wait_until_a_query_is_blocked():
    query = text(
        "SELECT count(*) FROM pg_stat_activity "
        "WHERE datname = current_database() AND wait_event_type = 'Lock'"
    )
    deadline = time.monotonic() + 5
    with get_engine().connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        while connection.scalar(query) == 0:
            assert time.monotonic() < deadline, "expected a query to wait for a lock"
            time.sleep(0.02)


@pytest.mark.parametrize("attempt", range(3))
def test_one_slot_requested_by_many_users_is_booked_once(live_server, db, make_user, room, attempt):
    requests = [(make_user(), booking(room)) for _ in range(10)]

    responses = post_simultaneously(live_server, requests)

    assert sorted(r.status_code for r in responses) == [201] + [409] * 9
    assert len(confirmed(db)) == 1


def test_simultaneous_partial_overlaps_never_both_succeed(live_server, db, make_user, room):
    slots = [(10, 12), (11, 13), (12, 14), (9, 11), (13, 15), (10.5, 11.5)]
    requests = [(make_user(), booking(room, start, end)) for start, end in slots * 2]

    responses = post_simultaneously(live_server, requests)

    assert {r.status_code for r in responses} <= {201, 409}
    booked = confirmed(db)
    assert len(booked) == sum(r.status_code == 201 for r in responses) >= 1
    assert all(a.ends_at <= b.starts_at for a, b in itertools.pairwise(booked))


def test_constraint_stops_a_race_even_without_row_locks(db, student, room):
    """The second transaction inserts while the first is still uncommitted."""

    def insert_competing_row():
        with Session(get_engine()) as second:
            second.execute(text("SET LOCAL lock_timeout = '5s'"))
            second.add(reservation_row(student, room, 11, 13))
            second.commit()

    with Session(get_engine()) as first, ThreadPoolExecutor(max_workers=1) as pool:
        first.add(reservation_row(student, room, 10, 12))
        first.flush()
        competing = pool.submit(insert_competing_row)
        wait_until_a_query_is_blocked()
        first.commit()

        with pytest.raises(IntegrityError) as error:
            competing.result(timeout=10)

    assert violated_constraint(error.value) == "excl_reservations_no_overlap"


def test_retiring_waits_for_a_booking_in_progress_then_cancels_it(db, student, room):
    def retire():
        with Session(get_engine()) as admin_session:
            admin_session.execute(text("SET LOCAL lock_timeout = '5s'"))
            resources.retire_resource(admin_session, room.id)

    with Session(get_engine()) as student_session, ThreadPoolExecutor(max_workers=1) as pool:
        reservations.lock_for_booking(student_session, student.id, room.id)
        retirement = pool.submit(retire)
        wait_until_a_query_is_blocked()
        student_session.add(reservation_row(student, room))
        student_session.commit()
        retirement.result(timeout=10)

    assert confirmed(db) == []
