# GridGuard — IoT Electrical Monitoring & ML Anomaly Detection Platform

GridGuard monitors AC electrical parameters (`voltage`, `current`, `power`, `energy`, `frequency`, `power_factor`) using an **ESP32 + PZEM-004T-100A (v4.0)** node, streams batched telemetry over **2.4 GHz Wi-Fi / Mobile Hotspot** (Mode B) or **USB Serial Python Gateway** (Mode A) to a **FastAPI + PostgreSQL** backend without duplicate records, runs **Rule-based + Isolation Forest** anomaly detection with explainability, and presents live & historical insights on a **React + Recharts** web dashboard and **Capacitor Android APK**.

---

## Repository Structure

- `arduino/iot-gridguard-arduino/` — ESP32 Wi-Fi + USB Serial firmware (`2s` sample, `5`-reading batch `POST /api/v1/readings/batch`, `60`-sample RAM ring buffer; credentials stored in untracked `secrets.h`).
- `gateway/` — Python USB serial gateway (`115200` baud, no-DTR-reset attach, auto-reconnect, mock mode, CSV capture to `data/raw/`, and Mode A `BackendBatchForwarder` with retry buffer & dedup).
- `ml/` — Phase 2 preprocessing (`cleaner.py`), `5s`/`10s`/`30s` rolling features (`extractor.py`), Phase 3 Rule-based + Isolation Forest (`iforest-live-v2`) + guarded Random Forest + controlled labelling workflow (`collect_labeled_session.py`).
- `backend/` — FastAPI REST API (`/api/v1/...`), 6-table PostgreSQL/SQLite schema, Alembic migrations, reboot-safe deduplication, non-blocking background ML inference, API key auth, and proxy-aware rate limiting.
- `frontend/` — React + TypeScript + Vite + Tailwind + Recharts dashboard (6-page Web mode + focused 2-tab Android APK mode with local fault notifications and explainable fault cards).
- `infrastructure/` — Docker Compose (PostgreSQL + FastAPI + React/Nginx), TLS reverse proxy template, AWS EC2 setup & backup scripts, and `android-apk.Dockerfile`.
- `docs/` — Data quality report, ML methodology, evaluation report, AWS deployment guide, and known limitations.
- `cloud/` — Legacy SQLite + Chart.js prototype retained from initial repo merge for reference (excluded from Docker builds).

---

## Quick Start

### 1. Run Automated Tests
```powershell
.\.venv\Scripts\python.exe -m pytest -v gateway/tests/ ml/tests/ backend/tests/
```

### 2. Run Locally (Backend + Frontend + Optional Mode A Gateway)
```powershell
# Start FastAPI backend on port 8000 (reachable on LAN for ESP32 / Android testing)
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000

# Optional Mode A: USB Serial -> Python Gateway -> Backend
.\.venv\Scripts\python.exe gateway/app/main.py --port auto --backend-url http://127.0.0.1:8000

# In another terminal, start Vite frontend dev server (port 5173)
cd frontend
npm run dev
```

### 3. Run Full Stack with Docker Compose
```bash
cp .env.example .env
# Edit .env with strong POSTGRES_PASSWORD and GRIDGUARD_API_KEY
docker compose --env-file .env -f infrastructure/docker-compose.yml up -d --build
```
See [docs/aws_deployment.md](docs/aws_deployment.md) for AWS EC2 + HTTPS setup, [AUDIT_REPORT.md](AUDIT_REPORT.md) for audit findings, [ML_EVALUATION_REPORT.md](ML_EVALUATION_REPORT.md) for ML results, and [PROJECT_STATUS.md](PROJECT_STATUS.md) for current status & remaining actions.
