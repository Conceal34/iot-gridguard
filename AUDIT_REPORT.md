# GridGuard Repository Audit Report

**Initial Audit Date:** 2026-12-09  
**Post-Remediation Verification Date:** 2026-12-09  
**Repository:** `https://github.com/Conceal34/iot-gridguard` (local workspace `E:\work\iot_project\iot-gridguard`)

---

## 1. Status Classification Summary (Post-Remediation)

| Subsystem | Implemented & Tested | Implemented (Verified Locally / Partial Live) | Partially Implemented / Conditional | Unverified / Remaining Human Action |
|---|---|---|---|---|
| **ESP32 Firmware** (`arduino/iot-gridguard-arduino/`) | Wi-Fi batch HTTP POST, 60-sample RAM ring buffer, PZEM-004T UART2 sampling | Live Wi-Fi -> EC2 ingestion (`gridguard-node-1` online) & live USB Serial `COM3` streaming verified | `https://` branch uses `setInsecure()`; `MODE:USB` serial command not implemented in `.ino` | CA root pinning + flashing `HTTPS` URL once EC2 domain/TLS is provisioned |
| **USB Serial Gateway** (`gateway/`) | Parser, validator, continuity, auto-reconnect, CSV logger, **Mode A backend batch forwarder + retry + dedup** (`7/7` tests pass) | Live `COM3` (`CP210x`, no-DTR-reset) -> local FastAPI DB persistence + Mode A/B overlap dedup verified (`accepted=0, dups=6`) | Sends `MODE:USB\n` handshake (firmware ignores safely while dedup prevents backend duplicates) | Long-duration serial + Wi-Fi outage field test against live EC2 |
| **ML Pipeline & Data** (`ml/`, `data/`) | Phase 2 cleaning & rolling features (`4/4` tests); Phase 3 rules, IF, RF guard, labeled capture workflow (`7/7` tests) | **`iforest-live-v3`** trained with `--balance-regimes` (`465` fit / `602` unseen test): **0.00% FP** across unseen idle (`534`), laptop (`59`), and iron (`9`) | `3` transient samples flagged on `0->949 W` iron turn-on step; Model C (`RandomForest`) un-trained (`0` verified fault labels) | Capture controlled fault labels (`sensor_error`, `voltage_sag`, etc.) via `collect_labeled_session.py` before running `train-rf` |
| **Backend API & DB** (`backend/`) | 6-table schema, Alembic `0001`/`0002`, reboot-safe dedup, background inference, API key auth (writes + optional reads), proxy-aware rate limit, CORS & health hardening (`5/5` tests pass on SQLite) | Live PostgreSQL 16 persistence on EC2 verified (`664+` readings) | Production EC2 still runs pre-audit commit `7f06ece` pending user deployment approval | Redeploy updated backend/model to EC2 with user approval; run PostgreSQL integration test in CI/Docker |
| **Frontend & Android APK** (`frontend/`) | React + Vite + TS + Tailwind + Recharts (`tsc -b && vite build` passes); `npx cap sync android` passes; Docker APK build succeeds (`3.98 MB`) | Web dashboard verified live at `http://3.25.203.129/`; `frontend/dist-apk/gridguard-debug.apk` rebuilt via `android-apk.Dockerfile` | APK pre-pointed to `http://3.25.203.129/api/v1` (HTTP until HTTPS domain exists) | Install updated `gridguard-debug.apk` on physical Android phone & verify `LocalNotifications` live |
| **Infrastructure & AWS EC2** (`infrastructure/`) | Compose `.env` fix, artifact volume mount, certbot mount, Nginx security headers & TLS 1.2/1.3 template, hardened `backup_postgres.sh`, `.dockerignore` secrets exclusion | Live EC2 containers (`db`, `backend`, `frontend`, `proxy`) healthy; `5432` internal-only; `8000` loopback-only; `401` enforced on `POST` | HTTPS/TLS disabled until domain + Certbot certs exist; EC2 currently on pre-audit `docker-compose.yml` (`CHANGE_ME` DB fallback risk) | Provision domain DNS, enable Certbot HTTPS, rotate secrets, deploy hardened Compose & test backup cron |
| **Legacy Prototype** (`cloud/`) | Standalone SQLite/Chart.js/LOF prototype isolated from prod | — | — | None (retained only as legacy reference) |

---

## 2. Detailed Findings & Remediations Applied

### 2.1 Security & Secrets (Task 2)
- **Git history & firmware scan:** Inspected all 9 commits (`205ab39`..`0d71859`). No Wi-Fi passwords, API keys, DB passwords, `.env`, or `.pem` files were ever committed. `arduino/iot-gridguard-arduino/secrets.h` is untracked and ignored by `.gitignore:L15`.
- **Remediations completed in repo:**
  - `.dockerignore`: Added `.env`, `.env.*`, `!.env.example`, `*.pem`, `*.key`, `**/secrets.h`, `frontend/node_modules/`, `frontend/dist/`.
  - `backend/app/main.py`: Fixed `CORSMiddleware` so `allow_credentials=False` when `allow_origins=["*"]`.
  - `backend/app/core/config.py` & `security.py`: Added opt-in `REQUIRE_API_KEY_FOR_READS` (`verify_read_api_key`) across all telemetry/device/anomaly/analytics/ML read endpoints.
  - `backend/app/core/rate_limit.py` & `backend/Dockerfile`: Added proxy-header IP extraction (`X-Real-IP` / `X-Forwarded-For`), stale bucket pruning, `--proxy-headers`, and rate-limiting on `/anomalies/{id}/label` and `/ml/reload`.
  - `backend/app/api/v1/health.py`: Removed raw DB exception string from HTTP `503` detail (logged server-side only).
  - `infrastructure/docker-compose.yml`: Passed `../.env` via `env_file` to `db` and removed `${POSTGRES_PASSWORD:-CHANGE_ME}` overrides that broke root `.env` resolution; mounted `../ml/models/artifacts` and `./nginx/certbot`.
  - `infrastructure/nginx/default.conf`: Added `server_tokens off;`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, and updated commented HTTPS block to Nginx 1.27 syntax (`http2 on;`, AEAD/ECDHE ciphers, HSTS).
  - `infrastructure/aws/backup_postgres.sh`: Sourced root `.env`, used absolute repo paths + `--env-file`, atomic temp file write, `chmod 600`, and 14-day retention pruning.
- **Credential Rotation Recommendations:**
  1. **Rotate `POSTGRES_PASSWORD` on EC2** (because Compose without `--env-file .env` fell back to `CHANGE_ME` on current EC2).
  2. **Rotate `GRIDGUARD_API_KEY` on EC2 and `secrets.h`** once HTTPS is active (previously transmitted over cleartext HTTP `http://3.25.203.129`).
  3. **Consider rotating Wi-Fi hotspot passphrase** if `secrets.h` was shared outside trusted local hardware.

### 2.2 Gateway & Hardware Integration (Task 5)
- **Fixed:** Added `gateway/app/backend_client.py` (`BackendBatchForwarder`) and `--backend-url` / `--api-key` / `--batch-size` / `--event-label` flags to `gateway/app/main.py` so Mode A (`ESP32 -> USB Serial -> Python Gateway -> Backend`) works end-to-end with bounded buffering, retry recovery, and in-gateway duplicate suppression.
- **Fixed:** Updated `ESP32SerialReader` (`gateway/app/serial_reader.py`) to open serial ports without asserting DTR/RTS (`_open_serial_no_dtr`), preventing forced ESP32 hardware reboots when attaching to `COM3`.
- **Fixed:** Updated `backend/app/services/ingestion.py` (`ingest_readings`) to salt `dedup_key` when matching `(device_id, seq, uptime_ms)` timestamps are `> 300s` apart (preventing post-reboot collision while preserving Mode A + Mode B overlap dedup), unified `device_id` handling, guarded concurrent `_ensure_device` / `_update_device_status` inserts, and fixed `ReadingItemIn` so glitched out-of-range samples store as `OUT_OF_RANGE` instead of failing the batch with `422`.

### 2.3 ML Pipeline & Data Quality (Tasks 3 & 4)
- **Fixed:** `ml/preprocessing/cleaner.py` had three bugs uncovered during validation:
  1. `_normalize_schema` failed to coalesce `timestamp_utc`/`pf` when concatenated with DB `timestamp`/`power_factor`.
  2. `pd.to_datetime(..., utc=True, errors="coerce")` coerced ISO `T`/`Z` timestamps to `NaT` when mixed with SQLite naive strings (`format="mixed"` fixed this).
  3. `clean_telemetry_dataframe` deduplicated across distinct boot sessions by `(device_id, seq, uptime_ms)` without boot-epoch context (fixed with 5-minute boot-epoch bucket).
- **Fixed:** `ml/training/train_random_forest.py` now filters sparse classes (`< 5` samples) before train/test split; `ml/evaluation/evaluator.py` no longer marks unlabeled evaluations as `VERIFIED` (`UNLABELED BASELINE` when `labeled_anomalies_in_test == 0`); `backend/app/schemas/telemetry.py` `MLPredictIn` now supports `pf` and rolling fields; `backend/app/services/inference_service.py` adds `threading.Lock()` around engine cache and syncs `rf_bundle`.
- **Added:** `ml/training/collect_labeled_session.py` for controlled labelled data collection (`capture`, `label-db`, `status`, `train-rf`).

### 2.4 Frontend & Android Capacitor (Task 6)
- **Fixed:** `App.tsx` now clears `health` on fetch failure (no stale `API OK`), initializes `notificationsEnabled` from permissions, adds in-flight request guard, shows spinner on manual refresh, and skips desktop-only polls in mobile mode.
- **Fixed:** `notifications.ts` tracks `LAST_NOTIFIED_KEY` only when authorized, suppresses historical flood on first run, notifies all new batch faults, and omits inexact `schedule.at` on Android 14+.
- **Fixed:** `ExplainableFaultCard.tsx` resets `selectedLabel` on `event.id` change and displays `401`/network errors; `ServerSettingsModal.tsx` refreshes form inputs on open; `OverviewPage.tsx` matches `device_id`; `MLInsightsPage.tsx` handles empty inputs cleanly; `capacitor.config.ts` drops missing `ic_stat_icon_config_sample`.

---

## 3. Verification Results (Latest Runs)

- **Automated Test Suite (`pytest -v gateway/tests/ ml/tests/ backend/tests/`):** **22/22 passed** (`gateway`: 7, `ml/phase2`: 4, `ml/phase3`: 6, `backend`: 4, `e2e`: 1).
- **Frontend Build & Capacitor Sync:** `npx tsc --noEmit`, `npm run build`, and `npx cap sync android` all exited `0`.
- **Live Hardware Validation (`COM3`):** Captured 6 live ESP32 readings (`seq=236..241`, `243.6–244.4 V`, `49.8 Hz`) via Mode A without resetting ESP32; verified retry recovery on timeout, DB + ML persistence (`6` rows), and Mode A + Mode B overlap dedup (`accepted=0, duplicates_ignored=6`).
- **Live EC2 Read-Only Check (`3.25.203.129`):** Verified `4` Docker containers up, Postgres persistence (`infrastructure_gridguard_pg_data`, `664+` live rows), `HTTP 200` on `/api/v1/health` & `/`, `HTTP 401` on unauthenticated `POST /api/v1/readings/batch`, and `HTTPS` currently unreachable (pending domain + certs).
