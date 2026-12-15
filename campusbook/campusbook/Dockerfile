FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv

# Editable install: the app finds the frontend/ folder next to the source code.
COPY pyproject.toml README.md ./
COPY app ./app
RUN pip install -e .

COPY alembic.ini ./
COPY migrations ./migrations
COPY frontend ./frontend

RUN useradd --system --uid 10001 --create-home appuser
USER 10001

EXPOSE 8000

# Apply pending migrations, then start the server.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]
