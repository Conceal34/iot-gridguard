# GridGuard — IoT Electrical Monitoring & ML Anomaly Detection Platform

GridGuard monitors AC electrical parameters (`voltage`, `current`, `power`, `energy`, `frequency`, `power_factor`) using an **ESP32 + PZEM-004T-100A (v4.0)** node, streams batched telemetry over **2.4 GHz Wi-Fi / Mobile Hotspot** to a **FastAPI + PostgreSQL** backend, runs **Rule-based + Isolation Forest** anomaly detection with explainability, and presents live & historical insights on a **React + Recharts** web dashboard and **Capacitor Android APK**.

---

## Repository Structure

- `arduino/iot-gridguard-arduino/` — ESP32 Wi-Fi batch firmware (`2s` sample, `5`-reading batch `POST /api/v1/readings/batch`, `60`-sample RAM ring buffer).
- `gateway/` — Phase 1 optional USB serial gateway (`115200` baud, auto-reconnect, mock mode, CSV capture to `data/raw/`).
- `ml/` — Phase 2 preprocessing (`cleaner.py`), `5s`/`10s`/`30s` rolling features (`extractor.py`), Phase 3 Rule-based + Isolation Forest + guarded Random Forest models, evaluation, and unified inference.
- `backend/` — Phase 4 & 5 FastAPI REST API (`/api/v1/...`), 6-table PostgreSQL/SQLite schema, Alembic migrations, idempotent deduplication, non-blocking background ML inference, API key auth, and rate limiting.
- `frontend/` — Phase 6 React + TypeScript + Vite + Tailwind + Recharts dashboard (6-page Web mode + focused 2-tab Android APK mode with local fault notifications and explainable fault cards).
- `infrastructure/` — Phase 7 Docker Compose (PostgreSQL + FastAPI + React/Nginx), TLS reverse proxy template, AWS EC2 setup & backup scripts, and `android-apk.Dockerfile`.
- `docs/` — Architecture, data quality report, ML methodology, evaluation report, AWS deployment guide, and limitations.
- `cloud/` — Legacy SQLite + Chart.js prototype retained from initial repo merge for reference.

---

## Quick Start

### 1. Run Automated Tests (Phases 1–8)
```powershell
.\.venv\Scripts\python.exe -m pytest -v gateway/tests/ ml/tests/ backend/tests/
```

### 2. Run Locally (Backend + Frontend)
```powershell
# Start FastAPI backend on port 8000 (reachable on LAN for ESP32 / Android testing)
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000

# In another terminal, start Vite frontend dev server (port 5173)
cd frontend
npm run dev
```

### 3. Run Full Stack with Docker Compose
```bash
cp .env.example .env
docker compose -f infrastructure/docker-compose.yml up -d --build
```
See [docs/aws_deployment.md](docs/aws_deployment.md) for AWS EC2 + HTTPS setup and [ARCHITECTURE.md](ARCHITECTURE.md) / [PROJECT_STATUS.md](PROJECT_STATUS.md) for system interfaces and status.
