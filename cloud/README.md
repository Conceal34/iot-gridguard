# GridGuard Cloud (FastAPI + ML Layer + Chart.js Website)

Cloud analytics backend and live Chart.js website for the **ESP32 + PZEM-004T-100A (v4.0)** Wi-Fi node (`D:\iot-gridguard-arduino\iot-gridguard-arduino.ino`).

## Features
- **Wi-Fi Telemetry Ingest (`POST /api/ingest`):** Receives JSON packets every 2s from ESP32 over HTTP/HTTPS and logs `pzem_read_error`, `packet_loss` (sequence gaps), and `node_power_loss` (uptime resets).
- **Voltage-Correction Model:** Fits $\ln P = \ln P_0 + k \ln(V / V_{\text{ref}})$ and compares raw power against voltage-corrected power.
- **ML Layer (`scikit-learn`):**
  - `RandomForestClassifier` to classify appliance/load state (`kettle`, `charger`, `idle`).
  - `IsolationForest` multivariate anomaly detector on `[voltage, current, power, pf, corrected_power]`.
- **Ranked Rule Explanations:** Maps anomalies and voltage-explained swings to transparent rule IDs (`RULE_VOLTAGE_SWELL_EXPLAINS_RISE`, `RULE_POWER_SURGE_POS10`, `RULE_CHARGER_IDLE_PLUS5W`, etc.).
- **Software Perturbation Suite (`GET /api/perturbations`):** Evaluates `+10%`, `-10%` power, `+20%` duration, and `+5 W` charger idle baseline shifts.
- **Chart.js Web Dashboard (`GET /`):** Real-time charts, appliance switcher (`kettle` / `charger`), rule explanation banner, perturbation results, and CSV export (`GET /api/export.csv`).

---

## 1. Test Locally on Your Wi-Fi (Instant)

```powershell
cd D:\iot-gridguard-cloud
uvicorn app:app --host 0.0.0.0 --port 8000
```

1. Open `http://localhost:8000` in your browser.
2. Find your PC's local IPv4 address (`ipconfig`), e.g. `192.168.1.42`.
3. In `D:\iot-gridguard-arduino\iot-gridguard-arduino.ino`, set:
   - `WIFI_SSID` and `WIFI_PASSWORD` (make sure your ESP32 and PC are on the same **2.4 GHz** Wi-Fi network)
   - `SERVER_URL = "http://192.168.1.42:8000/api/ingest"`
4. Upload to ESP32 — live readings will stream into the dashboard over Wi-Fi!

*(Note: If Windows Firewall prompts when `uvicorn` binds to `0.0.0.0:8000`, allow Private network access so the ESP32 can reach port `8000`.)*

---

## 2. Deploy to the Cloud (Render — Free Tier)

1. Push `D:\iot-gridguard-cloud` to a GitHub repository.
2. In [Render](https://render.com), click **New > Blueprint** (or **New > Web Service**) and select the repo (`render.yaml` is already included).
3. Once deployed, Render gives you a public URL such as `https://gridguard-cloud.onrender.com`.
4. Update `SERVER_URL` in `iot-gridguard-arduino.ino` to:
   `https://gridguard-cloud.onrender.com/api/ingest`
   and upload to the ESP32. Now your ESP32 sends data straight to the cloud over Wi-Fi and you can open the website from any phone or laptop!

*(Optional security: set an environment variable `GRIDGUARD_API_KEY` on Render and set the matching `API_KEY` in `iot-gridguard-arduino.ino`.)*
