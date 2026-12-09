#include <WiFi.h>
#include <HTTPClient.h>
#include <WiFiClientSecure.h>
#include <PZEM004Tv30.h>
#include "secrets.h"

// ===================== USER CONFIGURATION =====================
// Copy secrets.h.example -> secrets.h to configure Wi-Fi, SERVER_URL, and API_KEY.
const char* WIFI_SSID     = GRIDGUARD_WIFI_SSID;
const char* WIFI_PASSWORD = GRIDGUARD_WIFI_PASSWORD;
const char* SERVER_URL    = GRIDGUARD_SERVER_URL;
const char* API_KEY       = GRIDGUARD_API_KEY;

const char* DEVICE_ID     = "gridguard-node-1";

// Sample every 2s, batch 5 readings per HTTPS POST (~10s upload cadence)
const unsigned long SAMPLE_INTERVAL_MS     = 2000;
const size_t        UPLOAD_BATCH_SIZE      = 5;
const unsigned long WIFI_RETRY_COOLDOWN_MS = 15000;
const size_t        RING_BUFFER_CAPACITY   = 60; // ~2 minutes of 2s samples during hotspot drops
// ==============================================================

// ESP32 UART2 (Serial2): RX = GPIO 16 (PZEM TX), TX = GPIO 17 (PZEM RX)
PZEM004Tv30 pzem(Serial2, 16, 17);

struct TelemetrySample {
    uint32_t seq;
    unsigned long uptime_ms;
    bool ok;
    char event[24];
    float voltage;
    float current;
    float power;
    float energy;
    float frequency;
    float pf;
};

TelemetrySample ringBuffer[RING_BUFFER_CAPACITY];
size_t bufHead = 0;
size_t bufCount = 0;
uint32_t droppedSamples = 0;

uint32_t seqNumber = 0;
unsigned long lastSampleAt = 0;
unsigned long lastWifiAttemptAt = 0;
bool wifiConnectInProgress = false;

void enqueueSample(const TelemetrySample& sample) {
    if (bufCount == RING_BUFFER_CAPACITY) {
        // Overwrite oldest buffered reading when hotspot is offline longer than buffer capacity.
        bufHead = (bufHead + 1) % RING_BUFFER_CAPACITY;
        bufCount--;
        droppedSamples++;
    }
    size_t tail = (bufHead + bufCount) % RING_BUFFER_CAPACITY;
    ringBuffer[tail] = sample;
    bufCount++;
}

void popSamples(size_t count) {
    if (count >= bufCount) {
        bufHead = 0;
        bufCount = 0;
        return;
    }
    bufHead = (bufHead + count) % RING_BUFFER_CAPACITY;
    bufCount -= count;
}

void startWiFiConnectIfNeeded() {
    if (WiFi.status() == WL_CONNECTED) {
        if (wifiConnectInProgress) {
            wifiConnectInProgress = false;
            Serial.print("Wi-Fi connected! ESP32 IP: ");
            Serial.println(WiFi.localIP());
        }
        return;
    }

    unsigned long now = millis();
    if (wifiConnectInProgress) {
        if (now - lastWifiAttemptAt >= 12000) {
            wifiConnectInProgress = false;
            Serial.println("Wi-Fi connection attempt timed out; will retry after cooldown.");
        }
        return;
    }

    if (lastWifiAttemptAt == 0 || (now - lastWifiAttemptAt >= WIFI_RETRY_COOLDOWN_MS)) {
        lastWifiAttemptAt = now;
        wifiConnectInProgress = true;
        Serial.printf("Connecting to 2.4 GHz Wi-Fi \"%s\"...\n", WIFI_SSID);
        WiFi.mode(WIFI_STA);
        WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    }
}

size_t formatSampleJson(const TelemetrySample& s, char* out, size_t outSize) {
    if (!s.ok) {
        return (size_t)snprintf(
            out, outSize,
            "{\"seq\":%lu,\"uptime_ms\":%lu,\"ok\":false,\"event\":\"%s\"}",
            (unsigned long)s.seq, s.uptime_ms, s.event
        );
    }
    return (size_t)snprintf(
        out, outSize,
        "{\"seq\":%lu,\"uptime_ms\":%lu,\"ok\":true,"
        "\"voltage\":%.2f,\"current\":%.3f,\"power\":%.2f,"
        "\"energy\":%.3f,\"frequency\":%.1f,\"pf\":%.2f}",
        (unsigned long)s.seq, s.uptime_ms,
        s.voltage, s.current, s.power, s.energy, s.frequency, s.pf
    );
}

bool postBatch(size_t count) {
    if (WiFi.status() != WL_CONNECTED || count == 0) {
        return false;
    }

    static char payload[2048];
    unsigned long sentAtMs = millis();
    int offset = snprintf(
        payload, sizeof(payload),
        "{\"device_id\":\"%s\",\"sent_uptime_ms\":%lu,\"buffered_dropped\":%lu,\"readings\":[",
        DEVICE_ID, sentAtMs, (unsigned long)droppedSamples
    );
    if (offset < 0 || (size_t)offset >= sizeof(payload)) {
        return false;
    }

    size_t pos = (size_t)offset;
    for (size_t i = 0; i < count; i++) {
        size_t idx = (bufHead + i) % RING_BUFFER_CAPACITY;
        if (i > 0 && pos + 1 < sizeof(payload)) {
            payload[pos++] = ',';
        }
        char itemBuf[260];
        size_t itemLen = formatSampleJson(ringBuffer[idx], itemBuf, sizeof(itemBuf));
        if (pos + itemLen + 4 >= sizeof(payload)) {
            count = i;
            break;
        }
        memcpy(payload + pos, itemBuf, itemLen);
        pos += itemLen;
    }

    if (count == 0) {
        return false;
    }
    payload[pos++] = ']';
    payload[pos++] = '}';
    payload[pos] = '\0';

    static WiFiClient plainClient;
    static WiFiClientSecure secureClient;
    HTTPClient http;
    http.setReuse(false);

    bool began = false;
    if (strncmp(SERVER_URL, "https://", 8) == 0) {
        // Skip CA pinning for rapid testing; configure root CA in production builds.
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

    int httpCode = http.POST((uint8_t*)payload, pos);
    http.end();

    if (httpCode >= 200 && httpCode < 300) {
        Serial.printf("POST batch (%u readings) -> HTTP %d (ok)\n", (unsigned)count, httpCode);
        popSamples(count);
        return true;
    }

    if (httpCode > 0) {
        Serial.printf("POST batch rejected: HTTP %d\n", httpCode);
    } else {
        Serial.printf("POST batch failed: %s (buffered=%u)\n",
                      http.errorToString(httpCode).c_str(), (unsigned)bufCount);
    }
    return false;
}

void setup() {
    Serial.begin(115200);
    Serial2.begin(9600, SERIAL_8N1, 16, 17);
    WiFi.persistent(false);
    WiFi.setAutoReconnect(true);
    WiFi.setSleep(false);

    Serial.println("\nGridGuard PZEM-004T-100A (v4.0) Wi-Fi Batch Node");
    startWiFiConnectIfNeeded();
}

void loop() {
    startWiFiConnectIfNeeded();

    unsigned long now = millis();
    if (now - lastSampleAt < SAMPLE_INTERVAL_MS) {
        delay(50);
        return;
    }
    lastSampleAt = now;

    float voltage   = pzem.voltage();
    float current   = pzem.current();
    float power     = pzem.power();
    float energy    = pzem.energy();
    float frequency = pzem.frequency();
    float pf        = pzem.pf();

    seqNumber++;
    TelemetrySample sample{};
    sample.seq = seqNumber;
    sample.uptime_ms = now;

    if (isnan(voltage)) {
        sample.ok = false;
        snprintf(sample.event, sizeof(sample.event), "pzem_read_error");
        Serial.println("PZEM read error (NaN); buffering sensor error event.");
    } else {
        sample.ok = true;
        sample.event[0] = '\0';
        sample.voltage   = voltage;
        sample.current   = isnan(current)   ? 0.0f : current;
        sample.power     = isnan(power)     ? 0.0f : power;
        sample.energy    = isnan(energy)    ? 0.0f : energy;
        sample.frequency = isnan(frequency) ? 0.0f : frequency;
        sample.pf        = isnan(pf)        ? 0.0f : pf;
    }

    enqueueSample(sample);

    char singleLine[320];
    if (sample.ok) {
        snprintf(
            singleLine, sizeof(singleLine),
            "{\"device_id\":\"%s\",\"seq\":%lu,\"uptime_ms\":%lu,\"ok\":true,"
            "\"voltage\":%.2f,\"current\":%.3f,\"power\":%.2f,"
            "\"energy\":%.3f,\"frequency\":%.1f,\"pf\":%.2f}",
            DEVICE_ID, (unsigned long)sample.seq, sample.uptime_ms,
            sample.voltage, sample.current, sample.power,
            sample.energy, sample.frequency, sample.pf
        );
    } else {
        snprintf(
            singleLine, sizeof(singleLine),
            "{\"device_id\":\"%s\",\"seq\":%lu,\"uptime_ms\":%lu,\"ok\":false,\"event\":\"%s\"}",
            DEVICE_ID, (unsigned long)sample.seq, sample.uptime_ms, sample.event
        );
    }
    Serial.println(singleLine);

    if (WiFi.status() == WL_CONNECTED && bufCount >= UPLOAD_BATCH_SIZE) {
        // Flush up to UPLOAD_BATCH_SIZE readings per loop so buffered outages drain smoothly.
        postBatch(UPLOAD_BATCH_SIZE);
    }
}
