#include <WiFi.h>
#include <HTTPClient.h>
#include <WiFiClientSecure.h>
#include <PZEM004Tv30.h>

// ===================== USER CONFIGURATION =====================
// IMPORTANT: ESP32 ONLY supports 2.4 GHz Wi-Fi (it CANNOT connect to 5 GHz networks).
const char* WIFI_SSID     = "YOUR_2_4GHZ_WIFI_SSID";
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";

// Cloud or local gateway ingest URL:
//   Cloud (Render/Railway): "https://your-app.onrender.com/api/ingest"
//   Local Wi-Fi test:       "http://<YOUR_PC_IP>:8000/api/ingest"
const char* SERVER_URL    = "https://your-app.onrender.com/api/ingest";

// Optional shared secret (leave "" if API_KEY is not set on the server)
const char* API_KEY       = "";

const char* DEVICE_ID     = "gridguard-node-1";
const unsigned long SAMPLE_INTERVAL_MS = 2000;
// ==============================================================

// ESP32 UART2 (Serial2): RX = GPIO 16 (PZEM TX), TX = GPIO 17 (PZEM RX)
PZEM004Tv30 pzem(Serial2, 16, 17);

uint32_t seqNumber = 0;
unsigned long lastSampleAt = 0;

void ensureWiFiConnected() {
    if (WiFi.status() == WL_CONNECTED) {
        return;
    }

    Serial.printf("Connecting to Wi-Fi \"%s\"", WIFI_SSID);
    WiFi.mode(WIFI_STA);
    WiFi.disconnect(false, true);
    delay(100);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

    unsigned long startAttempt = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - startAttempt < 15000) {
        delay(500);
        Serial.print(".");
    }
    Serial.println();

    if (WiFi.status() == WL_CONNECTED) {
        Serial.print("Wi-Fi connected! ESP32 IP: ");
        Serial.println(WiFi.localIP());
    } else {
        Serial.println("Wi-Fi connection timed out; will retry.");
    }
}

bool postTelemetry(const char* jsonPayload) {
    if (WiFi.status() != WL_CONNECTED) {
        return false;
    }

    // Keep transport clients static so lwIP never frees pbufs against destroyed stack objects.
    static WiFiClient plainClient;
    static WiFiClientSecure secureClient;
    HTTPClient http;
    http.setReuse(false);

    bool began = false;
    if (strncmp(SERVER_URL, "https://", 8) == 0) {
        // Skip CA pinning so cloud hosts like Render/Railway work without manual cert updates.
        secureClient.setInsecure();
        began = http.begin(secureClient, SERVER_URL);
    } else {
        began = http.begin(plainClient, SERVER_URL);
    }

    if (!began) {
        Serial.println("HTTP begin() failed — check SERVER_URL");
        return false;
    }

    http.setTimeout(5000);
    http.addHeader("Content-Type", "application/json");
    if (API_KEY[0] != '\0') {
        http.addHeader("X-API-Key", API_KEY);
    }

    int httpCode = http.POST((uint8_t*)jsonPayload, strlen(jsonPayload));
    if (httpCode > 0) {
        Serial.printf("POST %d (ok)\n", httpCode);
    } else {
        Serial.printf("POST failed: %s\n", http.errorToString(httpCode).c_str());
    }
    http.end();
    delay(20);

    return httpCode >= 200 && httpCode < 300;
}

void setup() {
    Serial.begin(115200);
    Serial2.begin(9600, SERIAL_8N1, 16, 17);
    WiFi.persistent(false);
    WiFi.setAutoReconnect(true);
    WiFi.setSleep(false);
    Serial.println("\nGridGuard PZEM-004T-100A (v4.0) Wi-Fi Node");
    ensureWiFiConnected();
}

void loop() {
    unsigned long now = millis();
    if (now - lastSampleAt < SAMPLE_INTERVAL_MS) {
        delay(50);
        return;
    }
    lastSampleAt = now;

    ensureWiFiConnected();

    float voltage   = pzem.voltage();
    float current   = pzem.current();
    float power     = pzem.power();
    float energy    = pzem.energy();
    float frequency = pzem.frequency();
    float pf        = pzem.pf();

    seqNumber++;
    char payload[320];

    if (isnan(voltage)) {
        snprintf(
            payload, sizeof(payload),
            "{\"device_id\":\"%s\",\"seq\":%lu,\"uptime_ms\":%lu,\"ok\":false,\"event\":\"pzem_read_error\"}",
            DEVICE_ID, (unsigned long)seqNumber, now
        );
        Serial.println("PZEM read error (NaN); reporting event to cloud.");
    } else {
        // Guard against partial NaNs on individual registers
        if (isnan(current))   current   = 0.0f;
        if (isnan(power))     power     = 0.0f;
        if (isnan(energy))    energy    = 0.0f;
        if (isnan(frequency)) frequency = 0.0f;
        if (isnan(pf))        pf        = 0.0f;

        snprintf(
            payload, sizeof(payload),
            "{\"device_id\":\"%s\",\"seq\":%lu,\"uptime_ms\":%lu,\"ok\":true,"
            "\"voltage\":%.2f,\"current\":%.3f,\"power\":%.2f,"
            "\"energy\":%.3f,\"frequency\":%.1f,\"pf\":%.2f}",
            DEVICE_ID, (unsigned long)seqNumber, now,
            voltage, current, power, energy, frequency, pf
        );
    }

    Serial.println(payload);
    postTelemetry(payload);
}
