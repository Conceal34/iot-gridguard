"""Aggregate statistical analytics service for historical telemetry."""

from __future__ import annotations

from datetime import datetime

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.models.tables import AnomalyEvent, SensorReading
from backend.app.schemas.telemetry import AnalyticsSummaryOut, MetricStatsOut


def _metric_stats(values: list[float | None]) -> MetricStatsOut:
    clean = [float(v) for v in values if v is not None]
    if not clean:
        return MetricStatsOut(count=0, mean=None, std=None, min=None, max=None)
    arr = np.asarray(clean, dtype=float)
    return MetricStatsOut(
        count=len(clean),
        mean=round(float(np.mean(arr)), 4),
        std=round(float(np.std(arr, ddof=0)), 4),
        min=round(float(np.min(arr)), 4),
        max=round(float(np.max(arr)), 4),
    )


def compute_analytics_summary(
    db: Session,
    device_id: str | None = None,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
) -> AnalyticsSummaryOut:
    """Compute descriptive statistics over persisted `sensor_readings` and `anomaly_events`."""
    stmt = select(
        SensorReading.data_quality,
        SensorReading.voltage,
        SensorReading.current,
        SensorReading.power,
        SensorReading.energy,
        SensorReading.frequency,
        SensorReading.power_factor,
    )
    anom_stmt = select(func.count(AnomalyEvent.id))

    if device_id:
        stmt = stmt.where(SensorReading.device_id == device_id)
        anom_stmt = anom_stmt.where(AnomalyEvent.device_id == device_id)
    if start_time:
        stmt = stmt.where(SensorReading.timestamp >= start_time)
        anom_stmt = anom_stmt.where(AnomalyEvent.event_timestamp >= start_time)
    if end_time:
        stmt = stmt.where(SensorReading.timestamp <= end_time)
        anom_stmt = anom_stmt.where(AnomalyEvent.event_timestamp <= end_time)

    rows = db.execute(stmt.order_by(SensorReading.timestamp.asc())).all()
    valid_rows = [r for r in rows if r.data_quality == "VALID"]
    sensor_err_count = sum(1 for r in rows if r.data_quality == "SENSOR_ERROR")
    anomaly_count = int(db.scalar(anom_stmt) or 0)

    energy_vals = [r.energy for r in valid_rows if r.energy is not None]
    energy_latest = round(float(energy_vals[-1]), 4) if energy_vals else None

    return AnalyticsSummaryOut(
        device_id=device_id,
        total_readings=len(rows),
        valid_readings=len(valid_rows),
        sensor_error_readings=sensor_err_count,
        anomaly_events_count=anomaly_count,
        voltage=_metric_stats([r.voltage for r in valid_rows]),
        current=_metric_stats([r.current for r in valid_rows]),
        power=_metric_stats([r.power for r in valid_rows]),
        energy_latest_kwh=energy_latest,
        frequency=_metric_stats([r.frequency for r in valid_rows]),
        power_factor=_metric_stats([r.power_factor for r in valid_rows]),
    )
