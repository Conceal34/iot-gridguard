"""Retrain Isolation Forest directly from live database telemetry (+ optional raw CSVs)."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Any

import pandas as pd
from sqlalchemy import create_engine, text

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.app.core.config import get_settings  # noqa: E402
from ml.features.extractor import FeatureConfig, extract_rolling_features  # noqa: E402
from ml.preprocessing.cleaner import clean_telemetry_dataframe, export_cleaned_csv  # noqa: E402
from ml.training.train_isolation_forest import train_isolation_forest  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]


def export_db_readings(database_url: str) -> pd.DataFrame:
    """Fetch telemetry rows from `sensor_readings` into a standardized DataFrame."""
    engine = create_engine(database_url, future=True)
    query = text(
        """
        SELECT timestamp, device_id, seq, uptime_ms, ok, event,
               voltage, current, power, energy, frequency, power_factor,
               data_quality, event_label
        FROM sensor_readings
        ORDER BY timestamp ASC, id ASC
        """
    )
    with engine.connect() as conn:
        return pd.read_sql_query(query, conn)


def retrain_from_database(
    database_url: str | None = None,
    include_raw_dir: Path | None = REPO_ROOT / "data" / "raw",
    contamination: float = 0.01,
    model_version: str | None = None,
    balance_regimes: bool = False,
) -> dict[str, Any]:
    """Export DB telemetry, run Phase 2 cleaning + features, and retrain Model B."""
    db_url = database_url or get_settings().database_url
    frames: list[pd.DataFrame] = [export_db_readings(db_url)]

    if include_raw_dir is not None and include_raw_dir.is_dir():
        for csv_path in sorted(include_raw_dir.glob("*.csv")):
            frames.append(pd.read_csv(csv_path))

    non_empty = [f for f in frames if not f.empty]
    if not non_empty:
        raise ValueError("No telemetry rows found in database or raw CSV directory.")

    combined_raw = pd.concat(non_empty, ignore_index=True)
    cleaned_df, summary = clean_telemetry_dataframe(combined_raw)
    featured_df = extract_rolling_features(cleaned_df, FeatureConfig(windows_seconds=(5, 10, 30)))

    features_out = export_cleaned_csv(
        featured_df, REPO_ROOT / "data" / "processed" / "gridguard_live_features.csv"
    )
    train_res = train_isolation_forest(
        features_csv=features_out,
        contamination=contamination,
        model_version=model_version,
        balance_regimes=balance_regimes,
    )
    return {
        "cleaning_summary": summary.to_dict(),
        "features_csv": str(features_out),
        "training_result": train_res,
    }


def reevaluate_database_readings(database_url: str | None = None) -> int:
    """Clear previous inference/anomaly rows and re-score all stored readings with latest model."""
    from backend.app.models.database import configure_database, session_scope
    from backend.app.models.tables import AnomalyEvent, InferenceResult, SensorReading
    from backend.app.services.inference_service import (
        reset_inference_engine_cache,
        run_inference_for_reading_ids,
    )
    from sqlalchemy import delete, select

    db_url = database_url or get_settings().database_url
    configure_database(db_url)
    reset_inference_engine_cache()

    with session_scope() as db:
        db.execute(delete(AnomalyEvent))
        db.execute(delete(InferenceResult))
        reading_ids = list(db.scalars(select(SensorReading.id).order_by(SensorReading.id.asc())).all())

    chunk_size = 100
    for idx in range(0, len(reading_ids), chunk_size):
        run_inference_for_reading_ids(reading_ids[idx : idx + chunk_size])
    return len(reading_ids)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Retrain GridGuard Model B from live database")
    parser.add_argument("--database-url", type=str, default=None)
    parser.add_argument("--contamination", type=float, default=0.01)
    parser.add_argument("--version", type=str, default=None)
    parser.add_argument("--no-raw-csv", action="store_true")
    parser.add_argument("--reevaluate", action="store_true")
    parser.add_argument("--balance-regimes", action="store_true")
    args = parser.parse_args(argv)

    result = retrain_from_database(
        database_url=args.database_url,
        include_raw_dir=None if args.no_raw_csv else (REPO_ROOT / "data" / "raw"),
        contamination=args.contamination,
        model_version=args.version,
        balance_regimes=args.balance_regimes,
    )
    tr = result["training_result"]
    print(
        f"Retrained {tr['model_version']} (experimental={tr['experimental']}, "
        f"train={tr['training_samples']}, test={tr['test_samples']}) -> {tr['artifact_path']}"
    )
    if args.reevaluate:
        count = reevaluate_database_readings(database_url=args.database_url)
        print(f"Re-evaluated {count} stored readings with {tr['model_version']}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
