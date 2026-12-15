import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from sqlalchemy import func, select

from app.models import User
from tests.helpers import API, PASSWORD, auth_headers, error_code

NEW_USER = {"email": "Amina@Example.edu", "full_name": "Amina B", "password": PASSWORD}


def test_register_creates_a_student_and_hides_the_password(client, db):
    response = client.post(f"{API}/auth/register", json=NEW_USER)

    assert response.status_code == 201
    body = response.json()
    assert body["role"] == "student"
    assert body["email"] == "amina@example.edu"
    assert "password" not in body and "password_hash" not in body
    stored = db.scalar(select(User))
    assert stored.password_hash.startswith("$argon2id$")


def test_duplicate_email_is_rejected_regardless_of_case(client):
    client.post(f"{API}/auth/register", json=NEW_USER)

    response = client.post(f"{API}/auth/register", json=NEW_USER | {"email": "AMINA@example.EDU"})

    assert response.status_code == 409
    assert error_code(response) == "email_taken"


@pytest.mark.parametrize("extra", [{"role": "admin"}, {"is_active": True}])
def test_registration_cannot_set_privileged_fields(client, db, extra):
    response = client.post(f"{API}/auth/register", json=NEW_USER | extra)

    assert response.status_code == 422
    assert db.scalar(select(func.count(User.id))) == 0


@pytest.mark.parametrize(
    "change",
    [
        {"email": "not-an-email"},
        {"password": "short"},
        {"password": "x" * 129},
        {"full_name": "   "},
        {"full_name": "nul\u0000byte"},
    ],
)
def test_registration_validates_input(client, change):
    response = client.post(f"{API}/auth/register", json=NEW_USER | change)

    assert response.status_code == 422
    assert error_code(response) == "validation_error"
    assert response.json()["error"]["details"][0]["field"] == next(iter(change))


def test_login_returns_a_token_that_works(client, student):
    response = client.post(f"{API}/auth/login", json={"email": student.email, "password": PASSWORD})

    assert response.status_code == 200
    assert response.json()["expires_in"] == 3600
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    assert client.get(f"{API}/users/me", headers=headers).json()["id"] == str(student.id)


def test_wrong_password_and_unknown_email_look_the_same(client, student):
    wrong = client.post(
        f"{API}/auth/login", json={"email": student.email, "password": "wrong-password"}
    )
    unknown = client.post(
        f"{API}/auth/login", json={"email": "nobody@example.edu", "password": PASSWORD}
    )

    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_deactivated_user_cannot_log_in_or_use_an_old_token(client, db, student):
    headers = auth_headers(student)
    student.is_active = False
    db.commit()

    login = client.post(f"{API}/auth/login", json={"email": student.email, "password": PASSWORD})

    assert login.status_code == 401
    assert client.get(f"{API}/users/me", headers=headers).status_code == 401


def test_protected_endpoint_requires_a_token(client):
    response = client.get(f"{API}/users/me")

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def _token(key="test-only-secret-key-not-used-anywhere-else", **claims):
    payload = {"sub": str(uuid.uuid4()), "exp": datetime.now(UTC) + timedelta(minutes=5)}
    return jwt.encode(payload | claims, key, algorithm="HS256")


@pytest.mark.parametrize(
    "make_token",
    [
        lambda user: "not-a-jwt",
        lambda user: _token("another-secret-key-that-is-long-enough", sub=str(user.id)),
        lambda user: _token(sub=str(user.id), exp=datetime.now(UTC) - timedelta(seconds=1)),
        lambda user: _token(sub="not-a-uuid"),
        lambda user: _token(),  # valid signature, but no such user
        lambda user: jwt.encode({"sub": str(user.id)}, None, algorithm="none"),
    ],
    ids=["garbage", "wrong-key", "expired", "bad-subject", "unknown-user", "unsigned"],
)
def test_bad_tokens_are_rejected(client, student, make_token):
    headers = {"Authorization": f"Bearer {make_token(student)}"}

    response = client.get(f"{API}/users/me", headers=headers)

    assert response.status_code == 401
    assert error_code(response) == "invalid_token"
