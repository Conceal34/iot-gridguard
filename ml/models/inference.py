"""Unified ML inference interface combining Rule-based, Isolation Forest, and optional Random Forest."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd

from ml.models.rule_detector import RuleBasedDetector, RuleConfig

DEFAULT_ARTIFACTS_DIR = Path(__file__).resolve().parent / "artifacts"
DEFAULT_IF_MODEL_PATH = DEFAULT_ARTIFACTS_DIR / "isolation_forest_latest.joblib"
DEFAULT_RF_MODEL_PATH = DEFAULT_ARTIFACTS_DIR / "random_forest_latest.joblib"

IF_FEATURE_COLUMNS = [
    "voltage",
    "current",
    "power",
    "frequency",
    "power_factor",
    "w10s_voltage_std",
    "w10s_power_mean",
    "w10s_power_std",
    "w10s_voltage_roc",
    "w10s_power_roc",
]


@dataclass(frozen=True)
class InferenceResult:
    """Combined anomaly detection and classification output for one measurement."""

    is_anomaly: bool
    sensor_fault: bool
    anomaly_score: float | None
    event_category: str
    detection_method: str
    severity: str
    model_version: str
    experimental: bool
    triggered_rules: tuple[str, ...]
    explanation: str
    feature_contributions: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _compute_feature_contributions(
    feature_cols: list[str],
    raw_row: np.ndarray,
    scaled_row: np.ndarray,
    scaler: Any,
    top_k: int = 5,
) -> tuple[dict[str, Any], ...]:
    """Rank features by standardized deviation (`z_score`) from the training baseline."""
    means = getattr(scaler, "mean_", None)
    items: list[dict[str, Any]] = []
    for idx, col in enumerate(feature_cols):
        z_val = float(scaled_row[idx])
        obs_val = float(raw_row[idx])
        base_mean = float(means[idx]) if means is not None else obs_val
        direction = (
            "above_baseline"
            if z_val > 0.5
            else ("below_baseline" if z_val < -0.5 else "within_baseline")
        )
        items.append(
            {
                "feature": col,
                "observed": round(obs_val, 4),
                "baseline_mean": round(base_mean, 4),
                "z_score": round(z_val, 3),
                "direction": direction,
            }
        )
    items.sort(key=lambda item: abs(item["z_score"]), reverse=True)
    return tuple(items[:top_k])


def build_feature_vector(reading: dict[str, Any], feature_cols: list[str]) -> np.ndarray | None:
    """Extract ordered numeric feature vector, filling missing rolling stats cleanly."""
    v = reading.get("voltage")
    c = reading.get("current")
    p = reading.get("power")
    f = reading.get("frequency")
    pf = reading.get("power_factor", reading.get("pf"))

    core = [v, c, p, f, pf]
    if any(val is None or isinstance(val, bool) or not math.isfinite(float(val)) for val in core):
        return None

    defaults = {
        "voltage": float(v),
        "current": float(c),
        "power": float(p),
        "frequency": float(f),
        "power_factor": float(pf),
        "w10s_voltage_std": 0.0,
        "w10s_power_mean": float(p),
        "w10s_power_std": 0.0,
        "w10s_voltage_roc": 0.0,
        "w10s_power_roc": 0.0,
    }

    row_values: list[float] = []
    for col in feature_cols:
        raw_val = reading.get(col)
        if raw_val is None or isinstance(raw_val, bool) or not math.isfinite(float(raw_val)):
            row_values.append(defaults.get(col, 0.0))
        else:
            row_values.append(float(raw_val))

    return np.array([row_values], dtype=float)


class GridGuardInferenceEngine:
    """Load persisted ML models and evaluate readings alongside RuleBasedDetector."""

    def __init__(
        self,
        if_model_path: Path | str | None = DEFAULT_IF_MODEL_PATH,
        rf_model_path: Path | str | None = DEFAULT_RF_MODEL_PATH,
        rule_config: RuleConfig | None = None,
    ) -> None:
        self.rule_detector = RuleBasedDetector(config=rule_config)
        self.if_bundle: dict[str, Any] | None = None
        self.rf_bundle: dict[str, Any] | None = None

        if if_model_path is not None and Path(if_model_path).exists():
            self.if_bundle = joblib.load(Path(if_model_path))
        if rf_model_path is not None and Path(rf_model_path).exists():
            self.rf_bundle = joblib.load(Path(rf_model_path))

    def status(self) -> dict[str, Any]:
        """Return availability, versions, and experimental status of loaded models."""
        if_meta = self.if_bundle or {}
        rf_meta = self.rf_bundle or {}
        return {
            "rule_detector": {"available": True, "version": self.rule_detector.version},
            "isolation_forest": {
                "available": self.if_bundle is not None,
                "version": if_meta.get("model_version"),
                "experimental": bool(if_meta.get("experimental", True)),
                "training_samples": if_meta.get("training_samples", 0),
                "trained_at_utc": if_meta.get("trained_at_utc"),
            },
            "random_forest": {
                "available": self.rf_bundle is not None,
                "version": rf_meta.get("model_version"),
                "classes": rf_meta.get("classes", []),
            },
        }

    def predict_one(self, reading: dict[str, Any]) -> InferenceResult:
        """Run Rule-based detection and available ML models on one reading dict."""
        rule_res = self.rule_detector.evaluate(reading)
        if rule_res.sensor_fault:
            return InferenceResult(
                is_anomaly=False,
                sensor_fault=True,
                anomaly_score=None,
                event_category=rule_res.event_category,
                detection_method="rule_based",
                severity=rule_res.severity,
                model_version=self.rule_detector.version,
                experimental=False,
                triggered_rules=rule_res.triggered_rules,
                explanation=rule_res.explanation,
                feature_contributions=(),
            )

        if_anom = False
        if_score: float | None = None
        model_version = self.rule_detector.version
        experimental = False
        method = "rule_based"
        contributions: tuple[dict[str, Any], ...] = ()

        if self.if_bundle is not None:
            feature_cols = list(self.if_bundle["feature_columns"])
            vec = build_feature_vector(reading, feature_cols)
            if vec is not None:
                scaler = self.if_bundle["scaler"]
                model = self.if_bundle["model"]
                vec_df = pd.DataFrame(vec, columns=feature_cols)
                scaled = scaler.transform(vec_df)
                pred = int(model.predict(scaled)[0])
                # Negate decision_function so positive values indicate higher anomaly risk.
                raw_decision = float(model.decision_function(scaled)[0])
                if_score = round(-raw_decision, 6)
                if_anom = pred == -1
                model_version = str(self.if_bundle["model_version"])
                experimental = bool(self.if_bundle.get("experimental", True))
                method = "hybrid_rule_if" if rule_res.electrical_anomaly else "isolation_forest"
                contributions = _compute_feature_contributions(
                    feature_cols, vec[0], scaled[0], scaler
                )

        rf_category: str | None = None
        if self.rf_bundle is not None:
            rf_cols = list(self.rf_bundle["feature_columns"])
            vec = build_feature_vector(reading, rf_cols)
            if vec is not None:
                vec_df = pd.DataFrame(vec, columns=rf_cols)
                rf_scaled = self.rf_bundle["scaler"].transform(vec_df)
                rf_category = str(self.rf_bundle["model"].predict(rf_scaled)[0])

        is_anom = rule_res.electrical_anomaly or if_anom
        category = rule_res.event_category
        if category == "normal" and rf_category and rf_category != "normal":
            category = rf_category
            is_anom = True
        elif category == "normal" and if_anom:
            category = "unclassified_ml_anomaly"

        severity = rule_res.severity
        if is_anom and severity == "info":
            severity = "medium" if (if_score is not None and if_score > 0.1) else "low"

        explanation = rule_res.explanation
        if if_anom and not rule_res.electrical_anomaly:
            top_feat = contributions[0]["feature"] if contributions else "multivariate"
            explanation = (
                f"Isolation Forest flagged deviation led by {top_feat} (score={if_score:.4f}); "
                f"{rule_res.explanation}"
            )
        elif if_anom and rule_res.electrical_anomaly:
            explanation = f"{rule_res.explanation} (Isolation Forest score={if_score:.4f})"

        return InferenceResult(
            is_anomaly=is_anom,
            sensor_fault=False,
            anomaly_score=if_score,
            event_category=category,
            detection_method=method,
            severity=severity,
            model_version=model_version,
            experimental=experimental,
            triggered_rules=rule_res.triggered_rules,
            explanation=explanation,
            feature_contributions=contributions,
        )

    def predict_dataframe(self, df: pd.DataFrame) -> list[InferenceResult]:
        """Run inference across all rows of a cleaned/featured dataframe."""
        return [self.predict_one(row.to_dict()) for _, row in df.iterrows()]
