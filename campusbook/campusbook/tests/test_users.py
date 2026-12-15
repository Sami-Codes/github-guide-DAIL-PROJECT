import pytest

from tests.helpers import API


def test_user_can_update_their_name(client, student_headers):
    response = client.patch(
        f"{API}/users/me", json={"full_name": "  New Name  "}, headers=student_headers
    )

    assert response.status_code == 200
    assert response.json()["full_name"] == "New Name"
    assert client.get(f"{API}/users/me", headers=student_headers).json()["full_name"] == "New Name"


@pytest.mark.parametrize(
    "extra", [{"role": "admin"}, {"email": "other@example.edu"}, {"is_active": False}]
)
def test_profile_update_cannot_change_protected_fields(client, student_headers, extra):
    response = client.patch(
        f"{API}/users/me", json={"full_name": "Valid Name"} | extra, headers=student_headers
    )

    assert response.status_code == 422
    assert client.get(f"{API}/users/me", headers=student_headers).json()["role"] == "student"
