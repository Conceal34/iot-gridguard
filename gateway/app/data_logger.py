"""CSV raw measurement logger for the GridGuard Phase 1 Python gateway."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import os
from pathlib import Path
from typing import TextIO

from .validator import ValidatedRecord

CSV_COLUMNS = [
    "timestamp_utc",
    "device_id",
    "seq",
    "uptime_ms",
    "ok",
    "event",
    "voltage",
    "current",
    "power",
    "energy",
    "frequency",
    "power_factor",
    "data_quality",
    "validation_notes",
    "source_mode",
]


def default_csv_path(output_dir: Path | str, prefix: str = "gridguard_raw") -> Path:
    """Return a daily UTC CSV file path inside `output_dir`."""
    date_tag = datetime.now(timezone.utc).strftime("%Y%m%d")
    return Path(output_dir) / f"{prefix}_{date_tag}.csv"


class CsvDataLogger:
    """Append validated records to CSV with immediate flush for crash resilience."""

    def __init__(self, csv_path: Path | str) -> None:
        self.csv_path = Path(csv_path)
        self.csv_path.parent.mkdir(parents=True, exist_ok=True)
        self._file: TextIO | None = None
        self._writer: csv.DictWriter[str] | None = None
        self._open()

    def _open(self) -> None:
        needs_header = not self.csv_path.exists() or self.csv_path.stat().st_size == 0
        self._file = self.csv_path.open("a", encoding="utf-8", newline="")
        self._writer = csv.DictWriter(self._file, fieldnames=CSV_COLUMNS)
        if needs_header:
            self._writer.writeheader()
            self._file.flush()

    def write(self, record: ValidatedRecord) -> None:
        """Write one `ValidatedRecord` row and flush to disk."""
        if self._writer is None or self._file is None:
            raise RuntimeError("CsvDataLogger is closed")

        self._writer.writerow(
            {
                "timestamp_utc": record.timestamp_utc,
                "device_id": record.device_id,
                "seq": record.seq if record.seq is not None else "",
                "uptime_ms": record.uptime_ms if record.uptime_ms is not None else "",
                "ok": str(record.ok).lower(),
                "event": record.event or "",
                "voltage": record.voltage if record.voltage is not None else "",
                "current": record.current if record.current is not None else "",
                "power": record.power if record.power is not None else "",
                "energy": record.energy if record.energy is not None else "",
                "frequency": record.frequency if record.frequency is not None else "",
                "power_factor": record.power_factor if record.power_factor is not None else "",
                "data_quality": record.data_quality,
                "validation_notes": record.validation_notes,
                "source_mode": record.source_mode,
            }
        )
        self._file.flush()
        os.fsync(self._file.fileno())

    def close(self) -> None:
        """Flush and close the underlying CSV file handle."""
        if self._file is not None:
            try:
                self._file.flush()
            finally:
                self._file.close()
                self._file = None
                self._writer = None

    def __enter__(self) -> CsvDataLogger:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
