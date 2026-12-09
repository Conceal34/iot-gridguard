"""Telemetry ingestion and historical query endpoints."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from backend.app.core.rate_limit import enforce_rate_limit
from backend.app.core.security import verify_api_key, verify_read_api_key
from backend.app.models.database import get_db
from backend.app.models.tables import InferenceResult, SensorReading
from backend.app.schemas.telemetry import (
    BatchReadingsIn,
    InferenceSummaryOut,
    IngestResponse,
    LatestReadingOut,
    ReadingOut,
    SingleReadingIn,
)
from backend.app.services.inference_service import run_inference_for_reading_ids
from backend.app.services.ingestion import ingest_readings

router = APIRouter(prefix="/readings", tags=["readings"])


@router.post(
    "",
    response_model=IngestResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verify_api_key), Depends(enforce_rate_limit)],
)
def ingest_single_reading(
    payload: SingleReadingIn,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> IngestResponse:
    """Ingest a single sensor reading and schedule non-blocking ML inference."""
    inserted_ids, dups = ingest_readings(db, payload.device_id, [payload])
    if inserted_ids:
        background_tasks.add_task(run_inference_for_reading_ids, inserted_ids)
    return IngestResponse(
        accepted=len(inserted_ids),
        duplicates_ignored=dups,
        reading_ids=inserted_ids,
        inference_scheduled=bool(inserted_ids),
    )


@router.post(
    "/batch",
    response_model=IngestResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verify_api_key), Depends(enforce_rate_limit)],
)
def ingest_batch_readings(
    payload: BatchReadingsIn,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> IngestResponse:
    """Ingest an ESP32 Wi-Fi telemetry batch idempotently and schedule inference."""
    inserted_ids, dups = ingest_readings(
        db=db,
        device_id=payload.device_id,
        items=payload.readings,
        sent_uptime_ms=payload.sent_uptime_ms,
        buffered_dropped=payload.buffered_dropped,
    )
    if inserted_ids:
        background_tasks.add_task(run_inference_for_reading_ids, inserted_ids)
    return IngestResponse(
        accepted=len(inserted_ids),
        duplicates_ignored=dups,
        reading_ids=inserted_ids,
        inference_scheduled=bool(inserted_ids),
    )


@router.get("/latest", response_model=LatestReadingOut, dependencies=[Depends(verify_read_api_key)])
def get_latest_reading(
    device_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> LatestReadingOut:
    """Return the most recent reading (optionally filtered by `device_id`)."""
    stmt = select(SensorReading)
    if device_id:
        stmt = stmt.where(SensorReading.device_id == device_id)
    row = db.scalar(stmt.order_by(desc(SensorReading.timestamp), desc(SensorReading.id)).limit(1))
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No sensor readings available yet.",
        )

    inf = db.scalar(select(InferenceResult).where(InferenceResult.reading_id == row.id))
    return LatestReadingOut(
        reading=ReadingOut.model_validate(row),
        inference=InferenceSummaryOut.model_validate(inf) if inf is not None else None,
    )


@router.get("/history", response_model=list[ReadingOut], dependencies=[Depends(verify_read_api_key)])
def get_readings_history(
    device_id: str | None = Query(default=None),
    data_quality: str | None = Query(default=None),
    start_time: datetime | None = Query(default=None),
    end_time: datetime | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[ReadingOut]:
    """Retrieve historical measurements filtered by device, quality, and UTC time range."""
    stmt = select(SensorReading)
    if device_id:
        stmt = stmt.where(SensorReading.device_id == device_id)
    if data_quality:
        stmt = stmt.where(SensorReading.data_quality == data_quality.upper())
    if start_time:
        stmt = stmt.where(SensorReading.timestamp >= start_time)
    if end_time:
        stmt = stmt.where(SensorReading.timestamp <= end_time)

    rows = list(
        db.scalars(
            stmt.order_by(desc(SensorReading.timestamp), desc(SensorReading.id))
            .offset(offset)
            .limit(limit)
        ).all()
    )
    # Return chronologically ascending for chart rendering.
    rows.reverse()
    return [ReadingOut.model_validate(r) for r in rows]
