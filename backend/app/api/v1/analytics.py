"""Analytics summary endpoint."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.app.core.security import verify_read_api_key
from backend.app.models.database import get_db
from backend.app.schemas.telemetry import AnalyticsSummaryOut
from backend.app.services.analytics_service import compute_analytics_summary

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/summary", response_model=AnalyticsSummaryOut, dependencies=[Depends(verify_read_api_key)])
def get_analytics_summary(
    device_id: str | None = Query(default=None),
    start_time: datetime | None = Query(default=None),
    end_time: datetime | None = Query(default=None),
    db: Session = Depends(get_db),
) -> AnalyticsSummaryOut:
    """Return aggregate statistical summaries for historical readings."""
    return compute_analytics_summary(
        db=db,
        device_id=device_id,
        start_time=start_time,
        end_time=end_time,
    )
