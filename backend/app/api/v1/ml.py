"""ML model status, recent predictions, and on-demand inference endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from backend.app.core.rate_limit import enforce_rate_limit
from backend.app.core.security import verify_api_key, verify_read_api_key
from backend.app.models.database import get_db
from backend.app.models.tables import InferenceResult, ModelVersion
from backend.app.schemas.telemetry import (
    InferenceSummaryOut,
    MLPredictIn,
    MLPredictOut,
    MLStatusOut,
)
from backend.app.services.inference_service import (
    get_inference_engine,
    reset_inference_engine_cache,
    sync_model_versions,
)

router = APIRouter(prefix="/ml", tags=["ml"])


@router.get("/status", response_model=MLStatusOut, dependencies=[Depends(verify_read_api_key)])
def get_ml_status(db: Session = Depends(get_db)) -> MLStatusOut:
    """Return ML model availability, active versions, and registered DB model history."""
    engine = get_inference_engine()
    base = engine.status()
    versions = list(db.scalars(select(ModelVersion).order_by(desc(ModelVersion.created_at))).all())
    recorded = [
        {
            "model_name": v.model_name,
            "model_version": v.model_version,
            "experimental": v.experimental,
            "training_samples": v.training_samples,
            "created_at": v.created_at.isoformat(),
        }
        for v in versions
    ]
    return MLStatusOut(
        rule_detector=base["rule_detector"],
        isolation_forest=base["isolation_forest"],
        random_forest=base["random_forest"],
        recorded_versions=recorded,
    )


@router.post(
    "/predict",
    response_model=MLPredictOut,
    dependencies=[Depends(verify_api_key), Depends(enforce_rate_limit)],
)
def run_ml_predict(payload: MLPredictIn) -> MLPredictOut:
    """Run synchronous Rule-based + Isolation Forest inference on a probe payload."""
    engine = get_inference_engine()
    res = engine.predict_one(payload.model_dump())
    return MLPredictOut(
        is_anomaly=res.is_anomaly,
        sensor_fault=res.sensor_fault,
        anomaly_score=res.anomaly_score,
        event_category=res.event_category,
        detection_method=res.detection_method,
        severity=res.severity,
        model_version=res.model_version,
        experimental=res.experimental,
        triggered_rules=list(res.triggered_rules),
        explanation=res.explanation,
        feature_contributions=list(res.feature_contributions),
    )


@router.get(
    "/predictions/recent",
    response_model=list[InferenceSummaryOut],
    dependencies=[Depends(verify_read_api_key)],
)
def list_recent_predictions(
    device_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[InferenceSummaryOut]:
    """List recent recorded ML inference results."""
    stmt = select(InferenceResult)
    if device_id:
        stmt = stmt.where(InferenceResult.device_id == device_id)
    rows = list(
        db.scalars(
            stmt.order_by(desc(InferenceResult.evaluated_at), desc(InferenceResult.id)).limit(limit)
        ).all()
    )
    return [InferenceSummaryOut.model_validate(r) for r in rows]


@router.post(
    "/reload",
    response_model=MLStatusOut,
    dependencies=[Depends(verify_api_key), Depends(enforce_rate_limit)],
)
def reload_ml_models(db: Session = Depends(get_db)) -> MLStatusOut:
    """Clear cached Joblib model bundle and sync newly trained model version."""
    reset_inference_engine_cache()
    sync_model_versions(db)
    return get_ml_status(db)
