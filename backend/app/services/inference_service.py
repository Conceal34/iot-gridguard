"""Background ML inference service bridging FastAPI ingestion and `ml/` models."""

from __future__ import annotations

from datetime import timedelta, timezone
import json
import logging
from pathlib import Path
import threading
from typing import Any

import numpy as np
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.models.database import session_scope
from backend.app.models.tables import AnomalyEvent, InferenceResult, ModelVersion, SensorReading
from ml.models.inference import GridGuardInferenceEngine

logger = logging.getLogger(__name__)

_engine_cache: GridGuardInferenceEngine | None = None
_engine_paths: tuple[str, str] | None = None
_engine_lock = threading.Lock()


def get_inference_engine() -> GridGuardInferenceEngine:
    """Return cached `GridGuardInferenceEngine`, reloading if configured paths changed."""
    global _engine_cache, _engine_paths
    settings = get_settings()
    paths = (settings.if_model_path, settings.rf_model_path)
    with _engine_lock:
        if _engine_cache is None or _engine_paths != paths:
            if_path = Path(settings.if_model_path) if settings.if_model_path else None
            rf_path = Path(settings.rf_model_path) if settings.rf_model_path else None
            _engine_cache = GridGuardInferenceEngine(if_model_path=if_path, rf_model_path=rf_path)
            _engine_paths = paths
        return _engine_cache


def reset_inference_engine_cache() -> None:
    """Clear cached inference engine (used when models are reloaded or in tests)."""
    global _engine_cache, _engine_paths
    with _engine_lock:
        _engine_cache = None
        _engine_paths = None


def _upsert_model_version(db: Session, bundle: dict[str, Any] | None, artifact_path: str) -> bool:
    if bundle is None:
        return False
    version = str(bundle["model_version"])
    existing = db.scalar(select(ModelVersion).where(ModelVersion.model_version == version))
    if existing is not None:
        return False
    db.add(
        ModelVersion(
            model_name=str(bundle.get("model_type", "UnknownModel")),
            model_version=version,
            experimental=bool(bundle.get("experimental", True)),
            training_samples=int(bundle.get("training_samples", 0)),
            metrics_json=json.dumps(bundle.get("hyperparameters", {})),
            artifact_path=artifact_path,
        )
    )
    return True


def sync_model_versions(db: Session) -> None:
    """Record active ML model metadata into `model_versions` if not already present."""
    engine = get_inference_engine()
    settings = get_settings()
    added_if = _upsert_model_version(db, engine.if_bundle, settings.if_model_path)
    added_rf = _upsert_model_version(db, engine.rf_bundle, settings.rf_model_path)
    if added_if or added_rf:
        db.commit()


def _enrich_with_window_context(db: Session, reading: SensorReading) -> dict[str, Any]:
    """Compute lightweight 10s/30s context from recent valid DB readings for the device."""
    ts = reading.timestamp
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)

    window_start = ts - timedelta(seconds=30)
    history = list(
        db.scalars(
            select(SensorReading)
            .where(
                SensorReading.device_id == reading.device_id,
                SensorReading.data_quality == "VALID",
                SensorReading.timestamp >= window_start,
                SensorReading.timestamp <= ts,
            )
            .order_by(SensorReading.timestamp.asc())
        ).all()
    )

    cutoff_10s = ts - timedelta(seconds=10)
    w10 = []
    valid_history = []
    for h in history:
        hts = h.timestamp.replace(tzinfo=timezone.utc) if h.timestamp.tzinfo is None else h.timestamp
        if h.voltage is not None and h.power is not None:
            valid_history.append((hts, h.voltage, h.current or 0.0, h.power))
            if hts > cutoff_10s:
                w10.append((hts, h.voltage, h.current or 0.0, h.power))

    payload: dict[str, Any] = {
        "device_id": reading.device_id,
        "ok": reading.ok,
        "event": reading.event,
        "data_quality": reading.data_quality,
        "voltage": reading.voltage,
        "current": reading.current,
        "power": reading.power,
        "frequency": reading.frequency,
        "power_factor": reading.power_factor,
    }

    if len(valid_history) >= 2:
        prev_ts, _pv, prev_c, prev_p = valid_history[-2]
        cur_ts, _cv, cur_c, cur_p = valid_history[-1]
        dt_1 = (cur_ts - prev_ts).total_seconds()
        if dt_1 > 0.0:
            payload["current_roc_1step"] = float((cur_c - prev_c) / dt_1)
            payload["power_roc_1step"] = float((cur_p - prev_p) / dt_1)

    if len(w10) >= 2:
        dt_10 = max(0.001, (w10[-1][0] - w10[0][0]).total_seconds())
        payload["w10s_voltage_std"] = float(np.std([x[1] for x in w10]))
        payload["w10s_current_mean"] = float(np.mean([x[2] for x in w10]))
        payload["w10s_power_mean"] = float(np.mean([x[3] for x in w10]))
        payload["w10s_power_std"] = float(np.std([x[3] for x in w10]))
        payload["w10s_voltage_roc"] = float((w10[-1][1] - w10[0][1]) / dt_10)
        payload["w10s_current_roc"] = float((w10[-1][2] - w10[0][2]) / dt_10)
        payload["w10s_power_roc"] = float((w10[-1][3] - w10[0][3]) / dt_10)

    if history:
        powers = [h.power for h in history if h.power is not None]
        currents = [h.current for h in history if h.current is not None]
        if powers:
            payload["w30s_power_mean"] = float(np.mean(powers))
        if currents:
            payload["w30s_current_mean"] = float(np.mean(currents))

    return payload


def run_inference_for_reading_ids(reading_ids: list[int]) -> None:
    """Background task evaluating inserted readings and logging any anomaly/sensor events."""
    if not reading_ids:
        return

    engine = get_inference_engine()
    try:
        with session_scope() as db:
            sync_model_versions(db)
            readings = list(
                db.scalars(
                    select(SensorReading)
                    .where(SensorReading.id.in_(reading_ids))
                    .order_by(SensorReading.timestamp.asc())
                ).all()
            )
            for reading in readings:
                already_done = db.scalar(
                    select(InferenceResult.id).where(InferenceResult.reading_id == reading.id)
                )
                if already_done is not None:
                    continue

                enriched = _enrich_with_window_context(db, reading)
                res = engine.predict_one(enriched)

                db.add(
                    InferenceResult(
                        reading_id=reading.id,
                        device_id=reading.device_id,
                        is_anomaly=res.is_anomaly,
                        sensor_fault=res.sensor_fault,
                        anomaly_score=res.anomaly_score,
                        event_category=res.event_category,
                        detection_method=res.detection_method,
                        model_version=res.model_version,
                        experimental=res.experimental,
                        explanation=res.explanation,
                    )
                )

                if res.is_anomaly or res.sensor_fault:
                    details = json.dumps(
                        {
                            "triggered_rules": list(res.triggered_rules),
                            "feature_contributions": list(res.feature_contributions),
                        }
                    )
                    db.add(
                        AnomalyEvent(
                            reading_id=reading.id,
                            device_id=reading.device_id,
                            event_timestamp=reading.timestamp,
                            event_category=res.event_category,
                            detection_method=res.detection_method,
                            severity=res.severity,
                            anomaly_score=res.anomaly_score,
                            model_version=res.model_version,
                            explanation=res.explanation,
                            details_json=details,
                        )
                    )
    except Exception:
        logger.exception("Background ML inference failed for reading_ids=%s", reading_ids)
