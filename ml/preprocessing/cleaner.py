"""Phase 2 data cleaning, validation, duplicate removal, and normalization.

Preserves original raw CSV files untouched while producing normalized,
deduplicated datasets with explicit `data_quality`, `event_label`, and
non-destructive outlier investigation flags.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

STANDARD_COLUMNS = [
    "timestamp",
    "device_id",
    "voltage",
    "current",
    "power",
    "energy",
    "frequency",
    "power_factor",
    "data_quality",
    "event_label",
]

NUMERIC_COLUMNS = ["voltage", "current", "power", "energy", "frequency", "power_factor"]


@dataclass(frozen=True)
class CleaningBounds:
    """Physical bounds for PZEM-004T-100A (v4.0) sanity checks."""

    min_voltage_v: float = 50.0
    max_voltage_v: float = 300.0
    max_current_a: float = 100.0
    max_power_w: float = 26000.0
    min_frequency_hz: float = 40.0
    max_frequency_hz: float = 70.0


@dataclass(frozen=True)
class CleaningSummary:
    """Audit counts from running `clean_telemetry_dataframe`."""

    raw_rows: int
    duplicates_removed: int
    invalid_timestamp_rows: int
    valid_rows: int
    sensor_error_rows: int
    invalid_or_out_of_range_rows: int
    missing_counts: dict[str, int]
    outlier_counts: dict[str, int]
    output_rows: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _normalize_schema(df: pd.DataFrame) -> pd.DataFrame:
    """Map raw gateway CSV columns (`timestamp_utc`, `pf`, etc.) to standard schema."""
    out = df.copy()
    if "timestamp_utc" in out.columns:
        if "timestamp" not in out.columns:
            out["timestamp"] = out["timestamp_utc"]
        else:
            out["timestamp"] = out["timestamp"].fillna(out["timestamp_utc"])
    if "pf" in out.columns:
        if "power_factor" not in out.columns:
            out["power_factor"] = out["pf"]
        else:
            out["power_factor"] = out["power_factor"].fillna(out["pf"])
    if "event_label" not in out.columns:
        out["event_label"] = pd.NA
    if "data_quality" not in out.columns:
        out["data_quality"] = "VALID"

    for col in STANDARD_COLUMNS:
        if col not in out.columns:
            out[col] = pd.NA

    return out


def _apply_validity_rules(df: pd.DataFrame, bounds: CleaningBounds) -> pd.DataFrame:
    """Classify rows without fabricating missing sensor measurements."""
    out = df.copy()
    out["data_quality"] = out["data_quality"].fillna("VALID").astype(str).str.upper()

    for col in NUMERIC_COLUMNS:
        out[col] = pd.to_numeric(out[col], errors="coerce")

    ok_col = (
        out["ok"].astype(str).str.lower().isin({"true", "1", "yes"})
        if "ok" in out.columns
        else pd.Series(True, index=out.index)
    )
    event_col = (
        out["event"].fillna("").astype(str)
        if "event" in out.columns
        else pd.Series("", index=out.index)
    )

    is_sensor_err = (
        (out["data_quality"] == "SENSOR_ERROR")
        | (~ok_col & (event_col == "pzem_read_error"))
    )
    is_malformed = out["data_quality"] == "MALFORMED"

    # Negative values, >1.0 power factor, or missing voltage on an ok=True row are invalid.
    has_negative = (out[NUMERIC_COLUMNS] < 0).any(axis=1)
    bad_pf = out["power_factor"].notna() & (out["power_factor"] > 1.0)
    missing_v = out["voltage"].isna()
    is_invalid = (~is_sensor_err) & (~is_malformed) & (has_negative | bad_pf | missing_v)

    freq_nonzero = out["frequency"].notna() & (out["frequency"] != 0.0)
    out_of_bounds = (
        (out["voltage"] < bounds.min_voltage_v)
        | (out["voltage"] > bounds.max_voltage_v)
        | (out["current"] > bounds.max_current_a)
        | (out["power"] > bounds.max_power_w)
        | (freq_nonzero & ((out["frequency"] < bounds.min_frequency_hz) | (out["frequency"] > bounds.max_frequency_hz)))
    )
    is_oor = (~is_sensor_err) & (~is_malformed) & (~is_invalid) & out_of_bounds

    out.loc[is_sensor_err, "data_quality"] = "SENSOR_ERROR"
    out.loc[is_invalid, "data_quality"] = "INVALID"
    out.loc[is_oor, "data_quality"] = "OUT_OF_RANGE"

    # Clear spurious numeric values on non-measurement error rows; keep NaN explicit.
    out.loc[is_malformed | is_sensor_err, NUMERIC_COLUMNS] = np.nan
    return out


def _flag_iqr_outliers(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    """Investigate statistical outliers on VALID rows via 1.5*IQR without dropping them."""
    out = df.copy()
    valid_mask = out["data_quality"] == "VALID"
    outlier_counts: dict[str, int] = {}
    flag_parts = pd.Series("", index=out.index, dtype="object")

    for col in ["voltage", "current", "power", "frequency"]:
        series = out.loc[valid_mask, col].dropna()
        if len(series) < 4:
            outlier_counts[col] = 0
            continue
        q1 = float(series.quantile(0.25))
        q3 = float(series.quantile(0.75))
        iqr = q3 - q1
        if iqr <= 0.0:
            outlier_counts[col] = 0
            continue
        lower = q1 - 1.5 * iqr
        upper = q3 + 1.5 * iqr
        is_out = valid_mask & out[col].notna() & ((out[col] < lower) | (out[col] > upper))
        outlier_counts[col] = int(is_out.sum())
        if outlier_counts[col] > 0:
            flag_parts.loc[is_out] = flag_parts.loc[is_out].apply(
                lambda prev, name=col: f"{prev};{name}_iqr" if prev else f"{name}_iqr"
            )

    out["outlier_flags"] = flag_parts
    return out, outlier_counts


def clean_telemetry_dataframe(
    raw_df: pd.DataFrame,
    bounds: CleaningBounds | None = None,
    drop_non_valid: bool = False,
) -> tuple[pd.DataFrame, CleaningSummary]:
    """Normalize timestamps, deduplicate, validate, and flag outliers."""
    active_bounds = bounds or CleaningBounds()
    raw_count = len(raw_df)
    df = _normalize_schema(raw_df)

    df["device_id"] = df["device_id"].fillna("unknown-device").astype(str).str.strip()
    df["timestamp"] = pd.to_datetime(df["timestamp"], format="mixed", utc=True, errors="coerce")
    invalid_ts_count = int(df["timestamp"].isna().sum())
    df = df.dropna(subset=["timestamp"]).copy()

    # Deduplicate by (device_id, seq, uptime_ms, 5-min boot bucket) when present so distinct
    # reboot sessions with reset counters are preserved while Mode A/B overlaps deduplicate.
    if "seq" in df.columns and "uptime_ms" in df.columns and df["seq"].notna().any():
        before_dedup = len(df)
        uptime_num = pd.to_numeric(df["uptime_ms"], errors="coerce")
        has_seq = df["seq"].notna() & uptime_num.notna()
        with_seq_df = df[has_seq].copy()
        if not with_seq_df.empty:
            epoch_s = (with_seq_df["timestamp"] - pd.Timestamp("1970-01-01T00:00:00Z")).dt.total_seconds()
            boot_epoch_s = epoch_s - (uptime_num[has_seq] / 1000.0)
            with_seq_df["_boot_bucket"] = (boot_epoch_s / 300.0).round().astype("int64")
            dedup_with_seq = with_seq_df.drop_duplicates(
                subset=["device_id", "seq", "uptime_ms", "_boot_bucket"], keep="first"
            ).drop(columns=["_boot_bucket"])
        else:
            dedup_with_seq = with_seq_df
        dedup_no_seq = df[~has_seq].drop_duplicates(
            subset=["device_id", "timestamp"], keep="first"
        )
        df = pd.concat([dedup_with_seq, dedup_no_seq], ignore_index=True)
        duplicates_removed = before_dedup - len(df)
    else:
        before_dedup = len(df)
        df = df.drop_duplicates(subset=["device_id", "timestamp"], keep="first").copy()
        duplicates_removed = before_dedup - len(df)

    df = df.sort_values(["device_id", "timestamp"]).reset_index(drop=True)
    df = _apply_validity_rules(df, active_bounds)
    df, outlier_counts = _flag_iqr_outliers(df)

    if drop_non_valid:
        df = df[df["data_quality"] == "VALID"].reset_index(drop=True)

    missing_counts = {col: int(df[col].isna().sum()) for col in NUMERIC_COLUMNS}
    summary = CleaningSummary(
        raw_rows=raw_count,
        duplicates_removed=duplicates_removed,
        invalid_timestamp_rows=invalid_ts_count,
        valid_rows=int((df["data_quality"] == "VALID").sum()),
        sensor_error_rows=int((df["data_quality"] == "SENSOR_ERROR").sum()),
        invalid_or_out_of_range_rows=int(
            df["data_quality"].isin(["INVALID", "OUT_OF_RANGE", "MALFORMED"]).sum()
        ),
        missing_counts=missing_counts,
        outlier_counts=outlier_counts,
        output_rows=len(df),
    )

    ordered_cols = STANDARD_COLUMNS + [c for c in df.columns if c not in STANDARD_COLUMNS]
    return df[ordered_cols], summary


def load_raw_csvs(input_paths: list[Path | str]) -> pd.DataFrame:
    """Read and concatenate one or more raw CSV files without modifying the originals."""
    frames = [pd.read_csv(Path(p)) for p in input_paths]
    if not frames:
        return pd.DataFrame(columns=STANDARD_COLUMNS)
    return pd.concat(frames, ignore_index=True)


def export_cleaned_csv(df: pd.DataFrame, output_path: Path | str) -> Path:
    """Write a cleaned dataframe with ISO-8601 UTC timestamps to `output_path`."""
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    to_save = df.copy()
    if pd.api.types.is_datetime64_any_dtype(to_save["timestamp"]):
        to_save["timestamp"] = to_save["timestamp"].dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    to_save.to_csv(out_path, index=False)
    return out_path
