# IoT GridGuard

Appliance-level power monitor using **ESP32 + PZEM-004T-100A (v4.0)** with Wi-Fi cloud ingestion, voltage correction, automatic kettle/charger detection, ML anomaly detection, **EXAI (Exact Shapley Attribution)**, and a live **Chart.js** web dashboard.

## Repository Structure

- [`src/main.cpp`](src/main.cpp) & [`platformio.ini`](platformio.ini) — Original PlatformIO PZEM test firmware.
- [`arduino/iot-gridguard-arduino/`](arduino/iot-gridguard-arduino/iot-gridguard-arduino.ino) — Converted **Arduino IDE** ESP32 sketch streaming telemetry over Wi-Fi (`POST /api/ingest`) with PZEM-004T-100A (v4.0) support.
- [`cloud/`](cloud/app.py) — **FastAPI** cloud backend + **Chart.js** dashboard:
  - Pre-seeds normal Kettle (`k10 prestige 1500w`) and Laptop/Charger (`l6 Acer Aspire v5531`) baselines on startup from [`Raghuna/Plugload-dataset`](https://github.com/Raghuna/Plugload-dataset) (cached in `cloud/data/plugload_seed.csv`).
  - Auto-detects between `kettle` and `charger` (`RandomForestClassifier` + power signature).
  - Fits voltage-correction model $\ln P = \ln P_0 + k \ln(V/V_{\text{ref}})$ and runs `LocalOutlierFactor` + **Exact Shapley ($\phi$) EXAI** + counterfactual voltage attribution.
  - Includes fixed software perturbation evaluation (`+10%`, `-10%` power, `+20%` duration, `+5 W` charger idle) and CSV export.

## Quick Start

1. **Cloud / Local Backend:**
   ```bash
   cd cloud
   pip install -r requirements.txt
   uvicorn app:app --host 0.0.0.0 --port 8000
   ```
   Open `http://localhost:8000` in your browser (or deploy `cloud/` to Render using `cloud/render.yaml`).

2. **ESP32 Arduino IDE Firmware:**
   - Open `arduino/iot-gridguard-arduino/iot-gridguard-arduino.ino` in Arduino IDE.
   - Install **esp32** board support and **`PZEM004Tv30`** (by Jakub Mandula).
   - Set your 2.4 GHz `WIFI_SSID`, `WIFI_PASSWORD`, and `SERVER_URL`, then upload.
