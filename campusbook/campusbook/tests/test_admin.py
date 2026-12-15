import re
import uuid

from app.main import app
from app.models import ResourceStatus
from tests.helpers import API, auth_headers, book, error_code


def admin_operations():
    """Every (method, path) under /admin, read from the OpenAPI schema."""
    for path, operations in app.openapi()["paths"].items():
        if path.startswith(f"{API}/admin/"):
            for method in operations:
                yield method.upper(), re.sub(r"\{\w+\}", str(uuid.uuid4()), path)


def test_every_admin_operation_is_protected(client, student_headers):
    operations = list(admin_operations())
    assert len(operations) >= 8  # guards against the loop silently checking nothing

    for method, path in operations:
        anonymous = client.request(method, path, json={})
        as_student = client.request(method, path, json={}, headers=student_headers)
        assert anonymous.status_code == 401, f"{method} {path}"
        assert as_student.status_code == 403, f"{method} {path}"


def test_admin_lists_users(client, student, admin_headers):
    body = client.get(f"{API}/admin/users", headers=admin_headers).json()

    assert body["total"] == 2
    assert all("password_hash" not in user for user in body["items"])


def test_role_change_applies_to_tokens_already_issued(client, student, admin_headers):
    headers = auth_headers(student)
    assert client.get(f"{API}/admin/users", headers=headers).status_code == 403

    client.patch(f"{API}/admin/users/{student.id}", json={"role": "admin"}, headers=admin_headers)

    assert client.get(f"{API}/admin/users", headers=headers).status_code == 200


def test_admin_cannot_demote_or_deactivate_themselves(client, admin, admin_headers):
    for payload in ({"role": "student"}, {"is_active": False}):
        response = client.patch(
            f"{API}/admin/users/{admin.id}", json=payload, headers=admin_headers
        )
        assert (response.status_code, error_code(response)) == (409, "self_modification")


def test_updating_a_missing_user_returns_404(client, admin_headers):
    response = client.patch(
        f"{API}/admin/users/{uuid.uuid4()}", json={"is_active": False}, headers=admin_headers
    )

    assert response.status_code == 404


def test_deactivating_a_user_cancels_their_upcoming_reservations(
    client, student, student_headers, admin_headers, room
):
    reservation = book(client, student_headers, room).json()

    response = client.patch(
        f"{API}/admin/users/{student.id}", json={"is_active": False}, headers=admin_headers
    )

    assert response.json()["is_active"] is False
    url = f"{API}/reservations/{reservation['id']}"
    assert client.get(url, headers=admin_headers).json()["status"] == "cancelled"
    assert client.get(url, headers=student_headers).status_code == 401


def test_reservation_filters(
    client, student, student_headers, other_headers, admin_headers, make_resource
):
    first, second = make_resource(), make_resource()
    book(client, student_headers, first)
    cancelled = book(client, student_headers, second).json()
    client.post(f"{API}/reservations/{cancelled['id']}/cancel", headers=student_headers)
    book(client, other_headers, second)

    def total(query):
        url = f"{API}/admin/reservations?{query}"
        return client.get(url, headers=admin_headers).json()["total"]

    assert total("") == 3
    assert total(f"user_id={student.id}") == 2
    assert total(f"resource_id={second.id}") == 2
    assert total("status=cancelled") == 1
    assert total(f"resource_id={second.id}&user_id={student.id}&status=confirmed") == 0


def test_admin_cancels_and_reinstates(client, student_headers, admin_headers, room):
    url = f"{API}/admin/reservations/{book(client, student_headers, room).json()['id']}"

    cancelled = client.patch(url, json={"status": "cancelled"}, headers=admin_headers)
    reinstated = client.patch(url, json={"status": "confirmed"}, headers=admin_headers)

    assert cancelled.json()["status"] == "cancelled"
    assert reinstated.json()["status"] == "confirmed"


def test_reinstating_cannot_create_a_double_booking(
    client, student_headers, other_headers, admin_headers, room
):
    url = f"{API}/admin/reservations/{book(client, student_headers, room).json()['id']}"
    client.patch(url, json={"status": "cancelled"}, headers=admin_headers)
    book(client, other_headers, room, 11, 13)

    response = client.patch(url, json={"status": "confirmed"}, headers=admin_headers)

    assert (response.status_code, error_code(response)) == (409, "time_slot_taken")


def test_reinstating_needs_an_available_resource(client, db, student_headers, admin_headers, room):
    url = f"{API}/admin/reservations/{book(client, student_headers, room).json()['id']}"
    client.patch(url, json={"status": "cancelled"}, headers=admin_headers)
    room.status = ResourceStatus.UNAVAILABLE
    db.commit()

    response = client.patch(url, json={"status": "confirmed"}, headers=admin_headers)

    assert error_code(response) == "resource_unavailable"
