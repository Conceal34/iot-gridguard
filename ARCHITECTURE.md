# GridGuard Architecture

## End-to-End Architecture

```text
PZEM-004T-100A (v4.0)
   │ UART2 (9600 baud, 8N1, GPIO 16/17)
   ▼
ESP32 Firmware (`arduino/iot-gridguard-arduino/iot-gridguard-arduino.ino`)
   ├── Mode B (Wi-Fi): 2s sample, 60-sample RAM buffer, 5-reading batch POST /api/v1/readings/batch
   └── Mode A (USB Serial, 115200 baud): JSON lines -> Python Gateway (`gateway/`)
                                            ├── Local CSV logging (`data/raw/`)
                                            └── Optional BackendBatchForwarder (`--backend-url`)
   ▼
Nginx Reverse Proxy (HTTP active; HTTPS/TLS template ready in `infrastructure/nginx/default.conf`)
   │
   ├──▶ /api/v1/* ──▶ FastAPI Backend (`backend/`)
   │                     ├── PostgreSQL + Alembic (6 normalized tables, reboot-safe `(device_id, dedup_key)`)
   │                     └── BackgroundTasks ──▶ ML Inference Engine (`ml/`)
   │                                                ├── Model A: RuleBasedDetector (`rule-v1.0`)
   │                                                ├── Model B: IsolationForest (`iforest-live-v2`)
   │                                                ├── Model C: RandomForestClassifier (guarded; un-trained)
   │                                                └── Feature z-score explainability
   │
   └──▶ /*        ──▶ React + TypeScript + Recharts Web Dashboard (`frontend/`)
                         └── Same codebase compiled via Capacitor into Android APK
```

## Key Interfaces
- **Batch Ingest:** `POST /api/v1/readings/batch` (`X-API-Key` header when `REQUIRE_API_KEY=true`, idempotent `(device_id, dedup_key)` across Mode A & Mode B with >5-min reboot collision protection).
- **Anomaly Explainability:** `GET /api/v1/anomalies` returns `explanation`, `triggered_rules`, `feature_contributions` (observed vs. baseline mean + z-score), `supporting_reading`, and `confirmed_label` separate from model predictions.
- **Controlled Labelling Workflow:** `ml/training/collect_labeled_session.py` (`capture`, `label-db`, `status`, `train-rf`).
- **Mobile APK Mode:** Auto-enabled on Capacitor Android (or via `?mode=mobile` in browser), offering 2 focused tabs (`Live Now` + `Fault History`), `LocalNotifications` alerts on new faults, and runtime server URL/API key configuration.
