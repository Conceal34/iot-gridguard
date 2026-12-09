# GridGuard ML Evaluation Report

**Report Date (UTC):** 2026-12-09  
**Active Model B Artifact:** `ml/models/artifacts/isolation_forest_latest.joblib` (`iforest-live-v3`)  
**Model A (Always On):** `RuleBasedDetector` (`rule-v1.0`, `power_delta_threshold_w=1800.0`, `current_delta_threshold_a=8.0`)  
**Model C (`RandomForestClassifier`):** **Not trained** (`0` verified fault labels exist; guarded skip verified)

---

## 1. Datasets Used (Strictly Real Telemetry — Zero Fabricated Readings)

| Source | Session Window (UTC) | Valid Rows | Regime & Electrical Range | Labels |
| --- | --- | --- | --- | --- |
| `data/raw/gridguard_raw_20261206.csv` | `2026-12-06T18:34Z – 19:06Z` | `11` (`+2` malformed) | **Low active:** `246.4–247.3 V`, `0.121–0.180 A`, `20.0–29.2 W`, `PF 0.66–0.67` | Unlabeled |
| `backend/gridguard_dev.db` | `2026-12-06T20:18Z – 20:42Z` | `690` | **No-load idle:** `245.5–246.4 V`, `0.0 A`, `0.0–0.5 W` | Unlabeled |
| `data/raw/gridguard_raw_20261209.csv` (read-only export from EC2) | `2026-12-09T16:25Z – 17:09Z` | `1,299` | **Multi-regime live capture:** `1,077` idle (`< 2 W`), `184` laptop charger (`10.2–14.4 W`, `0.067–0.093 A`, `PF ~0.63`), `28` iron (`934.5–949.2 W`, `3.93–3.99 A`, `237.5–237.8 V`, `PF 1.0`) + real transitions | Unlabeled |
| **Combined (`data/processed/gridguard_live_features.csv`)** | `2026-12-06T18:35Z – 17:09Z` | **`2,000`** | `1,767` idle + `195` low active + `28` high active (`+10` boundary rows) | `0` fault labels |

---

## 2. Regime-Stratified Chronological Evaluation (`iforest-live-v1` vs `v2` vs `v3`)

Training command:
```powershell
.\.venv\Scripts\python.exe ml/training/retrain_from_db.py --version iforest-live-v3 --contamination 0.005 --balance-regimes --reevaluate
```
- **Split Method:** Within each electrical regime (`idle < 2W`, `low_active 2–100W`, `high_active > 600W`), the earliest 70% formed the training pool (`1,398` rows -> idle chronologically downsampled via `--balance-regimes` to **`465` balanced training rows**: idle + laptop charger + iron) and the latest 30% formed the **unseen chronological test split (`602` rows: `534` idle, `59` low active, `9` iron)**.

### 2.1 Unseen Held-Out Behaviour Across All Three Regimes

| Model | Training Pool / Fit | Contamination | Unseen Idle (`n=534`) FP | Unseen Laptop / Low Active (`n=59`) FP | Unseen Iron / High Active (`n=9`) FP | Local Dec 6 DB Re-Eval (`n=690`) |
| --- | --- | --- | --- | --- | --- | --- |
| `iforest-live-v1` | `423` (idle only) | `0.01` | `70 / 534` (**`13.11%`**) | `0 / 59` (`0.00%`) | `9 / 9` (**`100.00%`**) | `15` events (`2.17%`) |
| `iforest-live-v2` | `955` (idle-dominated) | `0.005` | `0 / 534` (`0.00%`) | `0 / 59` (`0.00%`) | `9 / 9` (**`100.00%`**) | `0` events (`0.00%`) |
| **`iforest-live-v3`** | **`465` (regime-balanced)** | **`0.005`** | **`0 / 534` (`0.00%`)** | **`0 / 59` (`0.00%`)** | **`0 / 9` (`0.00%`)** | **`0` events (`0.00%`)** |

Mean anomaly scores for `iforest-live-v3` on unseen test splits (negative = inside normal envelope):
- `idle`: `-0.3611`
- `low_active` (laptop charger): `-0.3973`
- `high_active` (iron): `-0.0995`

### 2.2 Real Load Transition Behaviour (`RuleBasedDetector` + `iforest-live-v3`)

Evaluated across `13` real transition readings (`2026-12-09T17:08:07Z – 17:09:15Z`):
- **Laptop charger unplug (`10.3 W -> 0 W`):** `is_anomaly=False` (`normal`)
- **Iron thermostat turn-off (`934.5 W -> 0 W`):** `is_anomaly=False` (`normal`)
- **Iron plug-in step (`0 W -> 949.2 W`, `244.9 V -> 237.8 V`):**
  - Previously with `power_delta_threshold_w = 600 W`, Model A tripped `RULE_POWER_STEP_CHANGE` (`abnormal_power_variation`). After tuning `RuleConfig` (`power_delta_threshold_w=1800.0`, `current_delta_threshold_a=8.0`), **Model A no longer false-alarms on ~950 W appliance plug-ins**.
  - On the first 3 transient readings (`17:08:15–17:08:20Z`), `iforest-live-v3` classified a brief `load_transition_transient` (`score = +0.0034` to `+0.0040`, severity `low`) with regime-aware explanation and Isolation Forest `score_delta` attribution:
    > `Appliance load transition detected (score=0.0034; voltage & frequency nominal) led by 10s Voltage Ripple=2.86 V vs base 0.84 V (z=+1.63), 10s Power Ramp=115.11 W/s vs base 24.33 W/s (z=+1.91).`
  - By `17:08:22Z` (`6s` after turn-on), steady-state iron heating (`947.8–948.3 W`) returned to `is_anomaly=False` (`normal`).

### 2.3 Precision, Recall, F1 & Detection Latency

| Evaluation Basis | Precision | Recall | F1-Score | False-Positive Rate | Mean Detection Latency |
| --- | --- | --- | --- | --- | --- |
| **Real Unlabeled Chronological Test (`n=602`)** | `N/A (unlabeled)` | `N/A (unlabeled)` | `N/A (unlabeled)` | **`0.00%`** (`0/602`) | `N/A (0 real fault labels)` |
| **Deterministic Rule Probes (`RuleBasedDetector` `rule-v1.0`)** | Verified (`1.0` on unit sequence) | Verified on rule thresholds | Verified on rule thresholds | `0.00%` on normal steady-state | **`0.0 s`** on single-sample violations; **`2.0 s`** verified via `compute_detection_latency_seconds` |

Verified deterministic probes (`GridGuardInferenceEngine` with `iforest-live-v3`):
- `voltage=185.0 V` -> `under_voltage` (`Voltage 185.0V below 207.0V`)
- `voltage=262.0 V` -> `over_voltage` (`Voltage 262.0V above 253.0V`)
- `frequency=47.5 Hz` -> `abnormal_frequency` (`Frequency 47.50Hz outside [49.0, 51.0]Hz`)
- `w10s_power_roc=650.0 W/s` -> `abnormal_power_variation` (`Power rate-of-change +650.0W/s`)
- `ok=False, event="pzem_read_error"` -> `sensor_communication_failure` (`Sensor communication or quality issue (SENSOR_ERROR: pzem_read_error); not classified as an electrical fault.`)

---

## 3. Random Forest (Model C) & Labelled Data Readiness

- Checked via `ml/training/collect_labeled_session.py status`:
  - `class_counts: {}`, `min_samples_per_class: 5`, `ready_classes: []`, `ready_for_random_forest: False`.
- `RandomForestClassifier` remains intentionally un-trained until controlled fault/event sessions are recorded and labelled alongside normal sessions:
  - Suggested real windows from today's EC2 capture (for optional DB retro-labeling once fault classes are also captured):
    - Laptop charger (`low_active`): `2026-12-09T17:01:40Z` – `17:08:07Z`
    - Iron heating (`high_active`): `2026-12-09T17:08:15Z` – `17:09:10Z`
