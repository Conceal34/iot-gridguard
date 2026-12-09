# IoT GridGuard (Arduino IDE Version)

Converted from the PlatformIO project at `https://github.com/Conceal34/iot-gridguard`.

## Files

- `iot-gridguard-arduino.ino` — Arduino IDE sketch streaming 5-reading PZEM batches over Wi-Fi (`POST /api/v1/readings/batch`).
- `secrets.h.example` — Template for `secrets.h` (copy to `secrets.h`, which is git-ignored).

## Wi-Fi & Cloud Setup

1. Copy `secrets.h.example` to `secrets.h` in this folder and set:
   - `GRIDGUARD_WIFI_SSID` and `GRIDGUARD_WIFI_PASSWORD` (ESP32 requires **2.4 GHz** Wi-Fi).
   - `GRIDGUARD_SERVER_URL`: set to your cloud URL (e.g. `https://your-domain.com/api/v1/readings/batch`) or your PC's local Wi-Fi IP (`http://<PC_IP>:8000/api/v1/readings/batch`).
   - `GRIDGUARD_API_KEY`: matching `GRIDGUARD_API_KEY` on the backend (or `""` if disabled).
2. Note: Once flashed, the ESP32 can run on any 5V USB power source without needing a laptop USB serial connection.

## Arduino IDE Setup

1. **Install ESP32 Board Support**
   - Open **File > Preferences**.
   - Add to **Additional Boards Manager URLs**:
     `https://espressif.github.io/arduino-esp32/package_esp32_index.json`
   - Open **Tools > Board > Boards Manager...**, search for **esp32** (by Espressif Systems), and install it.

2. **Install the PZEM-004T v3.0 Library**
   - Open **Sketch > Include Library > Manage Libraries...** (or the Library Manager sidebar).
   - Search for **`PZEM004Tv30`** (by **Jakub Mandula**, corresponding to `mandulaj/PZEM-004T-v30` in `platformio.ini`) and install it.

3. **Board & Tools Settings** (matching `platformio.ini`)
   - **Option A (Recommended if you don't need Huge APP):** Keep **Tools > Board > esp32 > `DOIT ESP32 DEVKIT V1`**. It uses the default 4MB partition (~1.3MB app), which is plenty for this sketch (`Partition Scheme` is hidden for this board in the ESP32 core).
   - **Option B (To match `huge_app.csv`):** Select **Tools > Board > esp32 > `ESP32 Dev Module`**, then set **Tools > Partition Scheme > `Huge APP (3MB No OTA/1MB SPIFFS)`**.
   - **Upload Speed:** Leave **Tools > Upload Speed** at `921600` (only lower it to `115200` if flashing fails).
   - **Serial Monitor Baud Rate (`115200`):** Open **Tools > Serial Monitor** (`Ctrl+Shift+M`), then select **`115200 baud`** in the dropdown on the right side of the Serial Monitor bar at the bottom.

4. **Wiring (ESP32 UART2 -> PZEM-004T-100A v4.0)**
   - **PZEM `TX`** -> ESP32 **`GPIO 16` (RX2)**
   - **PZEM `RX`** -> ESP32 **`GPIO 17` (TX2)**
   - **PZEM `GND`** -> ESP32 **`GND`**
   - **PZEM `5V` / `VCC`** -> ESP32 **`3.3V`** (if your v4.0 board supports 3.3V TTL directly) or **`5V` (`VIN`)** with a voltage divider / level shifter on `PZEM TX -> GPIO 16` if your module outputs 5V TTL.
   - **AC Mains & CT (100A model):** Connect AC `L`/`N` to the screw terminals and clamp the 100A CT around a single live wire (`L` or `N`, not both). The PZEM requires live AC mains connected to report readings (otherwise readings return `NaN`).

5. **Notes on PZEM-004T-100A (v4.0)**
   - The **v4.0** revision uses the same Modbus-RTU protocol and register map (9600 baud, 8N1) as **v3.0**, so `PZEM004Tv30` works with it directly.
   - If you ever experience `NaN`/timeout issues on ESP32 with `PZEM004Tv30`, you can also try the **`MycilaPZEM`** library (available in Arduino Library Manager), which explicitly supports both v3.0 and v4.0 modules on ESP32.
