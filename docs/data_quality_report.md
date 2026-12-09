# GridGuard Data Quality Report

- **Generated (UTC):** `2026-12-06T19:16:09.564052+00:00`
- **Input raw files:** `gridguard_raw_20261206.csv`
- **Cleaned CSV:** `E:\work\iot_project\iot-gridguard\data\processed\gridguard_cleaned.csv`
- **Featured CSV:** `E:\work\iot_project\iot-gridguard\data\processed\gridguard_features.csv`
- **Rolling windows explored:** `[5, 10, 30]` seconds

## Record Audit
- Raw rows read: **13**
- Duplicates removed: **0**
- Invalid timestamp rows dropped: **0**
- Valid measurement rows: **11**
- Sensor communication error rows (`SENSOR_ERROR`): **0**
- Invalid / out-of-range / malformed rows: **2**
- Output rows preserved: **13**

## Missing Values (Output Dataset)
| Field | Missing Count |
| --- | ---: |
| `voltage` | 2 |
| `current` | 2 |
| `power` | 2 |
| `energy` | 2 |
| `frequency` | 2 |
| `power_factor` | 2 |

## IQR Outlier Investigation (`VALID` Rows)
| Field | IQR Flagged Count |
| --- | ---: |
| `voltage` | 0 |
| `current` | 2 |
| `power` | 2 |
| `frequency` | 0 |

## Valid Measurement Summary
- Time span: `2026-12-06T18:35:18.539060+00:00` to `2026-12-06T19:06:28.403847+00:00`
- Devices: `gridguard-node-1`

| Metric | Count | Mean | Std | Min | Max |
| --- | ---: | ---: | ---: | ---: | ---: |
| `voltage` | 11 | 246.7000 | 0.2923 | 246.4000 | 247.3000 |
| `current` | 11 | 0.1324 | 0.0220 | 0.1210 | 0.1800 |
| `power` | 11 | 21.7545 | 3.4877 | 20.0000 | 29.2000 |
| `energy` | 11 | 0.0671 | 0.0052 | 0.0560 | 0.0700 |
| `frequency` | 11 | 50.0000 | 0.0000 | 50.0000 | 50.0000 |
| `power_factor` | 11 | 0.6682 | 0.0039 | 0.6600 | 0.6700 |
