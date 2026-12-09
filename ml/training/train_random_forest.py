"""Model C: Supervised Random Forest classifier (only trained when labeled event data exists)."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
import sys
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import classification_report, confusion_matrix
from sklearn.preprocessing import StandardScaler

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ml.evaluation.evaluator import save_confusion_matrix_plot, split_chronological  # noqa: E402
from ml.models.inference import DEFAULT_ARTIFACTS_DIR, IF_FEATURE_COLUMNS  # noqa: E402
from ml.training.train_isolation_forest import _prepare_feature_frame  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
MIN_SAMPLES_PER_CLASS = 5


def train_random_forest(
    features_csv: Path,
    artifacts_dir: Path = DEFAULT_ARTIFACTS_DIR,
    min_samples_per_class: int = MIN_SAMPLES_PER_CLASS,
    train_ratio: float = 0.7,
    random_state: int = 42,
    model_version: str | None = None,
    cm_plot_path: Path | None = REPO_ROOT / "ml" / "evaluation" / "confusion_matrix_rf.png",
) -> dict[str, Any]:
    """Train RandomForestClassifier only if sufficient labeled event classes exist."""
    raw_df = pd.read_csv(features_csv)
    if "data_quality" in raw_df.columns:
        raw_df = raw_df[raw_df["data_quality"] == "VALID"].copy()
    if "event_label" not in raw_df.columns:
        return {"status": "skipped_no_event_label_column", "trained": False}

    raw_df["event_label"] = raw_df["event_label"].astype("string").fillna("").str.strip()
    labeled_df = raw_df[raw_df["event_label"] != ""].copy()
    if labeled_df.empty:
        return {"status": "skipped_insufficient_labeled_data", "trained": False, "labeled_rows": 0}

    counts = labeled_df["event_label"].value_counts()
    valid_classes = counts[counts >= min_samples_per_class]
    if len(valid_classes) < 2:
        return {
            "status": "skipped_insufficient_labeled_data",
            "trained": False,
            "labeled_rows": int(len(labeled_df)),
            "class_counts": counts.to_dict(),
        }

    # Filter out sparse classes below `min_samples_per_class` before chronological split.
    labeled_df = labeled_df[labeled_df["event_label"].isin(valid_classes.index)].copy()
    counts = labeled_df["event_label"].value_counts()

    if "timestamp" in labeled_df.columns:
        labeled_df["timestamp"] = pd.to_datetime(labeled_df["timestamp"], format="mixed", utc=True, errors="coerce")
        labeled_df = labeled_df.dropna(subset=["timestamp"]).sort_values("timestamp").reset_index(drop=True)

    prepared = _prepare_feature_frame(labeled_df, IF_FEATURE_COLUMNS)
    train_df, test_df = split_chronological(prepared, train_ratio=train_ratio)

    if train_df["event_label"].nunique() < 2:
        return {
            "status": "skipped_single_class_in_chronological_train",
            "trained": False,
            "class_counts": counts.to_dict(),
        }

    scaler = StandardScaler()
    x_train = scaler.fit_transform(train_df[IF_FEATURE_COLUMNS])
    y_train = train_df["event_label"].to_numpy()

    model = RandomForestClassifier(
        n_estimators=150,
        random_state=random_state,
        class_weight="balanced",
    )
    model.fit(x_train, y_train)

    x_test = scaler.transform(test_df[IF_FEATURE_COLUMNS])
    y_test = test_df["event_label"].to_numpy()
    y_pred = model.predict(x_test)

    classes = list(model.classes_)
    cm = confusion_matrix(y_test, y_pred, labels=classes)
    if cm_plot_path is not None:
        save_confusion_matrix_plot(
            cm.tolist(),
            labels=classes,
            output_path=cm_plot_path,
            title="Random Forest Confusion Matrix",
        )

    version = model_version or f"rf-v{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
    bundle = {
        "model_type": "RandomForestClassifier",
        "model_version": version,
        "trained_at_utc": datetime.now(timezone.utc).isoformat(),
        "classes": classes,
        "feature_columns": list(IF_FEATURE_COLUMNS),
        "scaler": scaler,
        "model": model,
    }
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    latest_path = artifacts_dir / "random_forest_latest.joblib"
    joblib.dump(bundle, artifacts_dir / f"{version}.joblib")
    joblib.dump(bundle, latest_path)

    report = classification_report(y_test, y_pred, output_dict=True, zero_division=0)
    return {
        "status": "trained",
        "trained": True,
        "model_version": version,
        "artifact_path": str(latest_path),
        "classes": classes,
        "classification_report": report,
        "confusion_matrix": cm.tolist(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train GridGuard Random Forest (Model C)")
    parser.add_argument(
        "--input",
        type=Path,
        default=REPO_ROOT / "data" / "processed" / "gridguard_features.csv",
    )
    args = parser.parse_args(argv)
    res = train_random_forest(args.input)
    print(res)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
