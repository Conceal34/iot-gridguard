"""Model A: Configurable rule-based electrical & sensor-health anomaly detector.

Thresholds default to nominal single-phase 230 V / 50 Hz mains tolerances
(IEC 60038 / IS 12360 ±10% voltage band) and can be customized via `RuleConfig`.
Missing or invalid sensor readings are classified as sensor communication issues
and are never reported as electrical grid faults.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from typing import Any, Literal

Severity = Literal["info", "low", "medium", "high"]


@dataclass(frozen=True)
class RuleConfig:
    """Configurable thresholds for Model A rule-based detection."""

    nominal_voltage_v: float = 230.0
    under_voltage_v: float = 207.0
    severe_under_voltage_v: float = 190.0
    over_voltage_v: float = 253.0
    severe_over_voltage_v: float = 265.0
    min_frequency_hz: float = 49.0
    max_frequency_hz: float = 51.0
    current_roc_threshold_a_per_s: float = 3.0
    current_delta_threshold_a: float = 8.0
    power_roc_threshold_w_per_s: float = 500.0
    power_delta_threshold_w: float = 1800.0
    max_expected_power_w: float = 3500.0


@dataclass(frozen=True)
class RuleResult:
    """Structured outcome from Model A rule evaluation."""

    electrical_anomaly: bool
    sensor_fault: bool
    event_category: str
    severity: Severity
    triggered_rules: tuple[str, ...]
    explanation: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _is_finite(value: Any) -> bool:
    if value is None or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


class RuleBasedDetector:
    """Deterministic threshold detector for electrical anomalies and sensor errors."""

    version = "rule-v1.0"

    def __init__(self, config: RuleConfig | None = None) -> None:
        self.config = config or RuleConfig()

    def evaluate(self, reading: dict[str, Any]) -> RuleResult:
        """Evaluate a single reading (optionally enriched with rolling stats/roc)."""
        quality = str(reading.get("data_quality") or "VALID").upper()
        ok_raw = reading.get("ok")
        is_ok = True if ok_raw is None else str(ok_raw).lower() in {"true", "1", "yes"}
        voltage = reading.get("voltage")

        if quality in {"SENSOR_ERROR", "MALFORMED", "INVALID"} or not is_ok or not _is_finite(voltage):
            event_name = str(reading.get("event") or "pzem_read_error")
            return RuleResult(
                electrical_anomaly=False,
                sensor_fault=True,
                event_category="sensor_communication_failure",
                severity="medium",
                triggered_rules=("RULE_SENSOR_COMM_FAILURE",),
                explanation=(
                    f"Sensor communication or quality issue ({quality}: {event_name}); "
                    "not classified as an electrical fault."
                ),
            )

        cfg = self.config
        v = float(voltage)
        c = float(reading["current"]) if _is_finite(reading.get("current")) else None
        p = float(reading["power"]) if _is_finite(reading.get("power")) else None
        f = float(reading["frequency"]) if _is_finite(reading.get("frequency")) else None

        rules: list[str] = []
        notes: list[str] = []
        severity: Severity = "info"
        category = "normal"

        if v < cfg.under_voltage_v:
            rules.append("RULE_UNDER_VOLTAGE")
            notes.append(f"Voltage {v:.1f}V below {cfg.under_voltage_v:.1f}V")
            category = "under_voltage"
            severity = "high" if v < cfg.severe_under_voltage_v else "medium"
        elif v > cfg.over_voltage_v:
            rules.append("RULE_OVER_VOLTAGE")
            notes.append(f"Voltage {v:.1f}V above {cfg.over_voltage_v:.1f}V")
            category = "over_voltage"
            severity = "high" if v > cfg.severe_over_voltage_v else "medium"

        if f is not None and f > 0.0 and (f < cfg.min_frequency_hz or f > cfg.max_frequency_hz):
            rules.append("RULE_ABNORMAL_FREQUENCY")
            notes.append(
                f"Frequency {f:.2f}Hz outside [{cfg.min_frequency_hz:.1f}, {cfg.max_frequency_hz:.1f}]Hz"
            )
            if category == "normal":
                category = "abnormal_frequency"
            severity = "high" if severity == "high" or abs(f - 50.0) >= 2.0 else "medium"

        if p is not None and p > cfg.max_expected_power_w:
            rules.append("RULE_POWER_OVERLOAD")
            notes.append(f"Power {p:.1f}W exceeds {cfg.max_expected_power_w:.1f}W")
            if category == "normal":
                category = "abnormal_power_variation"
            severity = "high"

        power_roc = reading.get("w10s_power_roc", reading.get("power_roc_1step"))
        power_mean = reading.get("w30s_power_mean", reading.get("w10s_power_mean"))
        if _is_finite(power_roc) and abs(float(power_roc)) >= cfg.power_roc_threshold_w_per_s:
            rules.append("RULE_POWER_ROC_SPIKE")
            notes.append(f"Power rate-of-change {float(power_roc):+.1f}W/s")
            if category == "normal":
                category = "abnormal_power_variation"
            if severity == "info":
                severity = "medium"
        elif p is not None and _is_finite(power_mean) and abs(p - float(power_mean)) >= cfg.power_delta_threshold_w:
            rules.append("RULE_POWER_STEP_CHANGE")
            notes.append(f"Power {p:.1f}W deviated from baseline {float(power_mean):.1f}W")
            if category == "normal":
                category = "abnormal_power_variation"
            if severity == "info":
                severity = "medium"

        current_roc = reading.get("w10s_current_roc", reading.get("current_roc_1step"))
        current_mean = reading.get("w30s_current_mean", reading.get("w10s_current_mean"))
        if _is_finite(current_roc) and abs(float(current_roc)) >= cfg.current_roc_threshold_a_per_s:
            rules.append("RULE_CURRENT_ROC_SPIKE")
            notes.append(f"Current rate-of-change {float(current_roc):+.2f}A/s")
            if category == "normal":
                category = "unexpected_current_variation"
            if severity == "info":
                severity = "medium"
        elif c is not None and _is_finite(current_mean) and abs(c - float(current_mean)) >= cfg.current_delta_threshold_a:
            rules.append("RULE_CURRENT_STEP_CHANGE")
            notes.append(f"Current {c:.3f}A deviated from baseline {float(current_mean):.3f}A")
            if category == "normal":
                category = "unexpected_current_variation"
            if severity == "info":
                severity = "low"

        if not rules:
            return RuleResult(
                electrical_anomaly=False,
                sensor_fault=False,
                event_category="normal",
                severity="info",
                triggered_rules=(),
                explanation="All electrical parameters within configured nominal thresholds.",
            )

        return RuleResult(
            electrical_anomaly=True,
            sensor_fault=False,
            event_category=category,
            severity=severity,
            triggered_rules=tuple(rules),
            explanation="; ".join(notes),
        )
