from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from httpx2 import Response

from app.models import Reservation, Resource, User
from app.security import create_access_token

API = "/api/v1"
PASSWORD = "correct-horse-battery"


def auth_headers(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


def at(hour: float, *, days: int = 1) -> datetime:
    """`hour` o'clock UTC, `days` from today (tomorrow by default, so always in the future)."""
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return today + timedelta(days=days, hours=hour)


def booking(resource: Resource, start: float = 10, end: float = 12, *, days: int = 1) -> dict:
    return {
        "resource_id": str(resource.id),
        "starts_at": at(start, days=days).isoformat(),
        "ends_at": at(end, days=days).isoformat(),
    }


def book(
    client: TestClient,
    headers: dict[str, str],
    resource: Resource,
    start: float = 10,
    end: float = 12,
    *,
    days: int = 1,
) -> Response:
    payload = booking(resource, start, end, days=days)
    return client.post(f"{API}/reservations", json=payload, headers=headers)


def error_code(response: Response) -> str:
    return response.json()["error"]["code"]


def reservation_row(
    user: User, resource: Resource, start: float = 10, end: float = 12, **overrides: object
) -> Reservation:
    """An unsaved model, for tests that write to the database without the service layer."""
    fields = {
        "user_id": user.id,
        "resource_id": resource.id,
        "starts_at": at(start),
        "ends_at": at(end),
    }
    return Reservation(**(fields | overrides))
