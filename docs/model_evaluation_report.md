# GridGuard ML Model Evaluation Report

- **Generated (UTC):** `2026-12-06T20:39:31.922849+00:00`
- **Model version:** `iforest-live-v1`
- **Status:** **VERIFIED**
- **Chronological split:** train=`423` rows, test=`182` rows
- **Labeled anomaly samples in test:** `0`

## Metrics
| Metric | Value |
| --- | --- |
| Precision | `N/A (unlabeled)` |
| Recall | `N/A (unlabeled)` |
| F1-score | `N/A (unlabeled)` |
| False-Positive Rate | `0.044` |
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
    "contamination": 0.01,
    "random_state": 42
  }
}
```
