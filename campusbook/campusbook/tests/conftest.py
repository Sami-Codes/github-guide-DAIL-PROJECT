"""Shared fixtures. Tests run against a real PostgreSQL database with the real migrations."""

import os
import socket
import threading
import time
from collections.abc import Callable, Iterator
from itertools import count

import pytest
import uvicorn
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import make_url


class _TestEnvironment(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    test_database_url: str


_url = _TestEnvironment().test_database_url
# The suite wipes this database, so refuse anything that is not obviously disposable.
if not make_url(_url).database.endswith("_test"):
    raise pytest.UsageError("TEST_DATABASE_URL must name a database ending in '_test'")

# Set before the application is imported; environment variables override `.env`.
os.environ.update(
    DATABASE_URL=_url,
    SECRET_KEY="test-only-secret-key-not-used-anywhere-else",
    ACCESS_TOKEN_EXPIRE_MINUTES="60",
    MAX_RESERVATION_HOURS="4",
    MAX_ADVANCE_DAYS="30",
)

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.database import get_engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Resource, ResourceType, User  # noqa: E402
from app.schemas import RegisterRequest, ResourceCreate  # noqa: E402
from app.services import resources, users  # noqa: E402
from tests.helpers import PASSWORD, auth_headers  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def schema() -> None:
    config = Config("alembic.ini")
    command.downgrade(config, "base")
    command.upgrade(config, "head")


@pytest.fixture(autouse=True)
def clean_tables(schema: None) -> Iterator[None]:
    """Every test starts with empty tables, so order never matters."""
    yield
    with get_engine().begin() as connection:
        connection.execute(text("TRUNCATE users, resources, reservations"))


@pytest.fixture
def db() -> Iterator[Session]:
    with Session(get_engine(), expire_on_commit=False) as session:
        yield session


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def make_user(db: Session) -> Callable[..., User]:
    numbers = count(1)

    def make(*, admin: bool = False) -> User:
        number = next(numbers)
        data = RegisterRequest(
            email=f"user{number}@example.edu", full_name=f"User {number}", password=PASSWORD
        )
        return users.create_admin(db, data) if admin else users.register_student(db, data)

    return make


@pytest.fixture
def make_resource(db: Session) -> Callable[..., Resource]:
    numbers = count(1)

    def make(**overrides: object) -> Resource:
        fields = {
            "name": f"Room {next(numbers)}",
            "type": ResourceType.STUDY_ROOM,
            "location": "Library",
            "capacity": 6,
        }
        return resources.create_resource(db, ResourceCreate(**(fields | overrides)))

    return make


@pytest.fixture
def student(make_user: Callable[..., User]) -> User:
    return make_user()


@pytest.fixture
def other_student(make_user: Callable[..., User]) -> User:
    return make_user()


@pytest.fixture
def admin(make_user: Callable[..., User]) -> User:
    return make_user(admin=True)


@pytest.fixture
def student_headers(student: User) -> dict[str, str]:
    return auth_headers(student)


@pytest.fixture
def other_headers(other_student: User) -> dict[str, str]:
    return auth_headers(other_student)


@pytest.fixture
def admin_headers(admin: User) -> dict[str, str]:
    return auth_headers(admin)


@pytest.fixture
def room(make_resource: Callable[..., Resource]) -> Resource:
    return make_resource()


@pytest.fixture
def live_server() -> Iterator[str]:
    """A real HTTP server on a free port, for requests that must truly run in parallel."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", ws="none"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline or not thread.is_alive():
            raise RuntimeError("Test server did not start")
        time.sleep(0.02)
    yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    server.should_exit = True
    thread.join(timeout=10)
    listener.close()
