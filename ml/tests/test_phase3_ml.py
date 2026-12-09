"""Automated unit and integration tests for GridGuard Phase 3 ML & Anomaly Detection."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ml.evaluation.evaluator import compute_detection_latency_seconds, evaluate_binary_predictions  # noqa: E402
from ml.models.inference import GridGuardInferenceEngine  # noqa: E402
from ml.models.rule_detector import RuleBasedDetector  # noqa: E402
from ml.training.train_isolation_forest import train_isolation_forest  # noqa: E402
from ml.training.train_random_forest import train_random_forest  # noqa: E402


def _make_featured_csv(path: Path, n_rows: int = 40, include_labels: bool = False) -> Path:
    start = datetime(2026, 12, 6, 19, 0, 0, tzinfo=timezone.utc)
    rng = np.random.default_rng(42)
    rows = []
    for idx in range(n_rows):
        ts = (start + timedelta(seconds=idx * 2)).isoformat()
        is_anom = include_labels and idx >= int(n_rows * 0.8)
        voltage = 262.0 if is_anom else float(246.5 + rng.normal(0.0, 0.3))
        current = 0.25 if is_anom else float(0.122 + rng.normal(0.0, 0.004))
        power = float(voltage * current * 0.67)
        rows.append(
            {
                "timestamp": ts,
                "device_id": "gridguard-node-1",
                "voltage": round(voltage, 2),
                "current": round(current, 3),
                "power": round(power, 2),
                "energy": 0.07,
                "frequency": 50.0,
                "power_factor": 0.67,
                "data_quality": "VALID",
                "event_label": ("over_voltage" if is_anom else "normal") if include_labels else "",
                "w10s_voltage_std": 0.2,
                "w10s_power_mean": round(power, 2),
                "w10s_power_std": 0.5,
                "w10s_voltage_roc": 0.0,
                "w10s_power_roc": 0.0,
            }
        )
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


def test_rule_detector_electrical_vs_sensor_faults() -> None:
    detector = RuleBasedDetector()

    normal = detector.evaluate(
        {"data_quality": "VALID", "ok": True, "voltage": 246.5, "current": 0.12, "power": 20.0, "frequency": 50.0}
    )
    assert not normal.electrical_anomaly
    assert not normal.sensor_fault
    assert normal.event_category == "normal"

    sensor_err = detector.evaluate(
        {"data_quality": "SENSOR_ERROR", "ok": False, "event": "pzem_read_error", "voltage": None}
    )
    assert not sensor_err.electrical_anomaly
    assert sensor_err.sensor_fault
    assert sensor_err.event_category == "sensor_communication_failure"

    under_v = detector.evaluate({"data_quality": "VALID", "ok": True, "voltage": 185.0, "frequency": 50.0})
    assert under_v.electrical_anomaly
    assert under_v.event_category == "under_voltage"
    assert under_v.severity == "high"

    freq_bad = detector.evaluate({"data_quality": "VALID", "ok": True, "voltage": 230.0, "frequency": 47.5})
    assert freq_bad.electrical_anomaly
    assert freq_bad.event_category == "abnormal_frequency"

    roc_bad = detector.evaluate(
        {"data_quality": "VALID", "ok": True, "voltage": 230.0, "frequency": 50.0, "w10s_power_roc": 650.0}
    )
    assert roc_bad.electrical_anomaly
    assert roc_bad.event_category == "abnormal_power_variation"


def test_isolation_forest_training_flags_experimental_and_runs_inference(tmp_path: Path) -> None:
    csv_path = _make_featured_csv(tmp_path / "features.csv", n_rows=40, include_labels=False)
    artifacts_dir = tmp_path / "artifacts"
    report_path = tmp_path / "eval.md"
    metrics_path = tmp_path / "metrics.json"

    res = train_isolation_forest(
        features_csv=csv_path,
        artifacts_dir=artifacts_dir,
        report_path=report_path,
        metrics_json_path=metrics_path,
        model_version="iforest-test-v1",
    )
    assert res["experimental"] is True
    assert (artifacts_dir / "isolation_forest_latest.joblib").exists()
    assert report_path.exists()
    assert "EXPERIMENTAL" in report_path.read_text(encoding="utf-8")

    engine = GridGuardInferenceEngine(
        if_model_path=artifacts_dir / "isolation_forest_latest.joblib",
        rf_model_path=None,
    )
    status = engine.status()
    assert status["isolation_forest"]["available"] is True
    assert status["isolation_forest"]["version"] == "iforest-test-v1"

    normal_pred = engine.predict_one(
        {"data_quality": "VALID", "ok": True, "voltage": 246.5, "current": 0.122, "power": 20.1, "frequency": 50.0, "power_factor": 0.67}
    )
    assert normal_pred.anomaly_score is not None
    assert normal_pred.experimental is True

    sensor_pred = engine.predict_one(
        {"data_quality": "SENSOR_ERROR", "ok": False, "event": "pzem_read_error", "voltage": None}
    )
    assert sensor_pred.sensor_fault is True
    assert sensor_pred.is_anomaly is False


def test_random_forest_skips_unlabeled_and_trains_when_labeled(tmp_path: Path) -> None:
    unlabeled_csv = _make_featured_csv(tmp_path / "unlabeled.csv", n_rows=30, include_labels=False)
    skipped = train_random_forest(unlabeled_csv, artifacts_dir=tmp_path / "artifacts")
    assert skipped["trained"] is False

    labeled_csv = _make_featured_csv(tmp_path / "labeled.csv", n_rows=40, include_labels=True)
    # Include both classes in the first 70% chronological train window for supervised testing.
    df = pd.read_csv(labeled_csv)
    df.loc[10:15, "event_label"] = "over_voltage"
    df.loc[10:15, "voltage"] = 262.0
    df.to_csv(labeled_csv, index=False)

    trained = train_random_forest(
        labeled_csv,
        artifacts_dir=tmp_path / "artifacts",
        model_version="rf-test-v1",
        cm_plot_path=tmp_path / "cm_rf.png",
    )
    assert trained["trained"] is True
    assert (tmp_path / "artifacts" / "random_forest_latest.joblib").exists()


def test_evaluation_metrics_and_detection_latency(tmp_path: Path) -> None:
    start = datetime(2026, 12, 6, 19, 0, 0, tzinfo=timezone.utc)
    timestamps = pd.Series([start + timedelta(seconds=i * 2) for i in range(6)])
    y_true = np.array([0, 0, 1, 1, 1, 0])
    y_pred = np.array([0, 0, 0, 1, 1, 0])

    latency = compute_detection_latency_seconds(y_true, y_pred, timestamps)
    assert latency == 2.0

    cm_png = tmp_path / "cm.png"
    metrics = evaluate_binary_predictions(
        model_version="test-v1",
        experimental=False,
        train_samples=10,
        y_true=y_true,
        y_pred=y_pred,
        timestamps=timestamps,
        cm_plot_path=cm_png,
    )
    assert metrics.precision == 1.0
    assert metrics.recall == 0.6667
    assert metrics.false_positive_rate == 0.0
    assert metrics.mean_detection_latency_s == 2.0
    assert cm_png.exists()
