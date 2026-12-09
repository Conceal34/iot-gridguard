# GridGuard Project Status

## Current Phase
- **Audit, Hardening, Hardware Mode A/B Validation, `iforest-live-v3` & Docker APK Complete (2026-12-09):** All repository modules audited (`AUDIT_REPORT.md`), security/backend/ML/frontend fixes verified (`pytest` passing, `tsc` + `vite build` + `cap sync android` passing), Mode A (`COM3` -> Gateway -> Backend) and Mode B (`ESP32 -> Wi-Fi -> EC2`) validated without duplicate records, `iforest-live-v3` trained across idle + laptop charger (`~10–14 W`) + iron (`~945 W`) (`ML_EVALUATION_REPORT.md`), and updated `frontend/dist-apk/gridguard-debug.apk` (`3.98 MB`) built via Docker.
- **AWS EC2 Live Deployment (`3.25.203.129`):** Currently running pre-audit commit `7f06ece` (`postgres:16-alpine`, `FastAPI`, `React`, `Nginx` over HTTP with `REQUIRE_API_KEY=true` and `iforest-live-v1`); **not modified during this audit** per production safety rules.

## Completed Tasks
- **Task 1 (Audit):** Produced [AUDIT_REPORT.md](AUDIT_REPORT.md) classifying implemented, tested, partial, and unverified subsystems.
- **Task 2 (Security):** Verified clean git history (zero committed secrets; `secrets.h` untracked & gitignored), hardened `.dockerignore`, CORS (`allow_credentials`), `/health` error sanitization, optional `REQUIRE_API_KEY_FOR_READS`, proxy-header rate limiting, Docker Compose root `.env` loading, Nginx security headers, and `backup_postgres.sh`.
- **Task 3 (ML Validation):** Fixed mixed-ISO timestamp coercion and cross-boot deduplication bugs in `ml/preprocessing/cleaner.py`; imported `1,299` real Dec 9 EC2 rows (`idle` + `184` laptop charger `10.2–14.4 W` + `28` iron `934–949 W`) + `11` real Dec 6 active CSV rows + `690` Dec 6 DB rows (`2,000` valid rows); added `--balance-regimes` + per-regime chronological splitting, tuned `RuleConfig` (`1800 W` / `8 A`), upgraded `inference.py` z-score explanations, and trained `iforest-live-v3` (`0.00%` FP on `534` idle, `59` low-active, and `9` iron unseen holdout rows) in [ML_EVALUATION_REPORT.md](ML_EVALUATION_REPORT.md).
- **Task 4 (Labelled Workflow & Model C Guard):** Built [ml/training/collect_labeled_session.py](ml/training/collect_labeled_session.py) for controlled labelled capture/DB labeling/readiness checks, fixed rare-class filtering in `train_random_forest.py`, and kept Model C un-trained (`0` verified fault labels).
- **Task 5 (Hardware Mode A + Mode B):** Implemented Mode A backend batch forwarding + retry buffer + dedup in `gateway/app/backend_client.py` and no-DTR serial attach in `gateway/app/serial_reader.py`; fixed reboot `(seq, uptime_ms)` dedup collision and out-of-range batch handling in `backend/app/services/ingestion.py`; validated live `COM3` -> Backend ingestion and Mode A + Mode B overlap dedup (`accepted=0, duplicates_ignored=6`).
- **Task 6 (Backend / Frontend / Android):** Fixed stale `API OK` pill, label confirmation error display & state sync, notification batching/permission/Android 14 scheduling, `ServerSettingsModal` state reset, device matching, and `MLPredictIn` schema alignment; fixed `infrastructure/android-apk.Dockerfile` and built updated `frontend/dist-apk/gridguard-debug.apk` (`3,981,588` bytes, default `http://3.25.203.129/api/v1`) using Docker.
- **Task 7 (AWS Production Verification):** Independently verified EC2 Docker containers, persistent PG volume, FastAPI `/health`, React UI, `401` write auth, active ESP32 Wi-Fi stream, and confirmed HTTPS/TLS is not yet active (`no letsencrypt certs`).

## Remaining Human Actions
1. **Collect Controlled Fault & Additional Appliance Data for Model C:** Use `ml/training/collect_labeled_session.py` to capture controlled `voltage_sag`, `voltage_swell`, `load_step_on`, `load_step_off`, `sensor_error` (e.g., unplugging AC mains on PZEM) alongside `normal_idle` / `normal_active_load`, then run `train-rf`.
2. **Approve & Deploy Updates to AWS EC2 (`3.25.203.129`):** Pull the updated repo on EC2, rotate `POSTGRES_PASSWORD` and `GRIDGUARD_API_KEY` in `.env` (updating `arduino/iot-gridguard-arduino/secrets.h`), and redeploy with `docker compose --env-file .env -f infrastructure/docker-compose.yml up -d --build` (which will deploy `iforest-live-v3`, tuned `RuleConfig`, and improved explanations to EC2).
3. **Provision Domain & Enable HTTPS/TLS:** Point a DNS A-record to `3.25.203.129`, obtain Let's Encrypt certificates (`certbot`), uncomment the `443` + HTTP->HTTPS redirect blocks in `infrastructure/nginx/default.conf`, pin root CA / update `GRIDGUARD_SERVER_URL` to `https://...` in `secrets.h`, and reflash the ESP32.
4. **Install & Test Updated Android APK on Physical Phone:** Install `frontend/dist-apk/gridguard-debug.apk` on an Android device (optionally enter `X-API-Key` in Settings), verify live dashboard telemetry, and test `LocalNotifications` alerts (rebuild APK again with `--build-arg VITE_API_BASE_URL=https://your-domain.com/api/v1` once HTTPS is enabled).
5. **Configure Daily EC2 Backup Cron:** Schedule `bash /home/ubuntu/iot-gridguard/infrastructure/aws/backup_postgres.sh` via `crontab`.

## Commands to Resume
From `E:\work\iot_project\iot-gridguard`:
```powershell
# Run full automated test suite
.\.venv\Scripts\python.exe -m pytest -v gateway/tests/ ml/tests/ backend/tests/

# Capture controlled labeled session over USB Serial (Mode A)
.\.venv\Scripts\python.exe ml/training/collect_labeled_session.py capture --label normal_active_load --port COM3 --max-records 300

# Check label readiness / train Random Forest when >=2 classes have >=5 verified samples
.\.venv\Scripts\python.exe ml/training/collect_labeled_session.py status
.\.venv\Scripts\python.exe ml/training/collect_labeled_session.py train-rf

# Retrain Isolation Forest after active-load collection
.\.venv\Scripts\python.exe ml/training/retrain_from_db.py --version iforest-live-v3 --contamination 0.005 --reevaluate
```
