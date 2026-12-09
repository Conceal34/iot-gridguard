"""Phase 2 CLI pipeline: clean raw CSVs, compute features, and write data quality report."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ml.features.extractor import FeatureConfig, extract_rolling_features  # noqa: E402
from ml.preprocessing.cleaner import (  # noqa: E402
    NUMERIC_COLUMNS,
    CleaningSummary,
    clean_telemetry_dataframe,
    export_cleaned_csv,
    load_raw_csvs,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def build_quality_report_markdown(
    df_cleaned: pd.DataFrame,
    summary: CleaningSummary,
    input_files: list[Path],
    cleaned_csv_path: Path,
    featured_csv_path: Path,
    windows_seconds: tuple[int, ...],
) -> str:
    """Render a factual Markdown data quality report from observed dataset statistics."""
    generated_at = datetime.now(timezone.utc).isoformat()
    valid_df = df_cleaned[df_cleaned["data_quality"] == "VALID"]

    lines = [
        "# GridGuard Data Quality Report",
        "",
        f"- **Generated (UTC):** `{generated_at}`",
        f"- **Input raw files:** {', '.join(f'`{p.name}`' for p in input_files)}",
        f"- **Cleaned CSV:** `{cleaned_csv_path}`",
        f"- **Featured CSV:** `{featured_csv_path}`",
        f"- **Rolling windows explored:** `{list(windows_seconds)}` seconds",
        "",
        "## Record Audit",
        f"- Raw rows read: **{summary.raw_rows}**",
        f"- Duplicates removed: **{summary.duplicates_removed}**",
        f"- Invalid timestamp rows dropped: **{summary.invalid_timestamp_rows}**",
        f"- Valid measurement rows: **{summary.valid_rows}**",
        f"- Sensor communication error rows (`SENSOR_ERROR`): **{summary.sensor_error_rows}**",
        f"- Invalid / out-of-range / malformed rows: **{summary.invalid_or_out_of_range_rows}**",
        f"- Output rows preserved: **{summary.output_rows}**",
        "",
        "## Missing Values (Output Dataset)",
        "| Field | Missing Count |",
        "| --- | ---: |",
    ]
    for col in NUMERIC_COLUMNS:
        lines.append(f"| `{col}` | {summary.missing_counts.get(col, 0)} |")

    lines.extend(
        [
            "",
            "## IQR Outlier Investigation (`VALID` Rows)",
            "| Field | IQR Flagged Count |",
            "| --- | ---: |",
        ]
    )
    for col, count in summary.outlier_counts.items():
        lines.append(f"| `{col}` | {count} |")

    if not valid_df.empty:
        ts_min = valid_df["timestamp"].min().isoformat()
        ts_max = valid_df["timestamp"].max().isoformat()
        lines.extend(
            [
                "",
                "## Valid Measurement Summary",
                f"- Time span: `{ts_min}` to `{ts_max}`",
                f"- Devices: {', '.join(f'`{d}`' for d in sorted(valid_df['device_id'].unique()))}",
                "",
                "| Metric | Count | Mean | Std | Min | Max |",
                "| --- | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for col in NUMERIC_COLUMNS:
            s = valid_df[col].dropna()
            if s.empty:
                lines.append(f"| `{col}` | 0 | - | - | - | - |")
            else:
                lines.append(
                    f"| `{col}` | {len(s)} | {s.mean():.4f} | {s.std(ddof=0):.4f} | "
                    f"{s.min():.4f} | {s.max():.4f} |"
                )

    lines.append("")
    return "\n".join(lines)


def run_phase2_pipeline(
    input_paths: list[Path],
    output_dir: Path,
    report_path: Path,
    windows_seconds: tuple[int, ...] = (5, 10, 30),
) -> tuple[pd.DataFrame, pd.DataFrame, CleaningSummary]:
    """Execute end-to-end Phase 2 cleaning, feature extraction, and reporting."""
    raw_df = load_raw_csvs(input_paths)
    cleaned_df, summary = clean_telemetry_dataframe(raw_df)
    featured_df = extract_rolling_features(
        cleaned_df, FeatureConfig(windows_seconds=windows_seconds)
    )

    cleaned_path = export_cleaned_csv(cleaned_df, output_dir / "gridguard_cleaned.csv")
    featured_path = export_cleaned_csv(featured_df, output_dir / "gridguard_features.csv")

    report_md = build_quality_report_markdown(
        cleaned_df,
        summary,
        input_paths,
        cleaned_path,
        featured_path,
        windows_seconds,
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report_md, encoding="utf-8")

    summary_json_path = output_dir / "cleaning_summary.json"
    summary_json_path.write_text(json.dumps(summary.to_dict(), indent=2), encoding="utf-8")
    return cleaned_df, featured_df, summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GridGuard Phase 2 Preprocessing & Feature Pipeline")
    parser.add_argument(
        "--input",
        nargs="+",
        type=Path,
        default=None,
        help="Input raw CSV path(s). Defaults to all CSVs in data/raw/.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REPO_ROOT / "data" / "processed",
        help="Output directory for cleaned and featured CSVs.",
    )
    parser.add_argument(
        "--report-path",
        type=Path,
        default=REPO_ROOT / "docs" / "data_quality_report.md",
        help="Path to write Markdown data quality report.",
    )
    parser.add_argument(
        "--windows",
        nargs="+",
        type=int,
        default=[5, 10, 30],
        help="Rolling window sizes in seconds (default: 5 10 30).",
    )
    args = parser.parse_args(argv)

    input_paths = args.input or sorted((REPO_ROOT / "data" / "raw").glob("*.csv"))
    if not input_paths:
        print("No input CSV files found.", file=sys.stderr)
        return 1

    cleaned_df, featured_df, summary = run_phase2_pipeline(
        input_paths=input_paths,
        output_dir=args.output_dir,
        report_path=args.report_path,
        windows_seconds=tuple(args.windows),
    )
    print(
        f"Phase 2 pipeline complete: raw={summary.raw_rows} valid={summary.valid_rows} "
        f"cleaned_cols={len(cleaned_df.columns)} featured_cols={len(featured_df.columns)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
