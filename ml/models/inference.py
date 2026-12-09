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

FEATURE_META: dict[str, tuple[str, str]] = {
    "voltage": ("RMS Voltage", "V"),
    "current": ("RMS Current", "A"),
    "power": ("Active Power", "W"),
    "frequency": ("Line Frequency", "Hz"),
    "power_factor": ("Power Factor", ""),
    "w10s_voltage_std": ("10s Voltage Ripple", "V"),
    "w10s_power_mean": ("10s Mean Power", "W"),
    "w10s_power_std": ("10s Power Volatility", "W"),
    "w10s_voltage_roc": ("10s Voltage Ramp", "V/s"),
    "w10s_power_roc": ("10s Power Ramp", "W/s"),
}

_TRANSIENT_FEATURES = {"w10s_power_roc", "w10s_power_std", "w10s_voltage_std", "w10s_voltage_roc"}
_NORMAL_RF_LABELS = {
    "normal",
    "normal_idle",
    "normal_active_load",
    "normal_laptop_load",
    "normal_iron_load",
    "normal_operation",
}


@dataclass(frozen=True)
class LoadChangeEvent:
    """Detected appliance plug-in, plug-out, or load-type transition."""

    event_category: str
    rule_name: str
    previous_load_type: str
    new_load_type: str
    explanation: str


def classify_load_profile(
    power: float | None,
    current: float | None = None,
    power_factor: float | None = None,
) -> tuple[str, str]:
    """Classify a reading into `(bucket, human_readable_load_type)` from electrical metrics."""
    p = float(power) if power is not None and math.isfinite(float(power)) else 0.0
    c = float(current) if current is not None and math.isfinite(float(current)) else 0.0
    pf = float(power_factor) if power_factor is not None and math.isfinite(float(power_factor)) else 0.0

    if p < 2.0 and c < 0.02:
        return "idle", "No Load / Standby"
    if p < 100.0:
        if 0.0 < pf < 0.80:
            return "low_electronic", "Low-Power SMPS / Charger"
        return "low_resistive", "Low-Power Resistive / LED Load"
    if p < 600.0:
        if 0.0 < pf < 0.85:
            return "medium_inductive", "Medium Inductive / Motor Load"
        return "medium_resistive", "Medium Resistive / Electronic Load"
    if pf >= 0.92:
        return "high_resistive", "High-Power Heating / Resistive Load"
    return "high_inductive", "High-Power Inductive / Heavy Load"


def detect_load_state_change(
    prev_reading: dict[str, Any] | None,
    curr_reading: dict[str, Any],
) -> LoadChangeEvent | None:
    """Detect plug-in, plug-out, or load-type transitions between consecutive valid readings."""
    if not prev_reading:
        return None
    if str(prev_reading.get("data_quality") or "VALID").upper() != "VALID":
        return None
    if str(curr_reading.get("data_quality") or "VALID").upper() != "VALID":
        return None

    p_prev = prev_reading.get("power")
    p_curr = curr_reading.get("power")
    if p_prev is None or p_curr is None:
        return None
    prev_p = float(p_prev)
    curr_p = float(p_curr)
    if not (math.isfinite(prev_p) and math.isfinite(curr_p)):
        return None

    prev_c = float(prev_reading.get("current") or 0.0)
    curr_c = float(curr_reading.get("current") or 0.0)
    prev_pf = float(prev_reading.get("power_factor", prev_reading.get("pf")) or 0.0)
    curr_pf = float(curr_reading.get("power_factor", curr_reading.get("pf")) or 0.0)
    curr_v = float(curr_reading.get("voltage") or 0.0)

    prev_bucket, prev_label = classify_load_profile(prev_p, prev_c, prev_pf)
    curr_bucket, curr_label = classify_load_profile(curr_p, curr_c, curr_pf)

    # Plug-in: idle -> active with >=5W hysteresis to avoid standby flicker
    if prev_bucket == "idle" and curr_bucket != "idle" and curr_p >= 5.0:
        return LoadChangeEvent(
            event_category="appliance_plugged_in",
            rule_name="EVENT_LOAD_PLUG_IN",
            previous_load_type=prev_label,
            new_load_type=curr_label,
            explanation=(
                f"Plugged in {curr_label}: power rose from {prev_p:.1f} W to {curr_p:.1f} W "
                f"({curr_c:.3f} A, PF {curr_pf:.2f}, {curr_v:.1f} V)."
            ),
        )

    # Plug-out: active (>=5W) -> idle (<2W)
    if prev_bucket != "idle" and prev_p >= 5.0 and curr_bucket == "idle":
        return LoadChangeEvent(
            event_category="appliance_unplugged",
            rule_name="EVENT_LOAD_PLUG_OUT",
            previous_load_type=prev_label,
            new_load_type=curr_label,
            explanation=(
                f"Unplugged {prev_label}: power dropped from {prev_p:.1f} W to {curr_p:.1f} W "
                f"(returned to standby at {curr_v:.1f} V)."
            ),
        )

    # Load-type change while active (different electrical profile >=30W change, or >=200W jump)
    delta_p = abs(curr_p - prev_p)
    if prev_bucket != "idle" and curr_bucket != "idle" and (
        (prev_bucket != curr_bucket and delta_p >= 30.0) or delta_p >= 200.0
    ):
        return LoadChangeEvent(
            event_category="load_type_changed",
            rule_name="EVENT_LOAD_TYPE_CHANGE",
            previous_load_type=prev_label,
            new_load_type=curr_label,
            explanation=(
                f"Load changed from {prev_label} ({prev_p:.1f} W) to {curr_label} "
                f"({curr_p:.1f} W, {curr_c:.3f} A, PF {curr_pf:.2f}, {curr_v:.1f} V)."
            ),
        )

    return None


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


def _classify_regime_name(power: float | None) -> str:
    if power is None or power < 2.0:
        return "idle"
    if power < 100.0:
        return "low_active"
    if power < 600.0:
        return "mid_active"
    return "high_active"


def _compute_feature_contributions(
    feature_cols: list[str],
    raw_row: np.ndarray,
    scaled_row: np.ndarray,
    scaler: Any,
    model: Any = None,
    raw_decision: float | None = None,
    regime_baselines: dict[str, Any] | None = None,
    top_k: int = 5,
) -> tuple[dict[str, Any], ...]:
    """Rank features by Isolation Forest marginal score impact (`score_delta`) and baseline z-score."""
    means = getattr(scaler, "mean_", None)
    scales = getattr(scaler, "scale_", None)

    power_idx = feature_cols.index("power") if "power" in feature_cols else None
    power_val = float(raw_row[power_idx]) if power_idx is not None else None
    regime_name = _classify_regime_name(power_val)
    regime_entry = (regime_baselines or {}).get(regime_name)
    active_regime_label = regime_name if regime_entry else "global"

    # Compute marginal Isolation Forest score attribution via a single vectorized batch call.
    score_deltas: list[float | None] = [None] * len(feature_cols)
    if model is not None and raw_decision is not None and len(feature_cols) > 0:
        try:
            perturbed = np.repeat(scaled_row.reshape(1, -1), len(feature_cols), axis=0)
            for idx, col in enumerate(feature_cols):
                if regime_entry and means is not None and scales is not None:
                    r_mean = float(regime_entry["means"].get(col, means[idx]))
                    sc = float(scales[idx]) if float(scales[idx]) > 1e-9 else 1.0
                    perturbed[idx, idx] = (r_mean - float(means[idx])) / sc
                else:
                    perturbed[idx, idx] = 0.0
            pert_decisions = model.decision_function(perturbed)
            base_risk = -float(raw_decision)
            for idx in range(len(feature_cols)):
                pert_risk = -float(pert_decisions[idx])
                score_deltas[idx] = round(base_risk - pert_risk, 5)
        except Exception:
            score_deltas = [None] * len(feature_cols)

    items: list[dict[str, Any]] = []
    for idx, col in enumerate(feature_cols):
        obs_val = float(raw_row[idx])
        if regime_entry:
            base_mean = float(regime_entry["means"].get(col, obs_val))
            base_std = float(regime_entry["stds"].get(col, 1.0))
            z_val = (obs_val - base_mean) / (base_std if base_std > 1e-6 else 1.0)
        else:
            base_mean = float(means[idx]) if means is not None else obs_val
            z_val = float(scaled_row[idx])

        direction = (
            "above_baseline"
            if z_val > 0.5
            else ("below_baseline" if z_val < -0.5 else "within_baseline")
        )
        disp_name, unit = FEATURE_META.get(col, (col, ""))
        items.append(
            {
                "feature": col,
                "display_name": disp_name,
                "unit": unit,
                "regime": active_regime_label,
                "observed": round(obs_val, 4),
                "baseline_mean": round(base_mean, 4),
                "z_score": round(float(z_val), 3),
                "score_delta": score_deltas[idx],
                "direction": direction,
            }
        )

    items.sort(
        key=lambda item: (
            1 if (item["score_delta"] is not None and item["score_delta"] > 0.0) else 0,
            float(item["score_delta"]) if item["score_delta"] is not None else 0.0,
            abs(float(item["z_score"])),
        ),
        reverse=True,
    )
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


def _format_feature_summary(
    contributions: tuple[dict[str, Any], ...],
    max_items: int = 2,
) -> str:
    """Format top deviating features with human-friendly labels, units, and z-score."""
    if not contributions:
        return ""
    parts: list[str] = []
    for item in contributions[:max_items]:
        name = item.get("display_name") or item["feature"]
        unit = f" {item['unit']}" if item.get("unit") else ""
        parts.append(
            f"{name}={item['observed']:.2f}{unit} vs base {item['baseline_mean']:.2f}{unit} "
            f"(z={item['z_score']:+.2f})"
        )
    return ", ".join(parts)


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
                    feature_cols,
                    vec[0],
                    scaled[0],
                    scaler,
                    model=model,
                    raw_decision=raw_decision,
                    regime_baselines=self.if_bundle.get("regime_baselines"),
                )

        rf_category: str | None = None
        rf_confidence: float | None = None
        if self.rf_bundle is not None:
            rf_cols = list(self.rf_bundle["feature_columns"])
            vec = build_feature_vector(reading, rf_cols)
            if vec is not None:
                vec_df = pd.DataFrame(vec, columns=rf_cols)
                rf_scaled = self.rf_bundle["scaler"].transform(vec_df)
                rf_model = self.rf_bundle["model"]
                rf_category = str(rf_model.predict(rf_scaled)[0])
                if hasattr(rf_model, "predict_proba"):
                    rf_confidence = round(float(np.max(rf_model.predict_proba(rf_scaled)[0])), 3)

        is_anom = rule_res.electrical_anomaly or if_anom
        category = rule_res.event_category
        is_transient = (
            not rule_res.electrical_anomaly
            and if_anom
            and (if_score is not None and if_score <= 0.05)
            and bool(contributions)
            and contributions[0]["feature"] in _TRANSIENT_FEATURES
        )

        if category == "normal" and rf_category and rf_category.lower() not in _NORMAL_RF_LABELS:
            category = rf_category
            is_anom = True
            if method == "rule_based":
                method = "random_forest"
        elif category == "normal" and is_transient:
            category = "load_transition_transient"
        elif category == "normal" and if_anom:
            category = "unclassified_ml_anomaly"

        severity = rule_res.severity
        if is_anom and severity == "info":
            if is_transient:
                severity = "low"
            else:
                severity = "medium" if (if_score is not None and if_score > 0.1) else "low"

        explanation = rule_res.explanation
        if if_anom and not rule_res.electrical_anomaly:
            top_summary = _format_feature_summary(contributions, max_items=2)
            regime_tag = contributions[0].get("regime", "global") if contributions else "global"
            detail_part = f" led by {top_summary}" if top_summary else ""
            if is_transient:
                explanation = (
                    f"Appliance load transition detected (score={if_score:.4f}; "
                    f"voltage & frequency nominal){detail_part}."
                )
            else:
                explanation = (
                    f"Pattern deviates from {regime_tag} baseline (score={if_score:.4f}; "
                    f"all electrical thresholds nominal){detail_part}."
                )
        elif if_anom and rule_res.electrical_anomaly:
            top_summary = _format_feature_summary(contributions, max_items=2)
            detail_part = f"; top deviations: {top_summary}" if top_summary else ""
            explanation = (
                f"{rule_res.explanation} (Isolation Forest score={if_score:.4f}{detail_part})"
            )

        if rf_category and rf_category.lower() not in _NORMAL_RF_LABELS and rf_confidence is not None:
            explanation = (
                f"{explanation} [Random Forest: {rf_category} ({rf_confidence * 100:.0f}% conf)]"
            )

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
