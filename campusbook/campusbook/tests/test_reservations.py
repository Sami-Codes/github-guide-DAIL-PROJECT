import uuid
from datetime import timedelta, timezone

import pytest

from app.models import ResourceStatus
from tests.helpers import API, at, book, booking, error_code, reservation_row


def test_successful_reservation(client, student, student_headers, room):
    response = book(client, student_headers, room)

    assert response.status_code == 201
    body = response.json()
    assert body["user_id"] == str(student.id)
    assert body["resource"] == {"id": str(room.id), "name": room.name, "location": room.location}
    assert body["status"] == "confirmed"
    assert body["is_cancellable"] is True


@pytest.mark.parametrize(("start", "end"), [(12, 10), (10, 10)])
def test_end_must_be_after_start(client, student_headers, room, start, end):
    response = book(client, student_headers, room, start, end)

    assert response.status_code == 422
    assert error_code(response) == "validation_error"


def test_times_without_a_timezone_are_rejected(client, student_headers, room):
    payload = booking(room) | {"starts_at": at(10).replace(tzinfo=None).isoformat()}

    response = client.post(f"{API}/reservations", json=payload, headers=student_headers)

    assert response.status_code == 422


@pytest.mark.parametrize(
    ("start", "end", "days", "code"),
    [
        (10, 11, -1, "start_in_past"),
        (10, 14.5, 1, "duration_too_long"),
        (10, 11, 31, "too_far_ahead"),
    ],
)
def test_booking_window_rules(client, student_headers, room, start, end, days, code):
    response = book(client, student_headers, room, start, end, days=days)

    assert response.status_code == 422
    assert error_code(response) == code


@pytest.mark.parametrize(
    ("start", "end"),
    [(11, 13), (9, 11), (10, 12), (10.5, 11.5), (9, 13), (11.99, 13)],
    ids=["ends-after", "starts-before", "identical", "inside", "around", "by-seconds"],
)
def test_overlapping_reservations_are_rejected(
    client, student_headers, other_headers, room, start, end
):
    assert book(client, student_headers, room, 10, 12).status_code == 201

    response = book(client, other_headers, room, start, end)

    assert response.status_code == 409
    assert error_code(response) == "time_slot_taken"


@pytest.mark.parametrize(("start", "end"), [(12, 13), (8, 10)], ids=["after", "before"])
def test_adjacent_reservations_are_accepted(
    client, student_headers, other_headers, room, start, end
):
    book(client, student_headers, room, 10, 12)

    assert book(client, other_headers, room, start, end).status_code == 201


def test_overlap_is_detected_across_timezones(client, student_headers, other_headers, room):
    book(client, student_headers, room, 10, 12)
    algiers = timezone(timedelta(hours=1))
    payload = booking(room) | {
        "starts_at": at(11).astimezone(algiers).isoformat(),  # 12:00+01:00 is 11:00 UTC
        "ends_at": at(13).astimezone(algiers).isoformat(),
    }

    response = client.post(f"{API}/reservations", json=payload, headers=other_headers)

    assert response.status_code == 409


def test_same_time_on_another_resource_is_fine(client, student_headers, make_resource):
    assert book(client, student_headers, make_resource()).status_code == 201
    assert book(client, student_headers, make_resource()).status_code == 201


def test_unavailable_resource_cannot_be_booked(client, student_headers, make_resource):
    closed = make_resource(status=ResourceStatus.UNAVAILABLE)

    response = book(client, student_headers, closed)

    assert response.status_code == 409
    assert error_code(response) == "resource_unavailable"


def test_missing_resource_returns_404(client, student_headers, room):
    payload = booking(room) | {"resource_id": str(uuid.uuid4())}

    response = client.post(f"{API}/reservations", json=payload, headers=student_headers)

    assert response.status_code == 404


def test_cancelling_frees_the_slot(client, student_headers, other_headers, room):
    reservation = book(client, student_headers, room).json()

    response = client.post(
        f"{API}/reservations/{reservation['id']}/cancel", headers=student_headers
    )

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert response.json()["is_cancellable"] is False
    assert book(client, other_headers, room).status_code == 201


def test_cannot_cancel_twice(client, student_headers, room):
    url = f"{API}/reservations/{book(client, student_headers, room).json()['id']}/cancel"
    client.post(url, headers=student_headers)

    response = client.post(url, headers=student_headers)

    assert (response.status_code, error_code(response)) == (409, "already_cancelled")


def test_cannot_cancel_a_reservation_that_has_started(client, db, student, student_headers, room):
    started = reservation_row(student, room, starts_at=at(10, days=-1), ends_at=at(11, days=-1))
    db.add(started)
    db.commit()

    response = client.post(f"{API}/reservations/{started.id}/cancel", headers=student_headers)

    assert (response.status_code, error_code(response)) == (409, "already_started")


def test_students_cannot_see_or_cancel_each_others_reservations(
    client, student_headers, other_headers, room
):
    url = f"{API}/reservations/{book(client, student_headers, room).json()['id']}"

    assert client.get(url, headers=other_headers).status_code == 404
    assert client.post(f"{url}/cancel", headers=other_headers).status_code == 404
    assert client.get(f"{API}/reservations", headers=other_headers).json()["total"] == 0
    assert client.get(url, headers=student_headers).json()["status"] == "confirmed"


def test_admin_can_read_but_uses_the_admin_api_to_change(
    client, student_headers, admin_headers, room
):
    url = f"{API}/reservations/{book(client, student_headers, room).json()['id']}"

    assert client.get(url, headers=admin_headers).status_code == 200
    assert client.post(f"{url}/cancel", headers=admin_headers).status_code == 403


def test_history_is_newest_first_and_filterable(client, student_headers, room):
    first = book(client, student_headers, room, 9, 10).json()
    second = book(client, student_headers, room, 14, 15).json()
    client.post(f"{API}/reservations/{first['id']}/cancel", headers=student_headers)

    everything = client.get(f"{API}/reservations", headers=student_headers).json()
    confirmed = client.get(f"{API}/reservations?status=confirmed", headers=student_headers).json()

    assert [r["id"] for r in everything["items"]] == [second["id"], first["id"]]
    assert [r["id"] for r in confirmed["items"]] == [second["id"]]
