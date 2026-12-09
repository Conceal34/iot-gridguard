"""Anomaly event listing and experimental label confirmation endpoints."""

from __future__ import annotations

from datetime import datetime
import json

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from backend.app.core.rate_limit import enforce_rate_limit
from backend.app.core.security import verify_api_key, verify_read_api_key
from backend.app.models.database import get_db
from backend.app.models.tables import AnomalyEvent, SensorReading
from backend.app.schemas.telemetry import (
    AnomalyEventOut,
    ConfirmLabelIn,
    FeatureContributionOut,
    ReadingOut,
)

router = APIRouter(prefix="/anomalies", tags=["anomalies"])


def _serialize_anomaly(event: AnomalyEvent, reading: SensorReading | None) -> AnomalyEventOut:
    triggered_rules: list[str] = []
    contributions: list[FeatureContributionOut] = []
    if event.details_json:
        try:
            parsed = json.loads(event.details_json)
            triggered_rules = list(parsed.get("triggered_rules", []))
            contributions = [
                FeatureContributionOut(**c) for c in parsed.get("feature_contributions", [])
            ]
        except (ValueError, TypeError):
            pass

    return AnomalyEventOut(
        id=event.id,
        reading_id=event.reading_id,
        device_id=event.device_id,
        event_timestamp=event.event_timestamp,
        event_category=event.event_category,
        detection_method=event.detection_method,
        severity=event.severity,
        anomaly_score=event.anomaly_score,
        model_version=event.model_version,
        confirmed_label=event.confirmed_label,
        explanation=event.explanation,
        triggered_rules=triggered_rules,
        feature_contributions=contributions,
        supporting_reading=ReadingOut.model_validate(reading) if reading is not None else None,
    )


@router.get("", response_model=list[AnomalyEventOut], dependencies=[Depends(verify_read_api_key)])
def list_anomalies(
    device_id: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    start_time: datetime | None = Query(default=None),
    end_time: datetime | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> list[AnomalyEventOut]:
    """Retrieve detected anomaly and sensor fault events ordered most recent first."""
    stmt = select(AnomalyEvent)
    if device_id:
        stmt = stmt.where(AnomalyEvent.device_id == device_id)
    if severity:
        stmt = stmt.where(AnomalyEvent.severity == severity.lower())
    if start_time:
        stmt = stmt.where(AnomalyEvent.event_timestamp >= start_time)
    if end_time:
        stmt = stmt.where(AnomalyEvent.event_timestamp <= end_time)

    rows = list(
        db.scalars(
            stmt.order_by(desc(AnomalyEvent.event_timestamp), desc(AnomalyEvent.id)).limit(limit)
        ).all()
    )
    reading_ids = [r.reading_id for r in rows]
    readings_by_id: dict[int, SensorReading] = {}
    if reading_ids:
        readings_by_id = {
            sr.id: sr
            for sr in db.scalars(select(SensorReading).where(SensorReading.id.in_(reading_ids))).all()
        }
    return [_serialize_anomaly(r, readings_by_id.get(r.reading_id)) for r in rows]


@router.post(
    "/{event_id}/label",
    response_model=AnomalyEventOut,
    dependencies=[Depends(verify_api_key), Depends(enforce_rate_limit)],
)
def confirm_event_label(
    event_id: int,
    payload: ConfirmLabelIn,
    db: Session = Depends(get_db),
) -> AnomalyEventOut:
    """Attach a human-confirmed experimental label without overwriting model predictions."""
    event = db.scalar(select(AnomalyEvent).where(AnomalyEvent.id == event_id))
    if event is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Anomaly event {event_id} not found.",
        )

    event.confirmed_label = payload.confirmed_label
    reading = db.scalar(select(SensorReading).where(SensorReading.id == event.reading_id))
    if reading is not None:
        reading.event_label = payload.confirmed_label
    db.commit()
    db.refresh(event)
    return _serialize_anomaly(event, reading)
