"""SQLite persistence layer for GridGuard cloud telemetry, events, and settings."""

from __future__ import annotations

import csv
import io
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

DEFAULT_DB_PATH = os.environ.get(
    "GRIDGUARD_DB_PATH",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "gridguard.db"),
)


def utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


class GridGuardStore:
    """Thread-safe SQLite store for sensor readings, node events, and settings."""

    def __init__(self, db_path: str = DEFAULT_DB_PATH) -> None:
        self.db_path = db_path
        db_dir = os.path.dirname(os.path.abspath(self.db_path))
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS readings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts_utc TEXT NOT NULL,
                    device_id TEXT NOT NULL,
                    appliance TEXT NOT NULL,
                    seq INTEGER,
                    uptime_ms INTEGER,
                    ok INTEGER NOT NULL,
                    voltage REAL,
                    current REAL,
                    power REAL,
                    energy REAL,
                    frequency REAL,
                    pf REAL,
                    corrected_power REAL,
                    residual REAL,
                    ml_label TEXT,
                    ml_score REAL,
                    ml_anomaly INTEGER,
                    explanation TEXT,
                    rule_id TEXT,
                    xai_json TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_readings_appliance_id
                    ON readings (appliance, id DESC);

                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts_utc TEXT NOT NULL,
                    device_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    details TEXT
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES ('active_appliance', 'auto')"
            )
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(readings)").fetchall()}
            if "xai_json" not in cols:
                conn.execute("ALTER TABLE readings ADD COLUMN xai_json TEXT")

    def get_active_appliance(self) -> str:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM settings WHERE key = 'active_appliance'"
            ).fetchone()
            return str(row["value"]) if row else "auto"

    def set_active_appliance(self, appliance: str) -> str:
        normalized = appliance.strip().lower()
        if normalized not in {"auto", "kettle", "charger"}:
            raise ValueError("Appliance must be 'auto', 'kettle', or 'charger'.")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value) VALUES ('active_appliance', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (normalized,),
            )
        return normalized

    def get_last_detected_appliance(self) -> str:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT appliance FROM readings
                WHERE ok = 1 AND appliance IN ('kettle', 'charger')
                ORDER BY id DESC
                LIMIT 1
                """
            ).fetchone()
            return str(row["appliance"]) if row else "charger"

    def get_last_device_reading(self, device_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT seq, uptime_ms, ts_utc
                FROM readings
                WHERE device_id = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (device_id,),
            ).fetchone()
            return dict(row) if row else None

    def insert_event(
        self,
        device_id: str,
        event_type: str,
        details: str = "",
        ts_utc: str | None = None,
    ) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO events (ts_utc, device_id, event_type, details)
                VALUES (?, ?, ?, ?)
                """,
                (ts_utc or utc_now_iso(), device_id, event_type, details),
            )
            return int(cur.lastrowid)

    def insert_reading(self, record: dict[str, Any]) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO readings (
                    ts_utc, device_id, appliance, seq, uptime_ms, ok,
                    voltage, current, power, energy, frequency, pf,
                    corrected_power, residual, ml_label, ml_score,
                    ml_anomaly, explanation, rule_id, xai_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.get("ts_utc") or utc_now_iso(),
                    record["device_id"],
                    record["appliance"],
                    record.get("seq"),
                    record.get("uptime_ms"),
                    1 if record.get("ok", True) else 0,
                    record.get("voltage"),
                    record.get("current"),
                    record.get("power"),
                    record.get("energy"),
                    record.get("frequency"),
                    record.get("pf"),
                    record.get("corrected_power"),
                    record.get("residual"),
                    record.get("ml_label"),
                    record.get("ml_score"),
                    1 if record.get("ml_anomaly") else 0,
                    record.get("explanation"),
                    record.get("rule_id"),
                    json.dumps(record.get("xai_attributions") or []),
                ),
            )
            return int(cur.lastrowid)

    def fetch_recent_readings(
        self, limit: int = 120, appliance: str | None = None
    ) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if appliance:
                rows = conn.execute(
                    """
                    SELECT * FROM readings
                    WHERE appliance = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (appliance, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM readings ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        # Return chronologically (oldest -> newest) for charts
        out: list[dict[str, Any]] = []
        for r in reversed(rows):
            d = dict(r)
            raw_xai = d.get("xai_json")
            try:
                d["xai_attributions"] = json.loads(raw_xai) if raw_xai else []
            except Exception:
                d["xai_attributions"] = []
            out.append(d)
        return out

    def fetch_valid_readings(
        self, appliance: str | None = None, limit: int = 1000
    ) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if appliance:
                rows = conn.execute(
                    """
                    SELECT * FROM readings
                    WHERE ok = 1 AND appliance = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (appliance, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM readings
                    WHERE ok = 1
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def fetch_recent_events(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    def clear_all(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM readings")
            conn.execute("DELETE FROM events")

    def export_csv(self) -> str:
        rows = self.fetch_recent_readings(limit=10000)
        buf = io.StringIO()
        fieldnames = [
            "id",
            "ts_utc",
            "device_id",
            "appliance",
            "seq",
            "uptime_ms",
            "ok",
            "voltage",
            "current",
            "power",
            "energy",
            "frequency",
            "pf",
            "corrected_power",
            "residual",
            "ml_label",
            "ml_score",
            "ml_anomaly",
            "rule_id",
            "explanation",
        ]
        writer = csv.DictWriter(buf, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k) for k in fieldnames})
        return buf.getvalue()
