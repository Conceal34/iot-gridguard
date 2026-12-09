# GridGuard Project Status

## Current Phase
- **Audit, Hardening, Hardware Mode A/B Validation, `iforest-live-v3`, Load-State Tracking & Docker APK Complete (2026-12-09):** All repository modules audited (`AUDIT_REPORT.md`), security/backend/ML/frontend fixes verified (`26/26` `pytest` passing, `tsc` + `vite build` + `cap sync android` passing), Mode A (`COM3` -> Gateway -> Backend) and Mode B (`ESP32 -> Wi-Fi -> EC2`) validated without duplicate records, `iforest-live-v3` trained across idle + laptop charger (`~10–36 W`) + iron (`~945 W`) (`ML_EVALUATION_REPORT.md`), plug-in/plug-out/load-type incident logging enabled, and `frontend/dist-apk/gridguard-debug.apk` built via Docker for Elastic IP `3.106.105.93`.
- **AWS EC2 Live Deployment (`3.106.105.93` Elastic IP):** Running `946186b` (`postgres:16-alpine`, `FastAPI`, `React`, `Nginx` over HTTP with `REQUIRE_API_KEY=true`, `iforest-live-v3`, `load_state_tracker`, `docker.service` enabled + `unless-stopped` restart policies, and daily `02:00 UTC` `backup_postgres.sh` cron). Local untracked `secrets.h` updated to `http://3.106.105.93/api/v1/readings/batch`.

## Completed Tasks
- **Task 1 (Audit):** Produced [AUDIT_REPORT.md](AUDIT_REPORT.md) classifying implemented, tested, partial, and unverified subsystems.
- **Task 2 (Security):** Verified clean git history (zero committed secrets; `secrets.h` untracked & gitignored), hardened `.dockerignore`, CORS (`allow_credentials`), `/health` error sanitization, optional `REQUIRE_API_KEY_FOR_READS`, proxy-header rate limiting, Docker Compose root `.env` loading, Nginx security headers, and `backup_postgres.sh`.
- **Task 3 (ML Validation):** Fixed mixed-ISO timestamp coercion and cross-boot deduplication bugs in `ml/preprocessing/cleaner.py`; imported `1,299` real Dec 9 EC2 rows (`idle` + `184` laptop charger `10.2–14.4 W` + `28` iron `934–949 W`) + `11` real Dec 6 active CSV rows + `690` Dec 6 DB rows (`2,000` valid rows); added `--balance-regimes` + per-regime chronological splitting, tuned `RuleConfig` (`1800 W` / `8 A`), upgraded `inference.py` z-score explanations, and trained `iforest-live-v3` (`0.00%` FP on `534` idle, `59` low-active, and `9` iron unseen holdout rows) in [ML_EVALUATION_REPORT.md](ML_EVALUATION_REPORT.md).
- **Task 4 (Labelled Workflow & Model C Guard):** Built [ml/training/collect_labeled_session.py](ml/training/collect_labeled_session.py) for controlled labelled capture/DB labeling/readiness checks, fixed rare-class filtering in `train_random_forest.py`, and kept Model C un-trained (`0` verified fault labels).
- **Task 5 (Hardware Mode A + Mode B):** Implemented Mode A backend batch forwarding + retry buffer + dedup in `gateway/app/backend_client.py` and no-DTR serial attach in `gateway/app/serial_reader.py`; fixed reboot `(seq, uptime_ms)` dedup collision and out-of-range batch handling in `backend/app/services/ingestion.py`; validated live `COM3` -> Backend ingestion and Mode A + Mode B overlap dedup (`accepted=0, duplicates_ignored=6`).
- **Task 6 (Backend / Frontend / Android):** Fixed stale `API OK` pill, label confirmation error display & state sync, notification batching/permission/Android 14 scheduling, `ServerSettingsModal` state reset, device matching, `MLPredictIn` schema alignment, and `load_state_tracker` plug-in/plug-out/load-type incidents; fixed `infrastructure/android-apk.Dockerfile` and built updated `frontend/dist-apk/gridguard-debug.apk` (`http://3.106.105.93/api/v1`) via Docker.
- **Task 7 (AWS Production Deployment & Verification):** Deployed `946186b` to EC2 (`3.106.105.93` Elastic IP), synced PostgreSQL password, re-evaluated `2,559` stored readings with `iforest-live-v3`, installed & verified daily `backup_postgres.sh` cron job, and confirmed auto-start (`docker.service` enabled + `unless-stopped` policies).

## Remaining Human Actions
1. **Flash ESP32 with Updated `secrets.h` (`3.106.105.93`) & Install Updated APK:** Open `arduino/iot-gridguard-arduino/iot-gridguard-arduino.ino` in Arduino IDE and Upload once so the ESP32 posts to `http://3.106.105.93/api/v1/readings/batch`, and install the rebuilt `frontend/dist-apk/gridguard-debug.apk` on your Android phone.
2. **Provision Domain & Enable HTTPS/TLS (Post-Demo Production Hardening):** Point a DNS A-record to `3.106.105.93`, obtain Let's Encrypt certificates (`certbot`), uncomment the `443` + HTTP->HTTPS redirect blocks in `infrastructure/nginx/default.conf`, replace `secureClient.setInsecure()` with root CA pinning, update `GRIDGUARD_SERVER_URL` to `https://...` in `secrets.h`, rotate `POSTGRES_PASSWORD` + `GRIDGUARD_API_KEY`, and rebuild APK for `https://...`.
3. **Collect Controlled Voltage/Overload Fault Labels for Model C (Optional):** Use `ml/training/collect_labeled_session.py` (`10` `sensor_error` rows already captured) alongside controlled `voltage_sag`, `voltage_swell`, and normal load windows before running `train-rf`.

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
