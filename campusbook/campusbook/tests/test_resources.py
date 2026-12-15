import uuid

import pytest

from app.models import ResourceStatus, ResourceType
from tests.helpers import API, book, error_code

NEW_RESOURCE = {
    "name": "Physics Lab",
    "type": "computer_lab",
    "location": "Block B",
    "capacity": 25,
}


def names(response):
    return [item["name"] for item in response.json()["items"]]


def test_admin_creates_a_resource(client, admin_headers):
    response = client.post(f"{API}/admin/resources", json=NEW_RESOURCE, headers=admin_headers)

    assert response.status_code == 201
    assert response.json()["status"] == "available"
    assert response.json()["created_at"]


def test_resource_names_are_unique(client, admin_headers):
    client.post(f"{API}/admin/resources", json=NEW_RESOURCE, headers=admin_headers)

    response = client.post(f"{API}/admin/resources", json=NEW_RESOURCE, headers=admin_headers)

    assert response.status_code == 409
    assert error_code(response) == "name_taken"


@pytest.mark.parametrize(
    "change",
    [{"capacity": 0}, {"type": "spaceship"}, {"status": "retired"}, {"name": "A"}],
)
def test_resource_input_is_validated(client, admin_headers, change):
    response = client.post(
        f"{API}/admin/resources", json=NEW_RESOURCE | change, headers=admin_headers
    )

    assert response.status_code == 422


def test_partial_update_changes_only_what_is_sent(client, admin_headers, room):
    response = client.patch(
        f"{API}/admin/resources/{room.id}",
        json={"status": "unavailable", "capacity": None},
        headers=admin_headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert (body["status"], body["capacity"], body["name"]) == ("unavailable", None, room.name)
    assert body["updated_at"] > body["created_at"]


@pytest.mark.parametrize("payload", [{}, {"name": None}, {"status": "retired"}])
def test_invalid_updates_are_rejected(client, admin_headers, room, payload):
    response = client.patch(f"{API}/admin/resources/{room.id}", json=payload, headers=admin_headers)

    assert response.status_code == 422


def test_updating_a_missing_resource_returns_404(client, admin_headers):
    response = client.patch(
        f"{API}/admin/resources/{uuid.uuid4()}", json={"capacity": 3}, headers=admin_headers
    )

    assert response.status_code == 404


def test_students_browse_only_available_resources(
    client, student_headers, admin_headers, make_resource
):
    make_resource(name="Open room")
    closed = make_resource(name="Closed room", status=ResourceStatus.UNAVAILABLE)

    for_students = client.get(f"{API}/resources", headers=student_headers)
    for_admins = client.get(f"{API}/admin/resources", headers=admin_headers)

    assert names(for_students) == ["Open room"]
    assert names(for_admins) == ["Closed room", "Open room"]
    detail = client.get(f"{API}/resources/{closed.id}", headers=student_headers)
    assert detail.json()["status"] == "unavailable"


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("type=equipment", ["Projector"]),
        ("search=LIBR", ["Small room"]),
        ("search=proj", ["Projector"]),
        ("min_capacity=10", ["Big lab"]),
        ("search=%25", []),  # "%" is matched literally, not as a wildcard
    ],
)
def test_filtering(client, student_headers, make_resource, query, expected):
    make_resource(name="Small room", location="Library", capacity=4)
    make_resource(name="Big lab", location="Block C", capacity=30, type=ResourceType.COMPUTER_LAB)
    make_resource(name="Projector", location="Desk", capacity=None, type=ResourceType.EQUIPMENT)

    response = client.get(f"{API}/resources?{query}", headers=student_headers)

    assert names(response) == expected


def test_pagination(client, student_headers, make_resource):
    for name in ["Cedar", "Atlas", "Birch"]:
        make_resource(name=name)

    second = client.get(f"{API}/resources?page=2&page_size=2", headers=student_headers)

    assert names(second) == ["Cedar"]
    assert {k: v for k, v in second.json().items() if k != "items"} == {
        "total": 3,
        "page": 2,
        "page_size": 2,
    }


@pytest.mark.parametrize("query", ["page=0", "page_size=101", "page=999999999999999999999"])
def test_pagination_limits(client, student_headers, query):
    response = client.get(f"{API}/resources?{query}", headers=student_headers)

    assert response.status_code == 422


def test_retiring_hides_the_resource_and_cancels_upcoming_bookings(
    client, student_headers, admin_headers, room
):
    reservation = book(client, student_headers, room).json()

    response = client.delete(f"{API}/admin/resources/{room.id}", headers=admin_headers)

    assert response.status_code == 204
    assert client.get(f"{API}/resources/{room.id}", headers=student_headers).status_code == 404
    assert client.get(f"{API}/resources/{room.id}", headers=admin_headers).status_code == 200
    history = client.get(f"{API}/reservations/{reservation['id']}", headers=student_headers)
    assert history.json()["status"] == "cancelled"
    assert book(client, student_headers, room, 14, 15).status_code == 404


def test_schedule_shows_booked_times_but_not_who_booked(
    client, student_headers, other_headers, room
):
    book(client, student_headers, room, 14, 15)
    book(client, student_headers, room, 10, 12)
    cancelled = book(client, student_headers, room, 16, 17).json()
    client.post(f"{API}/reservations/{cancelled['id']}/cancel", headers=student_headers)

    slots = client.get(f"{API}/resources/{room.id}/schedule", headers=other_headers).json()

    assert [slot["starts_at"][11:16] for slot in slots] == ["10:00", "14:00"]
    assert all(set(slot) == {"starts_at", "ends_at"} for slot in slots)
