# GridGuard Architecture

## End-to-End Architecture

```text
PZEM-004T-100A (v4.0)
   │ UART2 (9600 baud, 8N1, GPIO 16/17)
   ▼
ESP32 Firmware (`arduino/iot-gridguard-arduino/iot-gridguard-arduino.ino`)
   │ 2s sampling, 60-sample circular RAM buffer
   │ 5-reading batch POST every 10s over 2.4 GHz Wi-Fi / Mobile Hotspot
   ▼
Nginx Reverse Proxy (HTTPS / TLS)  [`infrastructure/nginx/default.conf`]
   │
   ├──▶ /api/v1/* ──▶ FastAPI Backend (`backend/`)
   │                     ├── PostgreSQL + Alembic (6 normalized tables)
   │                     └── BackgroundTasks ──▶ ML Inference Engine (`ml/`)
   │                                                ├── Model A: RuleBasedDetector
   │                                                ├── Model B: IsolationForest (Joblib)
   │                                                └── Feature z-score explainability
   │
   └──▶ /*        ──▶ React + TypeScript + Recharts Web Dashboard (`frontend/`)
                         └── Same codebase compiled via Capacitor into `gridguard-debug.apk`
```

## Key Interfaces
- **Batch Ingest:** `POST /api/v1/readings/batch` (`X-API-Key` header, idempotent `(device_id, dedup_key)`).
- **Anomaly Explainability:** `GET /api/v1/anomalies` returns `explanation`, `triggered_rules`, `feature_contributions` (observed vs. baseline mean + z-score), `supporting_reading`, and `confirmed_label` separate from model predictions.
- **Mobile APK Mode:** Auto-enabled on Capacitor Android (or via `?mode=mobile` in browser), offering 2 focused tabs (`Live Now` + `Fault History`), `LocalNotifications` alerts on new faults, and runtime server URL/API key configuration.
