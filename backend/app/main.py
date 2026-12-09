"""GridGuard FastAPI application entrypoint."""

from __future__ import annotations

from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.app.api.v1.router import api_v1_router
from backend.app.core.config import get_settings
from backend.app.core.logging import configure_backend_logging
from backend.app.models.database import Base, get_engine, session_scope
from backend.app.services.inference_service import sync_model_versions

logger = logging.getLogger(__name__)
FRONTEND_DIST_DIR = Path(__file__).resolve().parents[2] / "frontend" / "dist"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize logging, ensure schema exists in dev, and sync ML model metadata."""
    settings = get_settings()
    configure_backend_logging(settings.log_level)
    engine = get_engine()
    # In production PostgreSQL, Alembic manages migrations; create_all acts as safe dev fallback.
    if settings.database_url.startswith("sqlite"):
        Base.metadata.create_all(bind=engine)
    try:
        with session_scope() as db:
            sync_model_versions(db)
    except Exception:
        logger.warning("Skipping initial model_versions sync until database migrations are applied.")
    yield


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        openapi_url=f"{settings.api_v1_prefix}/openapi.json",
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )
    origins = settings.cors_origins_list
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=(origins != ["*"]),
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(api_v1_router, prefix=settings.api_v1_prefix)

    assets_dir = FRONTEND_DIST_DIR / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    index_html = FRONTEND_DIST_DIR / "index.html"
    if index_html.is_file():
        @app.get("/", include_in_schema=False)
        def serve_spa_root() -> FileResponse:
            return FileResponse(index_html)

    return app


app = create_app()
