"""Controlled experimental data collection & ground-truth labelling workflow for Model C (Random Forest).

Usage examples:
  1) Capture a controlled USB serial session with a verified label:
     python ml/training/collect_labeled_session.py capture --label normal_active_load --max-records 30 --port COM3

  2) Retro-label an exact UTC window in the local database (without fabricating synthetic faults):
     python ml/training/collect_labeled_session.py label-db --label load_step_on --start 2026-12-09T17:00:00Z --end 2026-12-09T17:02:00Z

  3) Inspect label readiness across DB + labeled CSVs before attempting Random Forest training:
     python ml/training/collect_labeled_session.py status
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import sys
import threading
from typing import Any

import pandas as pd
from sqlalchemy import create_engine, text

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.app.core.config import get_settings  # noqa: E402
from gateway.app.backend_client import BackendBatchForwarder  # noqa: E402
from gateway.app.data_logger import CSV_COLUMNS, CsvDataLogger  # noqa: E402
from gateway.app.main import run_gateway  # noqa: E402
from gateway.app.serial_reader import ESP32SerialReader, MockSerialReader  # noqa: E402
from ml.features.extractor import FeatureConfig, extract_rolling_features  # noqa: E402
from ml.preprocessing.cleaner import clean_telemetry_dataframe, export_cleaned_csv  # noqa: E402
from ml.training.train_random_forest import MIN_SAMPLES_PER_CLASS, train_random_forest  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
LABELED_DIR = REPO_ROOT / "data" / "labeled"

CONTROLLED_LABELS = (
    "normal_idle",
    "normal_active_load",
    "load_step_on",
    "load_step_off",
    "voltage_sag",
    "voltage_swell",
    "overcurrent_overload",
    "sensor_error",
)


def summarize_label_readiness(
    database_url: str | None = None,
    labeled_dir: Path = LABELED_DIR,
) -> dict[str, Any]:
    """Count verified `event_label` samples across DB and `data/labeled/*.csv`."""
    db_url = database_url or get_settings().database_url
    counts: dict[str, int] = {}

    engine = create_engine(db_url, future=True)
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT event_label, COUNT(*) AS cnt
                FROM sensor_readings
                WHERE event_label IS NOT NULL AND TRIM(event_label) != ''
                GROUP BY event_label
                """
            )
        ).all()
        for label, cnt in rows:
            counts[str(label).strip()] = counts.get(str(label).strip(), 0) + int(cnt)

    if labeled_dir.is_dir():
        for csv_path in sorted(labeled_dir.glob("*.csv")):
            df = pd.read_csv(csv_path)
            if "event_label" in df.columns:
                vals = df["event_label"].dropna().astype(str).str.strip()
                vals = vals[vals != ""]
                for label, cnt in vals.value_counts().items():
                    counts[str(label)] = counts.get(str(label), 0) + int(cnt)

    ready_classes = [k for k, v in counts.items() if v >= MIN_SAMPLES_PER_CLASS]
    return {
        "class_counts": counts,
        "min_samples_per_class": MIN_SAMPLES_PER_CLASS,
        "ready_classes": ready_classes,
        "ready_for_random_forest": len(ready_classes) >= 2,
    }


def capture_labeled_serial_session(
    label: str,
    port: str = "auto",
    baud: int = 115200,
    max_records: int = 30,
    output_dir: Path = LABELED_DIR,
    backend_url: str = "",
    api_key: str = "",
    use_mock: bool = False,
) -> Path:
    """Capture a controlled serial session and persist `event_label` into a labeled CSV."""
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    raw_tmp = output_dir / f"_tmp_{label}_{stamp}.csv"
    labeled_csv = output_dir / f"gridguard_labeled_{label}_{stamp}.csv"

    stop_event = threading.Event()
    if use_mock:
        reader = MockSerialReader(interval_s=0.05, stop_event=stop_event)
    else:
        reader = ESP32SerialReader(port=port, baud_rate=baud, stop_event=stop_event)

    forwarder = (
        BackendBatchForwarder(
            backend_url=backend_url,
            api_key=api_key,
            batch_size=5,
            event_label=label,
        )
        if backend_url.strip()
        else None
    )

    with CsvDataLogger(raw_tmp) as csv_logger:
        run_gateway(
            reader=reader,
            csv_logger=csv_logger,
            max_records=max_records,
            forwarder=forwarder,
        )

    df = pd.read_csv(raw_tmp)
    if not df.empty:
        df["event_label"] = label
    else:
        df = pd.DataFrame(columns=[*CSV_COLUMNS, "event_label"])
    df.to_csv(labeled_csv, index=False)
    raw_tmp.unlink(missing_ok=True)
    return labeled_csv


def label_db_window(
    label: str,
    start_iso: str,
    end_iso: str,
    device_id: str | None = None,
    database_url: str | None = None,
) -> int:
    """Assign verified `event_label` to persisted readings within `[start_iso, end_iso]`."""
    db_url = database_url or get_settings().database_url
    start_dt = datetime.fromisoformat(start_iso.replace("Z", "+00:00"))
    end_dt = datetime.fromisoformat(end_iso.replace("Z", "+00:00"))
    if start_dt >= end_dt:
        raise ValueError("start timestamp must be strictly before end timestamp")

    engine = create_engine(db_url, future=True)
    sql = """
        UPDATE sensor_readings
        SET event_label = :label
        WHERE timestamp >= :start_ts AND timestamp <= :end_ts
    """
    params: dict[str, Any] = {
        "label": label.strip(),
        "start_ts": start_dt,
        "end_ts": end_dt,
    }
    if device_id:
        sql += " AND device_id = :device_id"
        params["device_id"] = device_id

    with engine.begin() as conn:
        result = conn.execute(text(sql), params)
        return int(result.rowcount or 0)


def attempt_random_forest_training(
    database_url: str | None = None,
    labeled_dir: Path = LABELED_DIR,
) -> dict[str, Any]:
    """Merge labeled DB rows + `data/labeled/*.csv` and run guarded Model C training."""
    db_url = database_url or get_settings().database_url
    engine = create_engine(db_url, future=True)
    frames: list[pd.DataFrame] = []
    with engine.connect() as conn:
        db_df = pd.read_sql_query(
            text(
                """
                SELECT timestamp, device_id, seq, uptime_ms, ok, event,
                       voltage, current, power, energy, frequency, power_factor,
                       data_quality, event_label
                FROM sensor_readings
                ORDER BY timestamp ASC, id ASC
                """
            ),
            conn,
        )
        if not db_df.empty:
            frames.append(db_df)

    if labeled_dir.is_dir():
        for csv_path in sorted(labeled_dir.glob("*.csv")):
            frames.append(pd.read_csv(csv_path))

    if not frames:
        return {"status": "skipped_no_data", "trained": False}

    combined = pd.concat(frames, ignore_index=True)
    cleaned_df, _ = clean_telemetry_dataframe(combined)
    featured_df = extract_rolling_features(cleaned_df, FeatureConfig(windows_seconds=(5, 10, 30)))
    out_csv = export_cleaned_csv(
        featured_df, REPO_ROOT / "data" / "processed" / "gridguard_labeled_features.csv"
    )
    return train_random_forest(out_csv)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GridGuard controlled labeled data workflow")
    sub = parser.add_subparsers(dest="command", required=True)

    cap = sub.add_parser("capture", help="Capture a labeled session from ESP32 serial")
    cap.add_argument("--label", required=True, help=f"Controlled label (e.g. {', '.join(CONTROLLED_LABELS)})")
    cap.add_argument("--port", default="auto")
    cap.add_argument("--baud", type=int, default=115200)
    cap.add_argument("--max-records", type=int, default=30)
    cap.add_argument("--backend-url", default=os.environ.get("GRIDGUARD_BACKEND_URL", ""))
    cap.add_argument("--api-key", default=os.environ.get("GRIDGUARD_API_KEY", ""))
    cap.add_argument("--mock", action="store_true")

    lbl = sub.add_parser("label-db", help="Apply verified label to a DB UTC time window")
    lbl.add_argument("--label", required=True)
    lbl.add_argument("--start", required=True)
    lbl.add_argument("--end", required=True)
    lbl.add_argument("--device-id", default=None)
    lbl.add_argument("--database-url", default=None)

    st = sub.add_parser("status", help="Inspect current verified label counts and RF readiness")
    st.add_argument("--database-url", default=None)

    tr = sub.add_parser("train-rf", help="Attempt guarded Random Forest training on verified labels")
    tr.add_argument("--database-url", default=None)

    args = parser.parse_args(argv)
    if args.command == "capture":
        out_path = capture_labeled_serial_session(
            label=args.label,
            port=args.port,
            baud=args.baud,
            max_records=args.max_records,
            backend_url=args.backend_url,
            api_key=args.api_key,
            use_mock=args.mock,
        )
        print(f"Captured labeled session -> {out_path}")
        return 0

    if args.command == "label-db":
        updated = label_db_window(
            label=args.label,
            start_iso=args.start,
            end_iso=args.end,
            device_id=args.device_id,
            database_url=args.database_url,
        )
        print(f"Labeled {updated} database rows as '{args.label}'.")
        return 0

    if args.command == "status":
        print(summarize_label_readiness(database_url=args.database_url))
        return 0

    if args.command == "train-rf":
        print(attempt_random_forest_training(database_url=args.database_url))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
