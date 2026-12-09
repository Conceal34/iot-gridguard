"""Chronological evaluation metrics, confusion matrix plotting, and reporting."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.metrics import confusion_matrix, f1_score, precision_score, recall_score


@dataclass(frozen=True)
class EvaluationMetrics:
    """Chronological evaluation metrics for binary anomaly detection."""

    model_version: str
    experimental: bool
    train_samples: int
    test_samples: int
    labeled_anomalies_in_test: int
    precision: float | None
    recall: float | None
    f1_score: float | None
    false_positive_rate: float | None
    mean_detection_latency_s: float | None
    confusion_matrix: list[list[int]] | None
    notes: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def split_chronological(df: pd.DataFrame, train_ratio: float = 0.7) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split a time-ordered dataframe chronologically without shuffling across time."""
    if not 0.0 < train_ratio < 1.0:
        raise ValueError("train_ratio must be strictly between 0 and 1")
    ordered = df.sort_values("timestamp").reset_index(drop=True) if "timestamp" in df.columns else df.reset_index(drop=True)
    split_idx = max(1, min(len(ordered) - 1, int(len(ordered) * train_ratio)))
    return ordered.iloc[:split_idx].copy(), ordered.iloc[split_idx:].copy()


def compute_detection_latency_seconds(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    timestamps: pd.Series | None = None,
) -> float | None:
    """Compute mean seconds from each true anomaly segment onset to first predicted positive."""
    if len(y_true) == 0 or not np.any(y_true == 1):
        return None

    if timestamps is not None and not timestamps.isna().any():
        ts = pd.to_datetime(timestamps, format="mixed", utc=True)
        times = (ts - ts.iloc[0]).dt.total_seconds().to_numpy(dtype=float)
    else:
        times = np.arange(len(y_true), dtype=float)

    latencies: list[float] = []
    idx = 0
    n = len(y_true)
    while idx < n:
        if y_true[idx] == 1:
            start_idx = idx
            while idx < n and y_true[idx] == 1:
                idx += 1
            end_idx = idx
            detected = np.where(y_pred[start_idx:end_idx] == 1)[0]
            if len(detected) > 0:
                latencies.append(float(times[start_idx + detected[0]] - times[start_idx]))
        else:
            idx += 1

    if not latencies:
        return None
    return round(float(np.mean(latencies)), 4)


def save_confusion_matrix_plot(
    cm: list[list[int]],
    labels: list[str],
    output_path: Path,
    title: str = "GridGuard Confusion Matrix",
) -> Path:
    """Save a readable confusion matrix heatmap PNG using matplotlib."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    arr = np.asarray(cm, dtype=int)
    fig, ax = plt.subplots(figsize=(5, 4))
    im = ax.imshow(arr, cmap="Blues")
    ax.figure.colorbar(im, ax=ax)
    ax.set(
        xticks=np.arange(len(labels)),
        yticks=np.arange(len(labels)),
        xticklabels=labels,
        yticklabels=labels,
        ylabel="True label",
        xlabel="Predicted label",
        title=title,
    )
    thresh = arr.max() / 2.0 if arr.size else 0.0
    for i in range(arr.shape[0]):
        for j in range(arr.shape[1]):
            ax.text(
                j,
                i,
                str(arr[i, j]),
                ha="center",
                va="center",
                color="white" if arr[i, j] > thresh else "black",
            )
    fig.tight_layout()
    fig.savefig(output_path, dpi=150)
    plt.close(fig)
    return output_path


def evaluate_binary_predictions(
    model_version: str,
    experimental: bool,
    train_samples: int,
    y_true: np.ndarray | None,
    y_pred: np.ndarray,
    timestamps: pd.Series | None = None,
    cm_plot_path: Path | None = None,
) -> EvaluationMetrics:
    """Compute binary precision/recall/F1, FPR, confusion matrix, and latency."""
    test_samples = len(y_pred)
    if y_true is None or len(y_true) == 0:
        fp_rate = float(np.mean(y_pred == 1)) if test_samples > 0 else None
        return EvaluationMetrics(
            model_version=model_version,
            experimental=experimental,
            train_samples=train_samples,
            test_samples=test_samples,
            labeled_anomalies_in_test=0,
            precision=None,
            recall=None,
            f1_score=None,
            false_positive_rate=round(fp_rate, 4) if fp_rate is not None else None,
            mean_detection_latency_s=None,
            confusion_matrix=None,
            notes=(
                "No ground-truth event_label values exist in test split; "
                "precision/recall/F1 omitted rather than fabricating synthetic labels."
            ),
        )

    y_true_arr = np.asarray(y_true, dtype=int)
    y_pred_arr = np.asarray(y_pred, dtype=int)
    cm = confusion_matrix(y_true_arr, y_pred_arr, labels=[0, 1])
    tn, fp, fn, tp = (int(cm[0, 0]), int(cm[0, 1]), int(cm[1, 0]), int(cm[1, 1]))
    fpr = (fp / (fp + tn)) if (fp + tn) > 0 else 0.0
    pos_count = int(np.sum(y_true_arr == 1))

    if cm_plot_path is not None:
        save_confusion_matrix_plot(
            cm.tolist(),
            labels=["Normal (0)", "Anomaly (1)"],
            output_path=cm_plot_path,
            title=f"{model_version} Confusion Matrix",
        )

    prec = round(float(precision_score(y_true_arr, y_pred_arr, zero_division=0)), 4) if pos_count > 0 else None
    rec = round(float(recall_score(y_true_arr, y_pred_arr, zero_division=0)), 4) if pos_count > 0 else None
    f1 = round(float(f1_score(y_true_arr, y_pred_arr, zero_division=0)), 4) if pos_count > 0 else None
    latency = compute_detection_latency_seconds(y_true_arr, y_pred_arr, timestamps)

    note = (
        "Evaluated on chronological holdout with real labels."
        if not experimental
        else "EXPERIMENTAL: insufficient real training/evaluation volume; continue collecting live telemetry."
    )
    return EvaluationMetrics(
        model_version=model_version,
        experimental=experimental,
        train_samples=train_samples,
        test_samples=test_samples,
        labeled_anomalies_in_test=pos_count,
        precision=prec,
        recall=rec,
        f1_score=f1,
        false_positive_rate=round(float(fpr), 4),
        mean_detection_latency_s=latency,
        confusion_matrix=cm.tolist(),
        notes=note,
    )


def write_evaluation_report(
    metrics: EvaluationMetrics,
    report_path: Path,
    metrics_json_path: Path | None = None,
    extra_details: dict[str, Any] | None = None,
) -> None:
    """Write Markdown evaluation report and optional JSON metrics artifact."""
    generated_at = datetime.now(timezone.utc).isoformat()
    if metrics.experimental:
        status_badge = "EXPERIMENTAL (Insufficient Real Data)"
    elif metrics.labeled_anomalies_in_test == 0:
        status_badge = "UNLABELED BASELINE (Sufficient Volume, No Fault Labels in Test)"
    else:
        status_badge = "VERIFIED"

    lines = [
        "# GridGuard ML Model Evaluation Report",
        "",
        f"- **Generated (UTC):** `{generated_at}`",
        f"- **Model version:** `{metrics.model_version}`",
        f"- **Status:** **{status_badge}**",
        f"- **Chronological split:** train=`{metrics.train_samples}` rows, test=`{metrics.test_samples}` rows",
        f"- **Labeled anomaly samples in test:** `{metrics.labeled_anomalies_in_test}`",
        "",
        "## Metrics",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Precision | `{metrics.precision if metrics.precision is not None else 'N/A (unlabeled)'}` |",
        f"| Recall | `{metrics.recall if metrics.recall is not None else 'N/A (unlabeled)'}` |",
        f"| F1-score | `{metrics.f1_score if metrics.f1_score is not None else 'N/A (unlabeled)'}` |",
        f"| False-Positive Rate | `{metrics.false_positive_rate if metrics.false_positive_rate is not None else 'N/A'}` |",
        f"| Mean Detection Latency (s) | `{metrics.mean_detection_latency_s if metrics.mean_detection_latency_s is not None else 'N/A'}` |",
        "",
        "## Notes",
        metrics.notes,
        "",
    ]

    if metrics.confusion_matrix is not None:
        lines.extend(
            [
                "## Confusion Matrix (`[Normal, Anomaly]`)",
                "```text",
                str(metrics.confusion_matrix),
                "```",
                "",
            ]
        )

    if extra_details:
        lines.extend(["## Training Details", "```json", json.dumps(extra_details, indent=2), "```", ""])

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines), encoding="utf-8")

    if metrics_json_path is not None:
        metrics_json_path.parent.mkdir(parents=True, exist_ok=True)
        payload = metrics.to_dict()
        if extra_details:
            payload["training_details"] = extra_details
        metrics_json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
