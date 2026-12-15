from pathlib import Path

from fastapi import APIRouter, FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.config import get_settings
from app.dependencies import DbSession
from app.errors import register_error_handlers
from app.routers import admin, auth, reservations, resources, users

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


def create_app() -> FastAPI:
    get_settings()  # fail at startup, not on the first request, if configuration is missing
    app = FastAPI(
        title="CampusBook API",
        version="0.1.0",
        description="Book university study rooms, labs, meeting rooms and equipment.",
    )
    register_error_handlers(app)

    api = APIRouter(prefix="/api/v1")
    for module in (auth, users, resources, reservations, admin):
        api.include_router(module.router)

    @api.get("/health", tags=["health"])
    def health(db: DbSession) -> dict[str, str]:
        db.execute(text("SELECT 1"))
        return {"status": "ok"}

    app.include_router(api)

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(FRONTEND_DIR / "index.html")

    app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")
    return app


app = create_app()
