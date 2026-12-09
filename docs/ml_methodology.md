# GridGuard ML Methodology (Phase 3)

## Overview
GridGuard's anomaly detection subsystem (`ml/`) runs independently from the web backend and combines deterministic domain rules with unsupervised machine learning:

1. **Model A — Rule-Based Detector (`ml/models/rule_detector.py`):**
   - Configurable thresholds (`RuleConfig`) tuned for single-phase `230 V / 50 Hz` supply (`±10%` nominal band: `207 V–253 V`; frequency `49.0–51.0 Hz`; current/power step and rate-of-change thresholds).
   - **Sensor fault isolation:** `SENSOR_ERROR`, `INVALID`, `MALFORMED`, or `NaN` voltage readings are explicitly routed to `sensor_communication_failure` (`sensor_fault=True`, `electrical_anomaly=False`) and are never reported as grid faults.

2. **Model B — Isolation Forest (`ml/training/train_isolation_forest.py`):**
   - Uses `StandardScaler` + `IsolationForest(n_estimators=100, random_state=42)` on 10 features:
     `voltage`, `current`, `power`, `frequency`, `power_factor`, `w10s_voltage_std`, `w10s_power_mean`, `w10s_power_std`, `w10s_voltage_roc`, `w10s_power_roc`.
   - Uses **chronological** train/test splits (`split_chronological`) to prevent temporal leakage.
   - Persisted via `joblib` (`ml/models/artifacts/isolation_forest_latest.joblib`) with version metadata and an `experimental` flag (`True` whenever fewer than `300` normal training samples exist).

3. **Model C — Random Forest Classifier (`ml/training/train_random_forest.py`):**
   - Guarded supervised multi-class classifier (`StandardScaler` + `RandomForestClassifier`).
   - Refuses to train or fabricate metrics when `event_label` has fewer than 2 classes with >= 5 samples each.

4. **Unified Inference (`ml/models/inference.py`):**
   - `GridGuardInferenceEngine` runs Model A alongside Model B (and Model C if present), falling back cleanly to rules-only mode if no `.joblib` artifact exists.
