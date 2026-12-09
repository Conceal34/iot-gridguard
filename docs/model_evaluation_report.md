# GridGuard ML Model Evaluation Report

- **Generated (UTC):** `2026-12-09T17:17:21.895664+00:00`
- **Model version:** `iforest-live-v3`
- **Status:** **UNLABELED BASELINE (Sufficient Volume, No Fault Labels in Test)**
- **Chronological split:** train=`465` rows, test=`602` rows
- **Labeled anomaly samples in test:** `0`

## Metrics
| Metric | Value |
| --- | --- |
| Precision | `N/A (unlabeled)` |
| Recall | `N/A (unlabeled)` |
| F1-score | `N/A (unlabeled)` |
| False-Positive Rate | `0.0` |
| Mean Detection Latency (s) | `N/A` |

## Notes
No ground-truth event_label values exist in test split; precision/recall/F1 omitted rather than fabricating synthetic labels.

## Training Details
```json
{
  "source_csv": "E:\\work\\iot_project\\iot-gridguard\\data\\processed\\gridguard_live_features.csv",
  "artifact_path": "E:\\work\\iot_project\\iot-gridguard\\ml\\models\\artifacts\\isolation_forest_latest.joblib",
  "feature_columns": [
    "voltage",
    "current",
    "power",
    "frequency",
    "power_factor",
    "w10s_voltage_std",
    "w10s_power_mean",
    "w10s_power_std",
    "w10s_voltage_roc",
    "w10s_power_roc"
  ],
  "hyperparameters": {
    "n_estimators": 100,
    "contamination": 0.005,
    "random_state": 42,
    "balance_regimes": true
  }
}
```
