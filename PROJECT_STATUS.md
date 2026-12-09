# GridGuard Project Status

## Current Phase
- **PHASE 0–8:** Core hardware, Wi-Fi batch firmware, preprocessing, ML training/explainability, FastAPI + Alembic backend, React Web + Capacitor Android APK, Docker Compose + AWS EC2 docs, and E2E tests are implemented and verified.
- **Live System Verified:** ESP32 (`10.44.28.206`) streaming 5-reading batches over `"Ram2"` mobile hotspot to `http://10.44.28.189:8000/api/v1/readings/batch`; `iforest-live-v1` retrained on live telemetry (`423` train / `182` test, `experimental=False`); `frontend/dist-apk/gridguard-debug.apk` built (`androidScheme: "http"` + `CapacitorHttp`).

## Completed Tasks
- Cleaned legacy PlatformIO files from repository.
- Built Phase 1 USB Serial Gateway (`gateway/`) and verified on `COM3`.
- Built Phase 2 preprocessing & `5s`/`10s`/`30s` rolling features (`ml/preprocessing/`, `ml/features/`).
- Built Phase 3 Rule-based + Isolation Forest + guarded Random Forest + z-score explainability (`ml/models/`, `ml/training/`, `ml/evaluation/`).
- Retrained Model B (`iforest-live-v1`) directly from live DB via `ml/training/retrain_from_db.py --reevaluate` (reducing idle false positives from `555` down to `14` across `615` readings).
- Built Phase 4 & 5 modular FastAPI backend (`backend/`) with 6-table Alembic migrations (`0001`, `0002`), deduplication, background inference, API key auth, rate limiting, and `/api/v1/ml/reload`.
- Built Phase 6 single `frontend/` (6-page Web Dashboard + 2-tab Capacitor Android APK with `LocalNotifications`, explainable incident cards, and runtime Server URL settings) and compiled `frontend/dist-apk/gridguard-debug.apk`.
- Built Phase 7–9 Docker Compose stack, Nginx TLS reverse proxy config, AWS EC2 setup/backup scripts, E2E tests (`17/17` passing prior to final `retrain_from_db.py` addition), and `docs/`.

## Pending Tasks (For Evening Session)
- Collect active appliance load runs (e.g., laptop charger / kettle) on the ESP32 + PZEM-004T and retrain `iforest-live-v2` so Model B covers both idle and loaded regimes.
- Collect labeled fault/load-step events to train Model C (`RandomForestClassifier`).
- Run full test suite (`pytest`) after tonight's final edits and verify Android APK fault push notifications live on phone.
- Optimizations & hardening:
  - Tune Isolation Forest / load-state awareness (or dual idle/active thresholds) to minimize false positives during normal appliance plug/unplug transitions.
  - Scrub Wi-Fi credentials from `arduino/iot-gridguard-arduino/iot-gridguard-arduino.ino` into an untracked `secrets.h` before pushing to GitHub.
  - Deploy full Docker Compose stack (PostgreSQL + FastAPI + React + Nginx + HTTPS) to AWS EC2 and update ESP32 `SERVER_URL` & APK URL to the production HTTPS domain.

## Commands to Resume
From `E:\work\iot_project\iot-gridguard`:
```powershell
# Run full automated test suite
.\.venv\Scripts\python.exe -m pytest -v gateway/tests/ ml/tests/ backend/tests/

# Start FastAPI backend on Wi-Fi LAN
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000

# Retrain Isolation Forest after collecting active load data
.\.venv\Scripts\python.exe ml/training/retrain_from_db.py --version iforest-live-v2 --reevaluate
```
