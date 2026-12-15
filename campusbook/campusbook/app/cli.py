"""Maintenance commands: `python -m app.cli create-admin` and `python -m app.cli seed`."""

import argparse
import getpass
import os
import sys

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_engine
from app.errors import AppError
from app.models import Resource, ResourceType
from app.schemas import RegisterRequest, ResourceCreate
from app.services import resources, users

DEMO_RESOURCES = [
    ("Study Room A", ResourceType.STUDY_ROOM, "Library, floor 2", 6, "Whiteboard and screen."),
    ("Study Room B", ResourceType.STUDY_ROOM, "Library, floor 2", 4, "Quiet room near the stacks."),
    ("Computer Lab 1", ResourceType.COMPUTER_LAB, "Block C, ground floor", 30, "Linux PCs."),
    ("Meeting Room M1", ResourceType.MEETING_ROOM, "Administration, floor 1", 10, "Projector."),
    ("Portable Projector", ResourceType.EQUIPMENT, "Front desk", None, "HDMI cable included."),
    ("Camera Kit", ResourceType.EQUIPMENT, "Media office", None, "Camera, tripod and two lenses."),
]


def create_admin(email: str, full_name: str) -> None:
    password = os.environ.get("ADMIN_PASSWORD") or getpass.getpass("Password (8+ characters): ")
    data = RegisterRequest(email=email, full_name=full_name, password=password)
    with Session(get_engine()) as db:
        user = users.create_admin(db, data)
        print(f"Created administrator {user.email}")


def seed() -> None:
    """Add demo resources. Safe to run twice: existing names are skipped."""
    with Session(get_engine()) as db:
        existing = set(db.scalars(select(Resource.name)))
        added = 0
        for name, resource_type, location, capacity, description in DEMO_RESOURCES:
            if name in existing:
                continue
            data = ResourceCreate(
                name=name,
                type=resource_type,
                location=location,
                capacity=capacity,
                description=description,
            )
            resources.create_resource(db, data)
            added += 1
        print(f"Added {added} demo resources")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    admin_parser = commands.add_parser("create-admin", help="create an administrator account")
    admin_parser.add_argument("--email", required=True)
    admin_parser.add_argument("--name", required=True)
    commands.add_parser("seed", help="add demo resources")
    args = parser.parse_args()

    try:
        if args.command == "create-admin":
            create_admin(args.email, args.name)
        else:
            seed()
    except ValidationError as error:
        for problem in error.errors():
            print(f"{problem['loc'][0]}: {problem['msg']}", file=sys.stderr)
        sys.exit(1)
    except AppError as error:
        print(error.message, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
