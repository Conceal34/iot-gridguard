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


def test_random_forest_filters_rare_classes_below_threshold(tmp_path: Path) -> None:
    labeled_csv = _make_featured_csv(tmp_path / "labeled_rare.csv", n_rows=40, include_labels=True)
    df = pd.read_csv(labeled_csv)
    df.loc[10:15, "event_label"] = "over_voltage"
    df.loc[10:15, "voltage"] = 262.0
    # Inject a sparse 2-row class (< MIN_SAMPLES_PER_CLASS=5) that must be excluded.
    df.loc[2:3, "event_label"] = "rare_glitch"
    df.to_csv(labeled_csv, index=False)

    res = train_random_forest(
        labeled_csv,
        artifacts_dir=tmp_path / "artifacts",
        model_version="rf-filtered-v1",
        cm_plot_path=None,
    )
    assert res["trained"] is True
    assert "rare_glitch" not in res["classes"]
    assert set(res["classes"]) == {"normal", "over_voltage"}


def test_labeled_session_capture_and_readiness_workflow(tmp_path: Path) -> None:
    from ml.training.collect_labeled_session import (
        capture_labeled_serial_session,
        summarize_label_readiness,
    )

    db_file = tmp_path / "label_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    # Create empty sensor_readings table via SQLAlchemy metadata
    import backend.app.models.tables  # noqa: F401
    from backend.app.models.database import Base
    from sqlalchemy import create_engine

    engine = create_engine(db_url, future=True)
    Base.metadata.create_all(bind=engine)

    labeled_dir = tmp_path / "labeled"
    csv1 = capture_labeled_serial_session(
        label="normal_idle",
        max_records=6,
        output_dir=labeled_dir,
        use_mock=True,
    )
    assert csv1.exists()
    df1 = pd.read_csv(csv1)
    assert len(df1) == 6
    assert (df1["event_label"] == "normal_idle").all()

    status1 = summarize_label_readiness(database_url=db_url, labeled_dir=labeled_dir)
    assert status1["class_counts"]["normal_idle"] == 6
    assert status1["ready_for_random_forest"] is False

    csv2 = capture_labeled_serial_session(
        label="normal_active_load",
        max_records=6,
        output_dir=labeled_dir,
        use_mock=True,
    )
    assert csv2.exists()
    status2 = summarize_label_readiness(database_url=db_url, labeled_dir=labeled_dir)
    assert status2["ready_for_random_forest"] is True
    assert set(status2["ready_classes"]) == {"normal_idle", "normal_active_load"}


def test_explanation_includes_deviating_values_and_balance_regimes(tmp_path: Path) -> None:
    start = datetime(2026, 12, 9, 17, 0, 0, tzinfo=timezone.utc)
    rng = np.random.default_rng(42)
    rows = []
    # Mix 270 idle rows + 60 active rows (40W) across chronological timeline so train_df has both regimes
    for idx in range(330):
        is_active = (idx % 6 == 0)
        v = float(245.0 + rng.normal(0.0, 0.3))
        i_val = float(0.25 + rng.normal(0.0, 0.01)) if is_active else 0.0
        p_val = float(40.0 + rng.normal(0.0, 1.0)) if is_active else float(max(0.0, rng.normal(0.1, 0.1)))
        rows.append(
            {
                "timestamp": (start + timedelta(seconds=idx * 2)).isoformat(),
                "device_id": "gridguard-node-1",
                "voltage": round(v, 2),
                "current": round(i_val, 3),
                "power": round(p_val, 2),
                "energy": 0.08,
                "frequency": round(float(50.0 + rng.normal(0.0, 0.05)), 2),
                "power_factor": 0.65 if is_active else 0.0,
                "data_quality": "VALID",
                "w10s_voltage_std": 0.2,
                "w10s_power_mean": round(p_val, 2),
                "w10s_power_std": 1.5,
                "w10s_voltage_roc": 0.0,
                "w10s_power_roc": 0.0,
            }
        )
    csv_path = tmp_path / "balanced.csv"
    pd.DataFrame(rows).to_csv(csv_path, index=False)

    res = train_isolation_forest(
        features_csv=csv_path,
        artifacts_dir=tmp_path / "artifacts",
        report_path=tmp_path / "eval.md",
        metrics_json_path=tmp_path / "metrics.json",
        contamination=0.01,
        model_version="iforest-bal-test",
        balance_regimes=True,
    )
    assert res["training_samples"] < 231  # idle was downsampled rather than keeping all idle rows

    engine = GridGuardInferenceEngine(
        if_model_path=tmp_path / "artifacts" / "isolation_forest_latest.joblib",
        rf_model_path=None,
    )
    outlier = engine.predict_one(
        {
            "data_quality": "VALID",
            "ok": True,
            "voltage": 245.0,
            "current": 5.0,
            "power": 1200.0,
            "frequency": 50.0,
            "power_factor": 0.99,
        }
    )
    assert outlier.is_anomaly is True
    assert "vs base" in outlier.explanation
    assert "z=" in outlier.explanation
    assert len(outlier.feature_contributions) >= 1
    top_fc = outlier.feature_contributions[0]
    assert top_fc["display_name"] is not None
    assert "score_delta" in top_fc
    assert top_fc["regime"] in {"idle", "low_active", "mid_active", "high_active", "global"}


def test_random_forest_confidence_in_inference_explanation(tmp_path: Path) -> None:
    labeled_csv = _make_featured_csv(tmp_path / "rf_conf.csv", n_rows=40, include_labels=True)
    df = pd.read_csv(labeled_csv)
    df.loc[8:14, "event_label"] = "over_voltage"
    df.loc[8:14, "voltage"] = 262.0
    df.loc[8:14, "current"] = 0.25
    df.loc[8:14, "power"] = 44.0
    df.loc[8:14, "w10s_power_mean"] = 44.0
    df.to_csv(labeled_csv, index=False)

    res = train_random_forest(
        labeled_csv,
        artifacts_dir=tmp_path / "artifacts",
        model_version="rf-conf-v1",
        cm_plot_path=None,
    )
    assert res["trained"] is True

    engine = GridGuardInferenceEngine(
        if_model_path=None,
        rf_model_path=tmp_path / "artifacts" / "random_forest_latest.joblib",
    )
    pred = engine.predict_one(
        {
            "data_quality": "VALID",
            "ok": True,
            "voltage": 262.0,
            "current": 0.25,
            "power": 44.0,
            "frequency": 50.0,
            "power_factor": 0.67,
        }
    )
    assert pred.is_anomaly is True
    assert "[Random Forest:" in pred.explanation
    assert "conf)]" in pred.explanation


def test_detect_load_state_change_plug_in_out_and_type_switch() -> None:
    from ml.models.inference import detect_load_state_change

    idle = {"data_quality": "VALID", "voltage": 245.0, "current": 0.0, "power": 0.0, "pf": 0.0}
    laptop = {"data_quality": "VALID", "voltage": 245.0, "current": 0.23, "power": 36.5, "pf": 0.64}
    iron = {"data_quality": "VALID", "voltage": 237.6, "current": 3.98, "power": 948.0, "pf": 1.0}

    plug_in = detect_load_state_change(idle, laptop)
    assert plug_in is not None
    assert plug_in.event_category == "appliance_plugged_in"
    assert "Low-Power SMPS / Charger" in plug_in.explanation

    switched = detect_load_state_change(laptop, iron)
    assert switched is not None
    assert switched.event_category == "load_type_changed"
    assert "High-Power Heating / Resistive Load" in switched.explanation

    plug_out = detect_load_state_change(iron, idle)
    assert plug_out is not None
    assert plug_out.event_category == "appliance_unplugged"
    assert "Unplugged High-Power Heating / Resistive Load" in plug_out.explanation
