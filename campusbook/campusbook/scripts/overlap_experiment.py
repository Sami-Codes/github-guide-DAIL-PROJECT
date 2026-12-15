"""Show what happens when many connections insert the same time slot at the same instant.

For each round, 8 connections try to book one slot. The exclusion constraint guarantees that
exactly one wins either way. The experiment compares what the losers see:

  constraint only  every loser inserts, then PostgreSQL checks for overlaps; nearly all get a
                   clean "ExclusionViolation", but now and then two inserts check each other at
                   the same instant and one is aborted with "DeadlockDetected".
  with row lock    losers queue behind a lock on the resource row, so each one runs its insert
                   alone and gets a clean "ExclusionViolation". This is what the application does.

Deadlocks are rare and depend on timing, so a run may show none: run it again.

Run from the repository root. It EMPTIES the tables of the database named by
TEST_DATABASE_URL, which must end in "_test":

    python scripts/overlap_experiment.py
"""

import os
import sys
import threading
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta

import psycopg
from alembic import command
from alembic.config import Config
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import make_url

THREADS = 8
ROUNDS = 400


class _Environment(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    test_database_url: str


def prepare_database(url: str) -> str:
    """Migrate the test database from scratch and return a plain psycopg connection string."""
    if not make_url(url).database.endswith("_test"):
        sys.exit("Refusing to run: TEST_DATABASE_URL must name a database ending in '_test'")
    os.environ["DATABASE_URL"] = url
    os.environ.setdefault("SECRET_KEY", "experiment-only-secret-key-0123456789")
    config = Config("alembic.ini")
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def create_user_and_resource(dsn: str) -> tuple[uuid.UUID, uuid.UUID]:
    user_id, resource_id = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(dsn) as connection:
        connection.execute(
            "INSERT INTO users (id, email, full_name, password_hash, role) "
            "VALUES (%s, 'experiment@example.edu', 'Experiment', 'unused', 'student')",
            (user_id,),
        )
        connection.execute(
            "INSERT INTO resources (id, name, description, type, location, status) "
            "VALUES (%s, 'Experiment room', '', 'study_room', 'Nowhere', 'available')",
            (resource_id,),
        )
    return user_id, resource_id


def try_to_book(dsn, user_id, resource_id, slot, use_lock, barrier, outcomes) -> None:
    starts_at, ends_at = slot
    with psycopg.connect(dsn) as connection:
        try:
            barrier.wait()
            if use_lock:
                connection.execute(
                    "SELECT 1 FROM resources WHERE id = %s FOR NO KEY UPDATE", (resource_id,)
                )
            connection.execute(
                "INSERT INTO reservations (id, user_id, resource_id, starts_at, ends_at, status) "
                "VALUES (%s, %s, %s, %s, %s, 'confirmed')",
                (uuid.uuid4(), user_id, resource_id, starts_at, ends_at),
            )
            connection.commit()
            outcome = "booked"
        except psycopg.Error as error:
            connection.rollback()
            outcome = type(error).__name__
    outcomes.append(outcome)


def run(dsn: str, use_lock: bool) -> Counter:
    user_id, resource_id = create_user_and_resource(dsn)
    tomorrow = datetime.now(UTC).replace(hour=10, minute=0, second=0, microsecond=0)
    outcomes: list[str] = []
    for round_number in range(ROUNDS):
        start = tomorrow + timedelta(days=round_number + 1)  # a fresh slot each round
        slot = (start, start + timedelta(hours=2))
        barrier = threading.Barrier(THREADS)
        threads = [
            threading.Thread(
                target=try_to_book,
                args=(dsn, user_id, resource_id, slot, use_lock, barrier, outcomes),
            )
            for _ in range(THREADS)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    return Counter(outcomes)


def main() -> None:
    dsn = prepare_database(_Environment().test_database_url)
    for label, use_lock in (("constraint only", False), ("with row lock", True)):
        with psycopg.connect(dsn, autocommit=True) as connection:
            connection.execute("TRUNCATE users, resources, reservations")
        print(f"{label:16} {dict(run(dsn, use_lock))}")


if __name__ == "__main__":
    main()
