"""Configurable rolling-window feature engineering for GridGuard telemetry.

Explores 5-second, 10-second, and 30-second windows by default while preserving
all original measurement columns alongside extracted features.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

DEFAULT_WINDOWS_SECONDS: tuple[int, ...] = (5, 10, 30)


@dataclass(frozen=True)
class FeatureConfig:
    """Configuration for rolling-window feature extraction."""

    windows_seconds: tuple[int, ...] = DEFAULT_WINDOWS_SECONDS
    valid_only_for_stats: bool = True


def _window_rate_of_change(values: pd.Series, timestamps: pd.Series, window_s: int) -> pd.Series:
    """Compute per-second rate of change between earliest and latest valid sample in window."""
    if timestamps.empty:
        return pd.Series(dtype=float, index=values.index)
    times = (timestamps - timestamps.iloc[0]).dt.total_seconds().to_numpy(dtype=float)
    vals = values.to_numpy(dtype=float)
    n = len(vals)
    result = np.full(n, np.nan, dtype=float)

    left = 0
    for right in range(n):
        if np.isnan(vals[right]):
            continue
        while left < right and (times[right] - times[left] > window_s or np.isnan(vals[left])):
            left += 1
        dt = times[right] - times[left]
        if dt > 0.0 and not np.isnan(vals[left]):
            result[right] = (vals[right] - vals[left]) / dt
        else:
            result[right] = 0.0
    return pd.Series(result, index=values.index)


def _extract_device_features(
    group: pd.DataFrame,
    config: FeatureConfig,
) -> pd.DataFrame:
    """Extract rolling features for a single device sorted chronologically."""
    out = group.sort_values("timestamp").copy()

    if config.valid_only_for_stats and "data_quality" in out.columns:
        valid_mask = out["data_quality"] == "VALID"
    else:
        valid_mask = pd.Series(True, index=out.index)

    work = pd.DataFrame(
        {
            "timestamp": out["timestamp"],
            "voltage": out["voltage"].where(valid_mask),
            "current": out["current"].where(valid_mask),
            "power": out["power"].where(valid_mask),
        },
        index=out.index,
    )

    dt_s = work["timestamp"].diff().dt.total_seconds()
    valid_dt = dt_s.where(dt_s > 0.0)
    out["voltage_roc_1step"] = (work["voltage"].diff() / valid_dt).fillna(0.0)
    out["current_roc_1step"] = (work["current"].diff() / valid_dt).fillna(0.0)
    out["power_roc_1step"] = (work["power"].diff() / valid_dt).fillna(0.0)

    indexed = work.set_index("timestamp")

    for w in config.windows_seconds:
        win_str = f"{w}s"
        prefix = f"w{w}s"
        roll_v = indexed["voltage"].rolling(win_str, min_periods=1)
        roll_c = indexed["current"].rolling(win_str, min_periods=1)
        roll_p = indexed["power"].rolling(win_str, min_periods=1)

        out[f"{prefix}_voltage_mean"] = roll_v.mean().to_numpy()
        out[f"{prefix}_voltage_min"] = roll_v.min().to_numpy()
        out[f"{prefix}_voltage_max"] = roll_v.max().to_numpy()
        out[f"{prefix}_voltage_std"] = roll_v.std(ddof=0).to_numpy()

        out[f"{prefix}_current_mean"] = roll_c.mean().to_numpy()
        out[f"{prefix}_current_max"] = roll_c.max().to_numpy()

        out[f"{prefix}_power_mean"] = roll_p.mean().to_numpy()
        out[f"{prefix}_power_std"] = roll_p.std(ddof=0).to_numpy()

        out[f"{prefix}_voltage_roc"] = _window_rate_of_change(work["voltage"], work["timestamp"], w)
        out[f"{prefix}_current_roc"] = _window_rate_of_change(work["current"], work["timestamp"], w)
        out[f"{prefix}_power_roc"] = _window_rate_of_change(work["power"], work["timestamp"], w)

    return out


def extract_rolling_features(
    cleaned_df: pd.DataFrame,
    config: FeatureConfig | None = None,
) -> pd.DataFrame:
    """Compute configurable rolling-window features while keeping all original columns."""
    active_config = config or FeatureConfig()
    if cleaned_df.empty:
        return cleaned_df.copy()

    df = cleaned_df.copy()
    df["timestamp"] = pd.to_datetime(df["timestamp"], format="mixed", utc=True)

    parts = [
        _extract_device_features(group, active_config)
        for _, group in df.groupby("device_id", sort=False)
    ]
    combined = pd.concat(parts, ignore_index=True)
    return combined.sort_values(["device_id", "timestamp"]).reset_index(drop=True)
