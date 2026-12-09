"""Model B: Reproducible Isolation Forest training script using Joblib persistence."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
import sys
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ml.evaluation.evaluator import (  # noqa: E402
    evaluate_binary_predictions,
    split_chronological,
    write_evaluation_report,
)
from ml.models.inference import (  # noqa: E402
    DEFAULT_ARTIFACTS_DIR,
    IF_FEATURE_COLUMNS,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
MIN_PRODUCTION_SAMPLES = 300


def _prepare_feature_frame(df: pd.DataFrame, feature_cols: list[str]) -> pd.DataFrame:
    """Select required features and deterministically impute rolling cold-start NaNs."""
    work = df.copy()
    if "power_factor" not in work.columns and "pf" in work.columns:
        work["power_factor"] = work["pf"]
    if "w10s_power_mean" not in work.columns and "power" in work.columns:
        work["w10s_power_mean"] = work["power"]

    for col in feature_cols:
        if col not in work.columns:
            work[col] = 0.0
        work[col] = pd.to_numeric(work[col], errors="coerce")

    core_cols = ["voltage", "current", "power", "frequency", "power_factor"]
    work = work.dropna(subset=[c for c in core_cols if c in feature_cols]).copy()
    for col in feature_cols:
        if col not in core_cols:
            work[col] = work[col].fillna(0.0)
    return work


NORMAL_LABELS = {"normal", "normal_idle", "normal_active_load", "normal_operation"}


def _extract_binary_labels(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray] | None:
    """Extract `(mask, y_binary)` for rows with explicit `event_label` values.

    Returns `None` when labeled rows do not contain both normal (`0`) and anomaly (`1`)
    ground-truth examples (or when all rows are normal-only for fitting).
    """
    if "event_label" not in df.columns:
        return None
    raw = df["event_label"].astype("string").fillna("").str.strip()
    mask = (raw != "").to_numpy()
    if not np.any(mask):
        return None
    labels = raw[mask].str.lower()
    y_bin = np.where(labels.isin(NORMAL_LABELS), 0, 1)
    return mask, y_bin


def _assign_load_regimes(df: pd.DataFrame) -> pd.Series:
    """Bucket rows into electrical load regimes without modifying row order."""
    return pd.cut(
        pd.to_numeric(df["power"], errors="coerce").fillna(0.0),
        bins=[-np.inf, 2.0, 100.0, 600.0, np.inf],
        labels=["idle", "low_active", "mid_active", "high_active"],
    )


def _split_regime_chronological(
    df: pd.DataFrame, train_ratio: float = 0.7
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split chronologically within each load regime so active sessions appear in both train & test."""
    if len(df) < 20 or "power" not in df.columns:
        return split_chronological(df, train_ratio=train_ratio)
    regimes = _assign_load_regimes(df)
    train_parts: list[pd.DataFrame] = []
    test_parts: list[pd.DataFrame] = []
    for name in ["idle", "low_active", "mid_active", "high_active"]:
        sub = df[regimes == name].copy()
        if sub.empty:
            continue
        if len(sub) < 4:
            train_parts.append(sub)
            continue
        tr, te = split_chronological(sub, train_ratio=train_ratio)
        train_parts.append(tr)
        test_parts.append(te)
    if not test_parts:
        return split_chronological(df, train_ratio=train_ratio)
    tr_df = pd.concat(train_parts, ignore_index=True)
    te_df = pd.concat(test_parts, ignore_index=True)
    if "timestamp" in tr_df.columns:
        tr_df = tr_df.sort_values("timestamp").reset_index(drop=True)
        te_df = te_df.sort_values("timestamp").reset_index(drop=True)
    return tr_df, te_df


def _balance_load_regimes(df: pd.DataFrame, max_ratio: float = 2.0) -> pd.DataFrame:
    """Downsample over-represented load regimes chronologically without fabricating rows."""
    if len(df) < 20 or "power" not in df.columns:
        return df
    regimes = _assign_load_regimes(df)
    counts = regimes.value_counts()
    non_empty = [int(c) for c in counts.values if c > 0]
    if len(non_empty) < 2:
        return df

    # Cap majority regime (typically idle) at max(150, max_ratio * total_active) so active
    # appliance regimes are not drowned out as <1% outliers in IsolationForest fitting.
    active_total = int(sum(c for name, c in counts.items() if name != "idle" and c > 0))
    cap = max(150, int(round(max_ratio * active_total)))
    parts: list[pd.DataFrame] = []
    for name, count in counts.items():
        if count == 0:
            continue
        group = df[regimes == name]
        if name == "idle" and len(group) > cap:
            idx = np.linspace(0, len(group) - 1, cap, dtype=int)
            parts.append(group.iloc[idx])
        else:
            parts.append(group)
    balanced = pd.concat(parts, ignore_index=False)
    return balanced.sort_index().reset_index(drop=True)


def _compute_regime_baselines(
    fit_df: pd.DataFrame, feature_cols: list[str]
) -> dict[str, dict[str, Any]]:
    """Compute per-load-regime mean/std statistics for context-aware z-score explainability."""
    if fit_df.empty or "power" not in fit_df.columns:
        return {}
    regimes = _assign_load_regimes(fit_df)
    baselines: dict[str, dict[str, Any]] = {}
    for name in ["idle", "low_active", "mid_active", "high_active"]:
        sub = fit_df[regimes == name]
        if len(sub) < 3:
            continue
        means: dict[str, float] = {}
        stds: dict[str, float] = {}
        for col in feature_cols:
            vals = pd.to_numeric(sub[col], errors="coerce").dropna()
            means[col] = round(float(vals.mean()), 6) if not vals.empty else 0.0
            std_val = float(vals.std(ddof=0)) if len(vals) > 1 else 0.0
            stds[col] = round(std_val if std_val > 1e-6 else 1.0, 6)
        baselines[name] = {"count": int(len(sub)), "means": means, "stds": stds}
    return baselines


def train_isolation_forest(
    features_csv: Path,
    artifacts_dir: Path = DEFAULT_ARTIFACTS_DIR,
    report_path: Path = REPO_ROOT / "docs" / "model_evaluation_report.md",
    metrics_json_path: Path = REPO_ROOT / "ml" / "evaluation" / "evaluation_metrics.json",
    contamination: float = 0.05,
    random_state: int = 42,
    train_ratio: float = 0.7,
    model_version: str | None = None,
    balance_regimes: bool = False,
) -> dict[str, Any]:
    """Train StandardScaler + IsolationForest chronologically and save via Joblib."""
    raw_df = pd.read_csv(features_csv)
    if "data_quality" in raw_df.columns:
        raw_df = raw_df[raw_df["data_quality"] == "VALID"].copy()
    if "timestamp" in raw_df.columns:
        raw_df["timestamp"] = pd.to_datetime(raw_df["timestamp"], format="mixed", utc=True, errors="coerce")
        raw_df = raw_df.dropna(subset=["timestamp"]).sort_values("timestamp").reset_index(drop=True)

    prepared = _prepare_feature_frame(raw_df, IF_FEATURE_COLUMNS)
    if len(prepared) < 4:
        raise ValueError(
            f"Need at least 4 VALID samples to train Isolation Forest, found {len(prepared)}"
        )

    if balance_regimes:
        train_df, test_df = _split_regime_chronological(prepared, train_ratio=train_ratio)
    else:
        train_df, test_df = split_chronological(prepared, train_ratio=train_ratio)
    train_extracted = _extract_binary_labels(train_df)
    if train_extracted is not None:
        train_mask, train_y = train_extracted
        # Fit on explicitly normal rows when available (unlabeled rows excluded if normal labels exist).
        normal_mask = np.zeros(len(train_df), dtype=bool)
        normal_mask[np.where(train_mask)[0][train_y == 0]] = True
        fit_df = train_df[normal_mask].copy() if np.any(normal_mask) else train_df.copy()
    else:
        fit_df = train_df.copy()

    if balance_regimes:
        fit_df = _balance_load_regimes(fit_df)

    scaler = StandardScaler()
    x_train_df = fit_df[IF_FEATURE_COLUMNS]
    x_train_scaled = scaler.fit_transform(x_train_df)

    model = IsolationForest(
        n_estimators=100,
        contamination=contamination,
        random_state=random_state,
    )
    model.fit(x_train_scaled)

    experimental = len(fit_df) < MIN_PRODUCTION_SAMPLES
    version = model_version or f"iforest-v{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
    trained_at = datetime.now(timezone.utc).isoformat()

    regime_baselines = _compute_regime_baselines(fit_df, IF_FEATURE_COLUMNS)

    bundle = {
        "model_type": "IsolationForest",
        "model_version": version,
        "trained_at_utc": trained_at,
        "experimental": experimental,
        "training_samples": int(len(fit_df)),
        "min_production_samples": MIN_PRODUCTION_SAMPLES,
        "feature_columns": list(IF_FEATURE_COLUMNS),
        "preprocessing": {"scaler": "StandardScaler"},
        "hyperparameters": {
            "n_estimators": 100,
            "contamination": contamination,
            "random_state": random_state,
            "balance_regimes": balance_regimes,
        },
        "regime_baselines": regime_baselines,
        "scaler": scaler,
        "model": model,
    }

    artifacts_dir.mkdir(parents=True, exist_ok=True)
    versioned_path = artifacts_dir / f"{version}.joblib"
    latest_path = artifacts_dir / "isolation_forest_latest.joblib"
    joblib.dump(bundle, versioned_path)
    joblib.dump(bundle, latest_path)

    x_test_scaled = scaler.transform(test_df[IF_FEATURE_COLUMNS])
    raw_preds = model.predict(x_test_scaled)
    y_pred = np.where(raw_preds == -1, 1, 0)
    test_extracted = _extract_binary_labels(test_df)
    y_true: np.ndarray | None = None
    eval_y_pred = y_pred
    test_ts = test_df["timestamp"] if "timestamp" in test_df.columns else None
    if test_extracted is not None:
        test_mask, labeled_y = test_extracted
        # Only compute confusion-matrix metrics if labeled rows cover both normal (0) and anomaly (1)
        # OR cover the entire test split.
        has_both_classes = np.any(labeled_y == 0) and np.any(labeled_y == 1)
        if np.all(test_mask) or has_both_classes:
            y_true = labeled_y
            eval_y_pred = y_pred[test_mask]
            if test_ts is not None:
                test_ts = test_ts.iloc[test_mask].reset_index(drop=True)

    cm_plot_path = (
        REPO_ROOT / "ml" / "evaluation" / "confusion_matrix_iforest.png"
        if y_true is not None and np.any(y_true == 1)
        else None
    )

    metrics = evaluate_binary_predictions(
        model_version=version,
        experimental=experimental,
        train_samples=len(fit_df),
        y_true=y_true,
        y_pred=eval_y_pred,
        timestamps=test_ts,
        cm_plot_path=cm_plot_path,
    )
    write_evaluation_report(
        metrics=metrics,
        report_path=report_path,
        metrics_json_path=metrics_json_path,
        extra_details={
            "source_csv": str(features_csv),
            "artifact_path": str(latest_path),
            "feature_columns": IF_FEATURE_COLUMNS,
            "hyperparameters": bundle["hyperparameters"],
        },
    )
    return {
        "model_version": version,
        "experimental": experimental,
        "training_samples": len(fit_df),
        "test_samples": len(test_df),
        "artifact_path": str(latest_path),
        "metrics": metrics.to_dict(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train GridGuard Isolation Forest (Model B)")
    parser.add_argument(
        "--input",
        type=Path,
        default=REPO_ROOT / "data" / "processed" / "gridguard_features.csv",
        help="Cleaned/featured CSV input path.",
    )
    parser.add_argument(
        "--contamination",
        type=float,
        default=0.05,
        help="Expected anomaly proportion for IsolationForest (default: 0.05).",
    )
    parser.add_argument(
        "--version",
        type=str,
        default=None,
        help="Explicit model version string.",
    )
    parser.add_argument(
        "--balance-regimes",
        action="store_true",
        help="Chronologically downsample over-represented idle regime relative to active loads.",
    )
    args = parser.parse_args(argv)

    result = train_isolation_forest(
        features_csv=args.input,
        contamination=args.contamination,
        model_version=args.version,
        balance_regimes=args.balance_regimes,
    )
    print(
        f"Trained {result['model_version']} (experimental={result['experimental']}, "
        f"train={result['training_samples']}, test={result['test_samples']}) -> {result['artifact_path']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
