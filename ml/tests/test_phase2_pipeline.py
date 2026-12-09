"""Automated tests for GridGuard Phase 2 preprocessing, features, and quality report."""

from __future__ import annotations

from pathlib import Path
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ml.features.extractor import FeatureConfig, extract_rolling_features  # noqa: E402
from ml.preprocessing.cleaner import clean_telemetry_dataframe  # noqa: E402
from ml.preprocessing.quality_report import run_phase2_pipeline  # noqa: E402


def _sample_raw_dataframe() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "timestamp_utc": "2026-12-06T19:00:00+00:00",
                "device_id": "node-1",
                "seq": 1,
                "uptime_ms": 1000,
                "ok": "true",
                "event": "",
                "voltage": 230.0,
                "current": 0.50,
                "power": 115.0,
                "energy": 0.01,
                "frequency": 50.0,
                "power_factor": 1.0,
                "data_quality": "VALID",
            },
            # Duplicate of seq=1
            {
                "timestamp_utc": "2026-12-06T19:00:00+00:00",
                "device_id": "node-1",
                "seq": 1,
                "uptime_ms": 1000,
                "ok": "true",
                "event": "",
                "voltage": 230.0,
                "current": 0.50,
                "power": 115.0,
                "energy": 0.01,
                "frequency": 50.0,
                "power_factor": 1.0,
                "data_quality": "VALID",
            },
            {
                "timestamp_utc": "2026-12-06T19:00:02+00:00",
                "device_id": "node-1",
                "seq": 2,
                "uptime_ms": 3000,
                "ok": "true",
                "event": "",
                "voltage": 232.0,
                "current": 0.60,
                "power": 139.2,
                "energy": 0.011,
                "frequency": 50.0,
                "power_factor": 1.0,
                "data_quality": "VALID",
            },
            {
                "timestamp_utc": "2026-12-06T19:00:04+00:00",
                "device_id": "node-1",
                "seq": 3,
                "uptime_ms": 5000,
                "ok": "false",
                "event": "pzem_read_error",
                "voltage": np.nan,
                "current": np.nan,
                "power": np.nan,
                "energy": np.nan,
                "frequency": np.nan,
                "power_factor": np.nan,
                "data_quality": "SENSOR_ERROR",
            },
            {
                "timestamp_utc": "2026-12-06T19:00:06+00:00",
                "device_id": "node-1",
                "seq": 4,
                "uptime_ms": 7000,
                "ok": "true",
                "event": "",
                "voltage": 234.0,
                "current": 0.70,
                "power": 163.8,
                "energy": 0.012,
                "frequency": 50.1,
                "power_factor": 1.0,
                "data_quality": "VALID",
            },
            {
                "timestamp_utc": "2026-12-06T19:00:08+00:00",
                "device_id": "node-1",
                "seq": 5,
                "uptime_ms": 9000,
                "ok": "true",
                "event": "",
                "voltage": 234.0,
                "current": -0.5,
                "power": 100.0,
                "energy": 0.012,
                "frequency": 50.0,
                "power_factor": 1.0,
                "data_quality": "VALID",
            },
        ]
    )


def test_clean_telemetry_deduplicates_and_preserves_missing_values() -> None:
    cleaned, summary = clean_telemetry_dataframe(_sample_raw_dataframe())

    assert summary.raw_rows == 6
    assert summary.duplicates_removed == 1
    assert summary.valid_rows == 3
    assert summary.sensor_error_rows == 1
    assert summary.invalid_or_out_of_range_rows == 1
    assert summary.output_rows == 5

    # Missing sensor values on SENSOR_ERROR row must remain NaN (not fabricated).
    err_row = cleaned[cleaned["data_quality"] == "SENSOR_ERROR"].iloc[0]
    assert pd.isna(err_row["voltage"])
    assert pd.isna(err_row["power"])


def test_extract_rolling_features_keeps_original_columns_and_windows() -> None:
    cleaned, _ = clean_telemetry_dataframe(_sample_raw_dataframe())
    featured = extract_rolling_features(cleaned, FeatureConfig(windows_seconds=(5, 10, 30)))

    assert len(featured) == len(cleaned)
    for orig_col in ["timestamp", "device_id", "voltage", "current", "power", "data_quality"]:
        assert orig_col in featured.columns

    for w in (5, 10, 30):
        for suffix in [
            "voltage_mean",
            "voltage_min",
            "voltage_max",
            "voltage_std",
            "current_mean",
            "current_max",
            "power_mean",
            "power_std",
            "voltage_roc",
            "current_roc",
            "power_roc",
        ]:
            assert f"w{w}s_{suffix}" in featured.columns

    # On row 2 (t=+2s, voltage 230 -> 232), 5s window mean is 231.0 and roc is +1.0 V/s.
    row2 = featured.iloc[1]
    assert np.isclose(row2["w5s_voltage_mean"], 231.0)
    assert np.isclose(row2["w5s_voltage_roc"], 1.0)


def test_phase2_pipeline_exports_csvs_and_report(tmp_path: Path) -> None:
    raw_csv = tmp_path / "raw.csv"
    _sample_raw_dataframe().to_csv(raw_csv, index=False)

    out_dir = tmp_path / "processed"
    report_path = tmp_path / "quality.md"
    _, _, summary = run_phase2_pipeline([raw_csv], out_dir, report_path)

    assert summary.output_rows == 5
    assert (out_dir / "gridguard_cleaned.csv").exists()
    assert (out_dir / "gridguard_features.csv").exists()
    assert (out_dir / "cleaning_summary.json").exists()
    assert report_path.exists()
    assert "GridGuard Data Quality Report" in report_path.read_text(encoding="utf-8")


def test_clean_telemetry_coalesces_db_and_raw_csv_columns() -> None:
    mixed = pd.DataFrame(
        [
            {
                "timestamp": "2026-12-06 19:00:00.123456",
                "device_id": "node-1",
                "seq": 1,
                "uptime_ms": 1000,
                "ok": True,
                "voltage": 245.0,
                "current": 0.0,
                "power": 0.0,
                "energy": 0.01,
                "frequency": 50.0,
                "power_factor": 0.0,
                "data_quality": "VALID",
            },
            {
                "timestamp_utc": "2026-12-06T18:34:47.654321+00:00",
                "device_id": "node-1",
                "seq": 2,
                "uptime_ms": 3000,
                "ok": "true",
                "voltage": 246.5,
                "current": 0.15,
                "power": 24.0,
                "energy": 0.01,
                "frequency": 50.0,
                "pf": 0.66,
                "data_quality": "VALID",
            },
        ]
    )
    cleaned, summary = clean_telemetry_dataframe(mixed)
    assert summary.invalid_timestamp_rows == 0
    assert summary.valid_rows == 2
    assert cleaned["power_factor"].notna().all()

    # Different boot sessions with identical (device_id, seq, uptime_ms) must NOT be collapsed.
    reboot_mixed = pd.DataFrame(
        [
            {
                "timestamp": "2026-12-06T19:00:00+00:00",
                "device_id": "node-1",
                "seq": 1,
                "uptime_ms": 2000,
                "ok": True,
                "voltage": 245.0,
                "current": 0.0,
                "power": 0.0,
                "energy": 0.01,
                "frequency": 50.0,
                "power_factor": 0.0,
            },
            {
                "timestamp": "2026-12-09T16:25:00+00:00",
                "device_id": "node-1",
                "seq": 1,
                "uptime_ms": 2000,
                "ok": True,
                "voltage": 244.0,
                "current": 0.0,
                "power": 0.0,
                "energy": 0.07,
                "frequency": 49.9,
                "power_factor": 0.0,
            },
        ]
    )
    cleaned_rb, summary_rb = clean_telemetry_dataframe(reboot_mixed)
    assert summary_rb.duplicates_removed == 0
    assert summary_rb.output_rows == 2
