"""Backend health check endpoint."""

from __future__ import annotations

from datetime import datetime, timezone
import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.core.config import Settings, get_settings
from backend.app.models.database import get_db
from backend.app.services.inference_service import get_inference_engine

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


@router.get("/health")
def health_check(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    """Verify API responsiveness, database connectivity, and ML engine status."""
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        logger.exception("Health check database probe failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unreachable.",
        ) from exc

    ml_status = get_inference_engine().status()
    return {
        "status": "ok",
        "service": settings.app_name,
        "version": settings.app_version,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "database": "connected",
        "ml_isolation_forest_available": ml_status["isolation_forest"]["available"],
    }
