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


def _extract_binary_labels(df: pd.DataFrame) -> np.ndarray | None:
    """Extract 0/1 anomaly ground truth when `event_label` has explicit non-empty labels."""
    if "event_label" not in df.columns:
        return None
    labels = df["event_label"].dropna().astype(str).str.strip()
    labels = labels[labels != ""]
    if len(labels) != len(df) or len(labels) == 0:
        return None
    return np.where(labels.str.lower() == "normal", 0, 1)


def train_isolation_forest(
    features_csv: Path,
    artifacts_dir: Path = DEFAULT_ARTIFACTS_DIR,
    report_path: Path = REPO_ROOT / "docs" / "model_evaluation_report.md",
    metrics_json_path: Path = REPO_ROOT / "ml" / "evaluation" / "evaluation_metrics.json",
    contamination: float = 0.05,
    random_state: int = 42,
    train_ratio: float = 0.7,
    model_version: str | None = None,
) -> dict[str, Any]:
    """Train StandardScaler + IsolationForest chronologically and save via Joblib."""
    raw_df = pd.read_csv(features_csv)
    if "data_quality" in raw_df.columns:
        raw_df = raw_df[raw_df["data_quality"] == "VALID"].copy()
    if "timestamp" in raw_df.columns:
        raw_df["timestamp"] = pd.to_datetime(raw_df["timestamp"], utc=True, errors="coerce")
        raw_df = raw_df.dropna(subset=["timestamp"]).sort_values("timestamp").reset_index(drop=True)

    prepared = _prepare_feature_frame(raw_df, IF_FEATURE_COLUMNS)
    if len(prepared) < 4:
        raise ValueError(
            f"Need at least 4 VALID samples to train Isolation Forest, found {len(prepared)}"
        )

    train_df, test_df = split_chronological(prepared, train_ratio=train_ratio)
    train_labels = _extract_binary_labels(train_df)
    if train_labels is not None and np.any(train_labels == 0):
        fit_df = train_df[train_labels == 0].copy()
    else:
        fit_df = train_df.copy()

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
        },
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
    y_true = _extract_binary_labels(test_df)
    test_ts = test_df["timestamp"] if "timestamp" in test_df.columns else None
    cm_plot_path = (
        REPO_ROOT / "ml" / "evaluation" / "confusion_matrix_iforest.png"
        if y_true is not None
        else None
    )

    metrics = evaluate_binary_predictions(
        model_version=version,
        experimental=experimental,
        train_samples=len(fit_df),
        y_true=y_true,
        y_pred=y_pred,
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
    args = parser.parse_args(argv)

    result = train_isolation_forest(
        features_csv=args.input,
        contamination=args.contamination,
        model_version=args.version,
    )
    print(
        f"Trained {result['model_version']} (experimental={result['experimental']}, "
        f"train={result['training_samples']}, test={result['test_samples']}) -> {result['artifact_path']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
