# CampusBook — University Resource Booking System

CampusBook is a backend-focused web application for reserving university resources: study rooms, computer labs, meeting rooms and equipment. It is built with FastAPI, SQLAlchemy 2.0 and PostgreSQL, and comes with a deliberately small vanilla-JavaScript frontend whose job is to demonstrate the API.

> **Scope and status.** CampusBook is an independent educational project built to practise backend engineering. It is not affiliated with any university, it is not deployed anywhere, and it has never had real users. It has not been load-tested or hardened for production; see [Known limitations](#18-known-limitations).

## Contents

1. [Purpose and motivation](#1-purpose-and-motivation)
2. [Features](#2-features)
3. [Technology stack](#3-technology-stack)
4. [Architecture overview](#4-architecture-overview)
5. [Directory structure](#5-directory-structure)
6. [Database schema](#6-database-schema)
7. [API documentation](#7-api-documentation)
8. [Authentication and authorization](#8-authentication-and-authorization)
9. [How double bookings are prevented](#9-how-double-bookings-are-prevented)
10. [Installation](#10-installation)
11. [Environment variables](#11-environment-variables)
12. [Docker setup](#12-docker-setup)
13. [Database migrations](#13-database-migrations)
14. [Running the tests](#14-running-the-tests)
15. [Example requests and responses](#15-example-requests-and-responses)
16. [Screenshots](#16-screenshots)
17. [Frontend](#17-frontend)
18. [Known limitations](#18-known-limitations)
19. [Future improvements](#19-future-improvements)
20. [License](#20-license)

## 1. Purpose and motivation

A booking system looks simple, but it contains a problem that is worth getting right: **two people must never hold the same room at the same time, even if they press "Reserve" at the same instant.** Checking availability and then inserting a row is not enough, because another request can slip in between the check and the insert.

The project exists to practise solving that problem properly at the database level, and to build the surrounding pieces a small backend needs: authentication, role-based authorization, input validation, a relational schema with migrations, an automated test suite that includes concurrency tests, containerisation and continuous integration.

## 2. Features

**Accounts**
- Registration and login. Every public registration creates a `STUDENT`; the `ADMIN` role cannot be obtained through the API by registering.
- Profile retrieval and update, and reservation history.

**Resources**
- Four resource types: study rooms, computer labs, meeting rooms and equipment, each with a location, an optional capacity and a status (`available`, `unavailable`, `retired`).
- Browsing with filtering (type, text search, minimum capacity) and pagination.
- A schedule endpoint showing when a resource is already booked, without revealing who booked it.

**Reservations**
- Create, list, retrieve and cancel reservations.
- Overlapping reservations for the same resource are impossible; adjacent ones (12:00 ends, 12:00 starts) are allowed.
- Booking rules: the start must be in the future, a booking is limited to a maximum duration (default 4 hours) and can be made a limited number of days ahead (default 30). Times must include a timezone.
- Students can cancel only their own reservations, and only before they start.

**Administration**
- List users, change a user's role, deactivate or reactivate accounts.
- Create, update, take out of service (`unavailable`) or retire resources.
- List all reservations with filters (resource, user, status) and cancel or reinstate them.

**Engineering**
- PostgreSQL schema managed with Alembic migrations.
- Automated tests against a real PostgreSQL database, including simultaneous booking requests.
- Docker Compose setup, and a GitHub Actions workflow that lints, migrates, tests and smoke-tests the container.

## 3. Technology stack

| Area | Technology |
|---|---|
| Language | Python 3.12+ |
| Web framework | FastAPI, served by Uvicorn |
| Database access | SQLAlchemy 2.0 (synchronous) with psycopg 3 |
| Validation and settings | Pydantic v2, pydantic-settings |
| Database | PostgreSQL 16 |
| Migrations | Alembic |
| Authentication | JWT (PyJWT, HS256), Argon2id password hashing (argon2-cffi) |
| Tests | pytest, `httpx2` |
| Lint and format | Ruff |
| Packaging and dependencies | `pyproject.toml` |
| Containers and CI | Docker, Docker Compose, GitHub Actions |
| Frontend | HTML, CSS and vanilla JavaScript (ES modules), no framework and no build step |

Two choices worth explaining:

- **`httpx2` instead of `httpx`.** `httpx2` is the successor to HTTPX, with the same API. Starlette's `TestClient`, which FastAPI's testing documentation recommends, now prefers it and warns when only `httpx` is installed.
- **Synchronous SQLAlchemy.** FastAPI runs ordinary (`def`) endpoints in a thread pool, so a synchronous stack handles concurrent requests while keeping the code and the transactions easy to read.

## 4. Architecture overview

```
Browser (HTML, CSS, vanilla JS)
        │  JSON over HTTP
        ▼
FastAPI application
   routers   (app/routers)    HTTP only: parse the request, authenticate, call a service
   services  (app/services)   business rules and transactions
   models    (app/models.py)  SQLAlchemy tables
        │  SQL
        ▼
PostgreSQL 16                 constraints and indexes enforce integrity
```

**Request lifecycle.** A router declares the request model (Pydantic validates the body and query parameters) and its dependencies. The dependencies authenticate the caller by decoding the JWT and loading the user from the database, and the admin router adds a role check. The router then calls a service function, which applies the business rules, runs the database transaction and commits. Domain errors (`NotFoundError`, `ConflictError` and so on) are converted into JSON responses by handlers in `app/errors.py`.

**Design decisions**

- **One monolith, one process.** The same FastAPI application serves the API and the static frontend, so there is no CORS configuration and nothing else to deploy.
- **Services own transactions.** Routers hand the database session to the service layer, which runs the queries. Every service function that writes also commits, so one request is one transaction.
- **UUID primary keys.** They cannot be guessed by incrementing and they avoid integer-overflow edge cases in path parameters.
- **Strings with `CHECK` constraints instead of PostgreSQL enums.** Roles and statuses are stored as `VARCHAR` with a `CHECK` constraint, which is simpler to change in a migration than a native enum type.
- **Nothing is hard-deleted.** Resources are retired and reservations are cancelled, so history is preserved. Foreign keys use `ON DELETE RESTRICT` to make sure of it.
- **"Completed" is not a stored status.** A confirmed reservation whose end time has passed is simply in the past. Storing it would require a background job to keep it up to date.
- **Authorization data is read from the database on every request**, not from the token (see [section 8](#8-authentication-and-authorization)).
- **One router-level guard for administration.** Every route under `/api/v1/admin` inherits the admin check, and a test enumerates all admin routes from the OpenAPI schema to prove that each one rejects anonymous and student callers.

## 5. Directory structure

```
campusbook/
├── app/
│   ├── main.py              # application factory, router wiring, static frontend
│   ├── config.py            # settings read from environment variables
│   ├── database.py          # engine, session dependency, constraint naming convention
│   ├── models.py            # SQLAlchemy models: users, resources, reservations
│   ├── schemas.py           # Pydantic request and response models
│   ├── security.py          # Argon2 hashing, JWT creation and validation
│   ├── dependencies.py      # current user, admin guard, pagination parameters
│   ├── errors.py            # domain exceptions and the JSON error format
│   ├── pagination.py        # pagination helper
│   ├── cli.py               # create-admin and seed commands
│   ├── routers/             # HTTP layer: auth, users, resources, reservations, admin
│   └── services/            # business rules and transactions
├── frontend/
│   ├── index.html
│   ├── css/styles.css
│   └── js/                  # app.js (router), views.js (pages), api.js, dom.js
├── migrations/              # Alembic environment and versions
├── tests/                   # pytest suite
├── scripts/
│   └── overlap_experiment.py  # demonstrates why the row lock exists (section 9)
├── .github/workflows/ci.yml # lint, migrate, test, Docker smoke test
├── Dockerfile
├── docker-compose.yml
├── alembic.ini
├── pyproject.toml
├── .env.example
├── .gitignore
├── .dockerignore
├── LICENSE
└── README.md
```

## 6. Database schema

```mermaid
erDiagram
    USERS ||--o{ RESERVATIONS : makes
    RESOURCES ||--o{ RESERVATIONS : "is booked through"

    USERS {
        uuid id PK
        varchar email UK "stored lowercase"
        varchar full_name
        varchar password_hash "Argon2id"
        varchar role "student or admin"
        boolean is_active
        timestamptz created_at
        timestamptz updated_at
    }
    RESOURCES {
        uuid id PK
        varchar name UK
        text description
        varchar type "study_room, computer_lab, meeting_room, equipment"
        varchar location
        integer capacity "nullable"
        varchar status "available, unavailable, retired"
        timestamptz created_at
        timestamptz updated_at
    }
    RESERVATIONS {
        uuid id PK
        uuid user_id FK
        uuid resource_id FK
        timestamptz starts_at
        timestamptz ends_at
        varchar status "confirmed or cancelled"
        timestamptz created_at
    }
```

The schema is normalised: each fact is stored once, reservations reference users and resources by key, and derived information (such as whether a reservation is in the past or still cancellable) is computed rather than stored. All timestamps are `timestamptz` and are stored and returned in UTC.

**Constraints and what they protect**

| Constraint | Table | Purpose |
|---|---|---|
| `uq_users_email` | users | One account per email address |
| `ck_users_email_lowercase` | users | Emails are stored lowercase, which makes the uniqueness check case-insensitive |
| `ck_users_role` | users | Role is `student` or `admin` |
| `uq_resources_name` | resources | Resource names are unique |
| `ck_resources_capacity_positive` | resources | Capacity, when given, is greater than zero |
| `ck_resources_type`, `ck_resources_status` | resources | Only known types and statuses |
| `fk_reservations_user_id_users`, `fk_reservations_resource_id_resources` | reservations | References must exist; `ON DELETE RESTRICT` keeps history intact |
| `ck_reservations_time_order` | reservations | `ends_at` is after `starts_at` |
| `ck_reservations_status` | reservations | Status is `confirmed` or `cancelled` |
| **`excl_reservations_no_overlap`** | reservations | **No two confirmed reservations of one resource overlap** (section 9) |

**Indexes** (besides primary keys and the unique constraints above): `ix_resources_status_type` for browsing and filtering, `ix_reservations_user_id_starts_at` for a user's history, `ix_reservations_resource_id_starts_at` for a resource's schedule and for the admin filters, and the GiST index that backs the exclusion constraint.

## 7. API documentation

- Base path: `/api/v1`. Paths below are relative to it and have no trailing slash.
- Interactive documentation is generated by FastAPI at `/docs` (Swagger UI) and `/redoc`. Their pages load their JavaScript from a public CDN, so they need an internet connection. Use **Authorize** in Swagger UI and paste an access token to try protected endpoints.
- Requests and responses are JSON. Timestamps are ISO 8601; requests must include a timezone offset (`Z` or `+01:00`), and responses are in UTC.
- Lists are paginated with `page` (from 1) and `page_size` (1 to 100, default 20) and return `{"items": [...], "total": n, "page": n, "page_size": n}`.

### Endpoints

| Method | Path | Access | Description |
|---|---|---|---|
| POST | `/auth/register` | Public | Create a `STUDENT` account (201) |
| POST | `/auth/login` | Public | Exchange email and password for an access token |
| GET | `/users/me` | Signed-in user | Own profile |
| PATCH | `/users/me` | Signed-in user | Update `full_name` |
| GET | `/resources` | Signed-in user | Browse **available** resources. Filters: `type`, `search`, `min_capacity` |
| GET | `/resources/{id}` | Signed-in user | Resource details (retired resources return 404 to students) |
| GET | `/resources/{id}/schedule` | Signed-in user | Start and end of current and upcoming bookings, without user information |
| POST | `/reservations` | Signed-in user | Create a reservation (201) |
| GET | `/reservations` | Signed-in user | Own reservations, newest first. Filter: `status` |
| GET | `/reservations/{id}` | Owner or admin | One reservation; anyone else gets 404 |
| POST | `/reservations/{id}/cancel` | Owner | Cancel a confirmed reservation that has not started |
| GET | `/admin/users` | Admin | List users |
| PATCH | `/admin/users/{id}` | Admin | Change `role` or `is_active` |
| GET | `/admin/resources` | Admin | All resources, including unavailable and retired. Filters: `status`, `type`, `search`, `min_capacity` |
| POST | `/admin/resources` | Admin | Create a resource (201) |
| PATCH | `/admin/resources/{id}` | Admin | Partial update; `status` may be `available` or `unavailable` |
| DELETE | `/admin/resources/{id}` | Admin | Retire a resource and cancel its upcoming reservations (204) |
| GET | `/admin/reservations` | Admin | All reservations. Filters: `resource_id`, `user_id`, `status` |
| PATCH | `/admin/reservations/{id}` | Admin | Set `status` to `confirmed` (reinstate) or `cancelled` |
| GET | `/health` | Public | Checks that the API can reach the database |

### Errors

Every error uses one shape:

```json
{
  "error": {
    "code": "time_slot_taken",
    "message": "This time slot overlaps an existing reservation"
  }
}
```

Validation errors (422) add a `details` list of `{"field", "message"}` objects. The `code` is stable and intended for programs; the `message` is intended for people.

| Status | `code` values |
|---|---|
| 401 | `not_authenticated`, `invalid_token`, `invalid_credentials` |
| 403 | `forbidden` |
| 404 | `not_found` |
| 409 | `email_taken`, `name_taken`, `time_slot_taken`, `resource_unavailable`, `user_inactive`, `already_cancelled`, `already_started`, `already_ended`, `self_modification` |
| 422 | `validation_error`, `start_in_past`, `duration_too_long`, `too_far_ahead` |

### Behaviour worth knowing

- **Another user's reservation returns 404, not 403**, so the API does not reveal which identifiers exist.
- **Request bodies reject unknown fields.** Sending `"role": "admin"` to the registration endpoint is a 422, not a silently ignored field.
- **Retiring a resource or deactivating a user cancels their upcoming reservations** in the same transaction. Reservations already in progress are left alone.
- **Reinstating a cancelled reservation** goes through the same checks as a new booking, so it fails with `time_slot_taken` if someone else has taken the slot in the meantime.
- **An administrator cannot change their own role or status**, which prevents accidental lock-out.

## 8. Authentication and authorization

**Passwords.** Passwords are hashed with Argon2id (argon2-cffi, library-recommended parameters) and are never stored or returned in plain text. Passwords must be 8 to 128 characters. When a login is attempted for an unknown email, a dummy hash is verified anyway so that both failure cases take similar time and return the same response.

**Tokens.** A successful login returns a signed JWT (HS256) containing the user id (`sub`), the issue time (`iat`) and an expiry (`exp`, 60 minutes by default). The signing key comes from the `SECRET_KEY` environment variable, which must be at least 32 characters; the application refuses to start without it. Clients send the token as `Authorization: Bearer <token>`.

**The token carries identity only, not permissions.** On every request the user is loaded from the database and their current `role` and `is_active` values are used. The cost is one primary-key lookup per request; the benefit is that promoting or deactivating a user takes effect immediately, even for tokens that were issued earlier.

**Roles.**

| Role | Can do |
|---|---|
| `STUDENT` | Browse resources, manage their own profile, create, view and cancel their own reservations |
| `ADMIN` | Everything above, plus everything under `/api/v1/admin` |

Registration always creates a `STUDENT`. The first administrator is created from the command line (see [section 12](#12-docker-setup)), and existing administrators can promote other users through the admin API.

**Authorization checks.** The admin router declares the admin check once for all of its routes. Ownership checks for reservations live in the service layer: a user who is not the owner (and not an admin) receives 404, and cancellation is restricted to the owner.

## 9. How double bookings are prevented

**The rule:** two *confirmed* reservations for the same resource may not overlap in time. A reservation covers the half-open interval `[starts_at, ends_at)`, so one ending at 12:00 and another starting at 12:00 do not conflict.

### Layer 1: a database constraint (the guarantee)

The rule is enforced by PostgreSQL itself, using an exclusion constraint:

```sql
ALTER TABLE reservations ADD CONSTRAINT excl_reservations_no_overlap
EXCLUDE USING gist (
    resource_id WITH =,
    tstzrange(starts_at, ends_at, '[)') WITH &&
) WHERE (status = 'confirmed');
```

Read it as: *among confirmed rows, no two may have the same `resource_id` and overlapping time ranges.* The `'[)'` makes the range half-open, and the `WHERE` clause means cancelled reservations do not block anything. The `btree_gist` extension (enabled in the migration) lets a GiST index compare the UUID with `=`.

Because the database checks the rule against every committed and in-flight row, it holds no matter how many application processes are running, what order requests arrive in, or whether a future code path forgets to check. The application never checks availability first; it just inserts and handles the result:

```python
try:
    db.commit()
except IntegrityError as error:
    db.rollback()
    if violated_constraint(error) == OVERLAP_CONSTRAINT:
        raise ConflictError("This time slot overlaps an existing reservation", ...)
    raise
```

A "check, then insert" approach would be wrong here, because two requests can both pass the check before either inserts.

### Layer 2: a row lock on the resource (clean behaviour under contention)

Before inserting, the booking transaction locks the resource's row with `SELECT ... FOR NO KEY UPDATE`. Bookings for one resource therefore queue up behind one another, and each runs its insert and constraint check alone. This does two things:

1. **It avoids spurious deadlock errors.** When two transactions insert conflicting rows at the same instant, PostgreSQL can abort one of them with a *deadlock detected* error instead of a clean exclusion violation, which would surface as a 500. `scripts/overlap_experiment.py` demonstrates this: eight connections race for one slot, 400 times over, with and without the lock. In three runs made while building the project, the constraint-only variant produced deadlock errors in two of the runs (35 and 7 out of 3,200 attempts), and the variant with the lock produced none in all three. Deadlocks are rare and timing-dependent, so a run may show none; in every run, exactly one insert per round succeeded either way, which is the constraint doing its job.
2. **It makes admin changes safe.** Retiring a resource, marking it unavailable or deactivating a user conflicts with the lock held by a booking in progress, so the admin operation waits for the booking to finish and then sees it. Without the lock, a booking could commit just after an admin retired the resource and its upcoming reservations had been cancelled.

All operations take locks in the same order (user, then resource, then reservation) so they cannot deadlock one another.

### Walkthrough of `POST /reservations`

1. Pydantic validates the body: timezone-aware datetimes, `ends_at` after `starts_at`.
2. The service checks the booking window: start in the future, maximum duration, maximum days ahead.
3. The transaction locks the user row (`FOR SHARE`) and the resource row (`FOR NO KEY UPDATE`), and re-reads both so it sees the latest committed values.
4. It checks that the resource exists and is `available`, and that the user is still active.
5. It inserts the reservation and commits. If the exclusion constraint rejects the insert, the transaction is rolled back and the API returns `409 time_slot_taken`.

### What the tests verify

- Overlap variants (partial, identical, contained, containing, an overlap of only 36 seconds, the same instant expressed in another timezone) are rejected; adjacent bookings on either side are accepted.
- Ten users booking the same slot simultaneously through a real HTTP server: exactly one 201 and nine 409s, repeated three times.
- Twelve simultaneous partially-overlapping requests: only valid, non-overlapping bookings exist afterwards.
- With the application bypassed entirely, the database rejects an overlapping insert, including one made while the first transaction is still uncommitted (so the constraint, not the lock, is what holds).
- Retiring a resource waits for a booking in progress and then cancels it.
- As a check on the tests themselves, removing the exclusion constraint from the migration made thirteen of them fail.

## 10. Installation

**Fastest route:** use Docker Compose, which needs no local Python or PostgreSQL ([section 12](#12-docker-setup)).

**Local development** (API and tests on your machine, PostgreSQL in a container):

Prerequisites: Python 3.12 or newer, Git, and Docker (or your own PostgreSQL 16 server).

```bash
git clone https://github.com/<your-username>/campusbook.git
cd campusbook

python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

cp .env.example .env               # then edit .env: set POSTGRES_PASSWORD and SECRET_KEY

docker compose up -d db            # starts PostgreSQL on localhost:5433
alembic upgrade head               # creates the tables
python -m app.cli seed             # optional: demo resources
python -m app.cli create-admin --email you@example.edu --name "Your Name"

uvicorn app.main:app --reload      # http://localhost:8000
```

Open `http://localhost:8000` for the frontend and `http://localhost:8000/docs` for the API documentation.

## 11. Environment variables

Copy `.env.example` to `.env`. The file is ignored by Git. Values can be set in `.env` or in the real environment (real environment variables win).

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `POSTGRES_USER` | Docker | `campusbook` | Database user created by the `db` container |
| `POSTGRES_PASSWORD` | Docker | none | Database password. Use letters and digits only: it is placed inside a URL |
| `POSTGRES_DB` | Docker | `campusbook` | Database name |
| `DB_PORT` | no | `5433` | Host port on which the `db` container is published (localhost only) |
| `SECRET_KEY` | **yes** | none | Signs JWTs; at least 32 characters. Generate one with `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `DATABASE_URL` | **yes** (outside Docker) | none | SQLAlchemy URL used by the API and Alembic. Docker Compose builds its own for the container |
| `TEST_DATABASE_URL` | for tests | none | Database the tests run against. Its name must end in `_test`, because the tests empty it |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | no | `60` | Lifetime of access tokens |
| `MAX_RESERVATION_HOURS` | no | `4` | Longest allowed reservation |
| `MAX_ADVANCE_DAYS` | no | `30` | How far ahead a reservation may end |

In `.env.example`, `DATABASE_URL` and `TEST_DATABASE_URL` are written in terms of the `POSTGRES_*` variables, so the password is set only once.

## 12. Docker setup

```bash
cp .env.example .env          # set POSTGRES_PASSWORD and SECRET_KEY
docker compose up --build
```

This starts two containers: `db` (PostgreSQL 16, with its data in a named volume) and `api`. The API container waits for the database to be healthy, applies any pending migrations, and then starts Uvicorn. The application is available at `http://localhost:8000`. Both ports are published on localhost only.

Create an administrator and some demo data in the running container:

```bash
docker compose exec api python -m app.cli create-admin --email you@example.edu --name "Your Name"
docker compose exec api python -m app.cli seed
```

`create-admin` prompts for the password. For scripts, set `ADMIN_PASSWORD` in the environment instead. The command refuses to reuse an email that already has an account.

Stop the containers with `docker compose down`. Add `--volumes` to also delete the database.

### Demonstrating the project

1. Start the stack, create an administrator and seed the demo resources as above.
2. Open `http://localhost:8000` and register a student account.
3. Open a resource, choose a time and reserve it. The timeline shows the booked block.
4. In a second browser (or a private window), register another account and try an overlapping time: the API answers `409` and the page shows the message. Try the time immediately after: it is accepted.
5. Open `http://localhost:8000/docs`, log in as the administrator through `POST /auth/login`, press **Authorize**, and try the `/admin` endpoints.
6. To see the database layer at work, run `python scripts/overlap_experiment.py` (it needs the local development setup and a `_test` database, see section 14).

## 13. Database migrations

Schema changes are managed with Alembic. The initial migration is `migrations/versions/0001_initial_schema.py`.

```bash
alembic upgrade head                              # apply all migrations
alembic downgrade -1                              # undo the latest one
alembic current                                   # show the applied revision
alembic revision --autogenerate -m "describe it"  # draft a migration from model changes
alembic check                                     # fail if models and migrations disagree
```

Always read an autogenerated migration before applying it. Alembic cannot detect changes to the exclusion constraint, which is written as plain SQL in the initial migration, so any change to it must be written by hand. The test suite runs `alembic check` and builds its schema from the real migrations, so a model change without a matching migration fails the tests.

## 14. Running the tests

The tests need a PostgreSQL database whose name ends in `_test`; the suite empties it between tests and refuses to run against any other name.

```bash
docker compose up -d db
docker compose exec db createdb -U campusbook campusbook_test    # once
pytest
```

`TEST_DATABASE_URL` is read from `.env` (see `.env.example`). At the start of a session the suite migrates the test database from scratch using Alembic, and every test then starts with empty tables, so tests do not depend on execution order.

Linting and formatting:

```bash
ruff check .
ruff format --check .
```

**What is covered**

| File | Covers |
|---|---|
| `test_auth.py` | Registration, duplicate and case-insensitive emails, rejected privileged fields, input validation, login, identical failure responses, deactivated users, missing, forged, expired and malformed tokens |
| `test_users.py` | Profile update, protected fields |
| `test_resources.py` | Admin creation, unique names, validation, partial updates, visibility rules, filtering, wildcard characters in search, pagination limits, retiring, the schedule endpoint |
| `test_reservations.py` | Successful booking, time-range and booking-window rules, overlaps and adjacency, timezones, unavailable and missing resources, cancellation, other users' reservations, history |
| `test_admin.py` | Every admin route rejects anonymous and student callers, user management, filters, cancelling and reinstating |
| `test_concurrency.py` | Simultaneous bookings through a real HTTP server, the constraint without any locks, retirement racing a booking |
| `test_database.py` | Constraints enforced by the database itself, and models matching the migrations |
| `test_app.py` | Error format for unknown routes, health check, frontend files |

The CI workflow (`.github/workflows/ci.yml`) runs on every push to `main` and every pull request: it installs the project, runs Ruff, applies the migrations, runs `alembic check`, and runs the tests against a PostgreSQL 16 service container. A second job builds the Docker image, starts the full Compose stack and registers and logs in a user through the running container.

## 15. Example requests and responses

The responses below were captured from a running instance. Identifiers and timestamps will differ on your machine. Replace the date with a day in the future.

```bash
BASE=http://localhost:8000/api/v1
```

**Register**

```bash
curl -s -X POST $BASE/auth/register -H 'Content-Type: application/json' \
  -d '{"email":"amina@example.edu","full_name":"Amina Benali","password":"correct-horse-battery"}'
```

```json
{
  "id": "557810d9-9c98-40d9-a420-4ba7d9756821",
  "email": "amina@example.edu",
  "full_name": "Amina Benali",
  "role": "student",
  "is_active": true,
  "created_at": "2026-12-15T07:45:18.382468Z"
}
```

**Trying to register as an administrator**

```bash
curl -s -X POST $BASE/auth/register -H 'Content-Type: application/json' \
  -d '{"email":"m@example.edu","full_name":"Mallory","password":"correct-horse-battery","role":"admin"}'
```

```json
{
  "error": {
    "code": "validation_error",
    "message": "Request validation failed",
    "details": [{"field": "role", "message": "Extra inputs are not permitted"}]
  }
}
```

**Log in**

```bash
curl -s -X POST $BASE/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"amina@example.edu","password":"correct-horse-battery"}'
```

```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIs…",
  "token_type": "bearer",
  "expires_in": 3600
}
```

```bash
TOKEN=<paste the access_token value>
```

**Browse resources with filters**

```bash
curl -s "$BASE/resources?type=study_room&min_capacity=5" -H "Authorization: Bearer $TOKEN"
```

```json
{
  "items": [
    {
      "id": "ee9c186b-0d07-4553-88fe-28ba37662cc8",
      "name": "Study Room A",
      "location": "Library, floor 2",
      "description": "Whiteboard and screen.",
      "type": "study_room",
      "capacity": 6,
      "status": "available",
      "created_at": "2026-12-15T07:45:15.974681Z",
      "updated_at": "2026-12-15T07:45:15.974681Z"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20
}
```

**Create a reservation (10:00 to 12:00 UTC)**

```bash
curl -s -X POST $BASE/reservations -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"resource_id":"ee9c186b-0d07-4553-88fe-28ba37662cc8","starts_at":"2026-12-16T10:00:00Z","ends_at":"2026-12-16T12:00:00Z"}'
```

```json
{
  "id": "eee606ba-cf9d-4763-af54-ac3dff11e5f2",
  "user_id": "557810d9-9c98-40d9-a420-4ba7d9756821",
  "resource": {
    "id": "ee9c186b-0d07-4553-88fe-28ba37662cc8",
    "name": "Study Room A",
    "location": "Library, floor 2"
  },
  "starts_at": "2026-12-16T10:00:00Z",
  "ends_at": "2026-12-16T12:00:00Z",
  "status": "confirmed",
  "created_at": "2026-12-15T07:45:18.591484Z",
  "is_cancellable": true
}
```

**An overlapping request (11:00 to 13:00) is rejected**

```json
{
  "error": {
    "code": "time_slot_taken",
    "message": "This time slot overlaps an existing reservation"
  }
}
```

The status is `409`. A request for 12:00 to 13:00 on the same resource is accepted (`201`).

**An end time before the start time**

```json
{
  "error": {
    "code": "validation_error",
    "message": "Request validation failed",
    "details": [{"field": "body", "message": "ends_at must be after starts_at"}]
  }
}
```

**A student calling an admin endpoint** (`GET /admin/users`, status `403`)

```json
{
  "error": {
    "code": "forbidden",
    "message": "Administrator access required"
  }
}
```

**Cancel a reservation** (`POST /reservations/{id}/cancel`, status `200`)

```json
{
  "id": "eee606ba-cf9d-4763-af54-ac3dff11e5f2",
  "user_id": "557810d9-9c98-40d9-a420-4ba7d9756821",
  "resource": {
    "id": "ee9c186b-0d07-4553-88fe-28ba37662cc8",
    "name": "Study Room A",
    "location": "Library, floor 2"
  },
  "starts_at": "2026-12-16T10:00:00Z",
  "ends_at": "2026-12-16T12:00:00Z",
  "status": "cancelled",
  "created_at": "2026-12-15T07:45:18.591484Z",
  "is_cancellable": false
}
```

## 16. Screenshots

> **Placeholders.** No screenshots are committed yet. To add them, run the application, capture each screen, save the images in `docs/screenshots/` using the file names below and replace the placeholder lines with image links, for example `![Resource list](docs/screenshots/resources.png)`.

| Screen | File name | Status |
|---|---|---|
| Landing page (signed out) | `docs/screenshots/landing.png` | *placeholder, not captured yet* |
| Resource list with filters | `docs/screenshots/resources.png` | *placeholder, not captured yet* |
| Resource details with the day timeline and booking form | `docs/screenshots/resource-detail.png` | *placeholder, not captured yet* |
| Conflict message after an overlapping booking attempt | `docs/screenshots/conflict.png` | *placeholder, not captured yet* |
| My reservations | `docs/screenshots/reservations.png` | *placeholder, not captured yet* |
| Swagger UI (`/docs`) | `docs/screenshots/api-docs.png` | *placeholder, not captured yet* |

## 17. Frontend

The frontend is a small single-page app made of plain files: `frontend/index.html`, one stylesheet and four ES modules. FastAPI serves it from `/` and `/static`. It has no framework, no build step and no dependencies.

- **Pages:** landing/dashboard, resource list with filters, resource details with a booking form and a one-day timeline, sign in, register, and "My reservations". Routing uses the URL hash (`#/resources`).
- **The timeline** shows the booked parts of the chosen day and previews the selected slot. It is only a display: the server alone decides whether a booking is valid, and the page shows the server's own error message.
- **No business logic.** Rules such as the booking window, overlap checks, ownership and whether a reservation can still be cancelled (`is_cancellable`) all come from the API.
- **Security:** API data is inserted into the page as text nodes, never as HTML, so it cannot inject markup. The access token is kept in `sessionStorage`, so it is forgotten when the tab closes. Because any script on the page can read `sessionStorage`, a production deployment should add a Content-Security-Policy header.
- Times are entered and shown in the browser's local timezone and sent to the API as UTC.
- The frontend has no automated tests.

## 18. Known limitations

- **Authentication is minimal.** There is one short-lived access token and no refresh tokens. A stolen token of an active user stays valid until it expires. There is no logout on the server, no rate limiting or lockout on login, no email verification and no password reset.
- **Booking rules are simple.** There are no per-user booking quotas, opening hours, recurring reservations or approval workflow, and nothing stops one user booking two resources for the same time.
- **No campus timezone.** Times are stored in UTC, and the frontend uses the browser's timezone.
- **No administration interface.** Administrators use the API (through `/docs`) or the command line.
- **Throughput has not been measured.** The synchronous stack is limited by the thread pool and the default connection pool, which is ample for a small system but untested under load.
- **Migrations run when the container starts**, which is fine for a single instance; with several replicas they should run as a separate step.
- **Not hardened for production.** There is no TLS termination, security-headers configuration, structured logging, monitoring or backup strategy, and the Compose file is meant for local use.

## 19. Future improvements

- Refresh tokens with revocation, login rate limiting, email verification and password reset.
- Per-user limits on active reservations. This is less trivial than it sounds: the count-then-insert step needs a lock (for example on the user row) to stay correct under concurrency.
- Opening hours per resource, recurring reservations, and a waiting list or approval step for scarce resources.
- Email or calendar notifications, and calendar export (iCalendar).
- A small admin interface in the frontend.
- A Content-Security-Policy and other security headers, plus structured logging and basic metrics.
- Coverage reporting in CI, and automated browser tests for the frontend.
- Cursor-based pagination for large reservation tables.

## 20. License

Released under the [MIT License](LICENSE).
