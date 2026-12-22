#include <WiFi.h>
#include <PubSubClient.h>
#include <Wire.h>
#include <FreeRTOS.h>
#include <task.h>
#include <queue.h>
#include <stdio.h>
#if __has_include("Config.h")
#include "Config.h"
#else
#include "Config.example.h"
#endif
#include "LightControl.h"

struct Telemetry {
    char json[700];
};
struct Advice {
    unsigned long boot;
    unsigned long seq;
    float lux;
    int count;
    unsigned long received;
};
QueueHandle_t outgoing;
QueueHandle_t incoming;
QueueHandle_t networkStatus;
WiFiClient transport;
PubSubClient mqtt(transport);
LightControl light;
unsigned long bootId;
unsigned long sequence = 0;
unsigned long lastSample = 0;
unsigned long lastPublish = 0;
unsigned long lastGood = 0;
unsigned long sensorStarted = 0;
unsigned long lastInitAttempt = 0;
float lux = -1;
float ambient = -1;
bool initialized = false;
bool haveReading = false;
bool connected = false;
bool motion = false;
Advice advice = {};
char telemetryTopic[120];
char adviceTopic[120];
char onlineTopic[120];

bool sensorCommand(uint8_t command) {
    Wire.beginTransmission(LIGHT_ADDRESS);
    Wire.write(command);
    return Wire.endTransmission() == 0;
}
bool startSensor() {
    if (!sensorCommand(0x01) || !sensorCommand(0x10)) return false;
    sensorStarted = millis();
    return true;
}
bool readSensor(float &result) {
    if (Wire.requestFrom((uint8_t)LIGHT_ADDRESS, (uint8_t)2) != 2) return false;
    const uint8_t high = Wire.read();
    const uint8_t low = Wire.read();
    const uint16_t raw = (uint16_t(high) << 8) | low;
    result = raw / 1.2f;
    return true;
}
void applyLeds() {
    for (int i = 0; i < 5; ++i) digitalWrite(LED_PINS[i], i < light.count ? HIGH : LOW);
}
void message(char *, byte *payload, unsigned int length) {
    if (length >= 120) return;
    char data[120];
    memcpy(data, payload, length);
    data[length] = 0;
    Advice candidate = {};
    char trailing;
    // CSV response: boot,telemetry sequence,ambient lux,model count
    if (sscanf(data, "%lu,%lu,%f,%d%c", &candidate.boot, &candidate.seq,
               &candidate.lux, &candidate.count, &trailing) != 4) return;
    if (candidate.boot != bootId || candidate.count < 0 || candidate.count > 5 ||
        !isfinite(candidate.lux) || candidate.lux < 0 || candidate.lux > 60000) return;
    candidate.received = millis();
    xQueueOverwrite(incoming, &candidate);
}
void networkTask(void *) {
    mqtt.setServer(MQTT_HOST, MQTT_PORT);
    mqtt.setCallback(message);
    mqtt.setBufferSize(1024);
    mqtt.setSocketTimeout(1);
    snprintf(telemetryTopic, sizeof(telemetryTopic), "%s/telemetry", MQTT_ROOT);
    snprintf(adviceTopic, sizeof(adviceTopic), "%s/advice", MQTT_ROOT);
    snprintf(onlineTopic, sizeof(onlineTopic), "%s/online", MQTT_ROOT);
    char clientId[70];
    snprintf(clientId, sizeof(clientId), "g5-board-%08lx", bootId);
    unsigned long lastAttempt = 0;
    for (;;) {
        bool online = false;
        if (strcmp(WIFI_SSID, "YOUR_WIFI_SSID") != 0) {
            if (WiFi.status() != WL_CONNECTED) {
                if (millis() - lastAttempt >= 10000) {
                    lastAttempt = millis();
                    WiFi.begin((char *)WIFI_SSID, (char *)WIFI_PASSWORD);
                    transport.setNonBlockingMode();
                }
            } else if (!mqtt.connected()) {
                if (millis() - lastAttempt >= 5000) {
                    lastAttempt = millis();
                    if (mqtt.connect(clientId, onlineTopic, 0, true, "offline")) {
                        mqtt.subscribe(adviceTopic);
                        mqtt.publish(onlineTopic, "online", true);
                    }
                }
            } else {
                mqtt.loop();
                online = mqtt.connected();
                Telemetry packet;
                if (xQueueReceive(outgoing, &packet, 0) == pdTRUE) {
                    mqtt.publish(telemetryTopic, packet.json, false);
                }
            }
        }
        xQueueOverwrite(networkStatus, &online);
        vTaskDelay(pdMS_TO_TICKS(20));
    }
}
void setup() {
    Serial.begin(115200);
    for (int i = 0; i < 5; ++i) {
        pinMode(LED_PINS[i], OUTPUT);
        digitalWrite(LED_PINS[i], LOW);
    }
    pinMode(PIR_PIN, INPUT);
    Wire.begin();  // AMB82 MINI 12 (SDA) / 13 (SCL)
    Wire.setClock(100000);
    initialized = startSensor();
    lastInitAttempt = millis();
    randomSeed(micros() ^ analogRead(A0));
    bootId = (unsigned long)random(1, 2147483647);
    outgoing = xQueueCreate(1, sizeof(Telemetry));
    incoming = xQueueCreate(1, sizeof(Advice));
    networkStatus = xQueueCreate(1, sizeof(bool));
    if (!outgoing || !incoming || !networkStatus ||
        xTaskCreate(networkTask, "mqtt", 4096, NULL, tskIDLE_PRIORITY + 1, NULL) != pdPASS) {
        Serial.println("# Network task unavailable; local lighting remains active.");
    }
    Serial.println("# JSON telemetry at 115200 baud. First 60 seconds are PIR warm-up.");
}
void loop() {
    const unsigned long now = millis();
    motion = digitalRead(PIR_PIN) == HIGH;
    if (initialized && now - lastSample >= 250 && now - sensorStarted >= 200) {
        lastSample = now;
        float value;
        if (readSensor(value)) {
            lux = value;
            lastGood = now;
            haveReading = true;
            // Keep sampling even during the five-second output hold.
            ambient = lux;
        } else {
            initialized = false;
            haveReading = false;
            ambient = -1;
        }
    }
    if (!initialized && now - lastInitAttempt >= 2000) {
        lastInitAttempt = now;
        initialized = startSensor();
    }
    Advice received;
    if (incoming && xQueueReceive(incoming, &received, 0) == pdTRUE &&
        received.seq <= sequence &&
        (received.boot != advice.boot || received.seq >= advice.seq)) advice = received;
    if (networkStatus) xQueueReceive(networkStatus, &connected, 0);
    const bool sensorValid = haveReading && now - lastGood < 1500;
    const bool ready = now >= WARMUP_MS && ambient >= 0;
    const bool aiFresh = advice.received && now - advice.received <= 5000 &&
                         ambient >= 0 && fabs(advice.lux - ambient) <= 3.0f;
    light.step(now, motion, ready, sensorValid, ambient,
               advice.count, aiFresh, HOLD_MS);
    applyLeds();
    if (now - lastPublish >= 1000) {
        lastPublish = now;
        ++sequence;
        const char *state = !sensorValid ? "SENSOR_ERROR" :
                            now < WARMUP_MS ? "WARMUP" :
                            ambient < 0 ? "SETTLING" :
                            light.count ? "ON" : "IDLE";
        Telemetry packet;
        snprintf(packet.json, sizeof(packet.json),
            "{\"source\":\"hardware\",\"device\":\"g5\",\"boot\":%lu,\"seq\":%lu,"
            "\"uptime_ms\":%lu,\"lux\":%.2f,\"ambient_lux\":%.2f,\"pir\":%d,"
            "\"led_count\":%d,\"sensor_ok\":%s,\"mqtt_ok\":%s,\"state\":\"%s\","
            "\"decision\":\"%s\"}",
            bootId, sequence, now, lux, ambient, motion ? 1 : 0,
            light.count, sensorValid ? "true" : "false", connected ? "true" : "false",
            state, light.aiUsed ? "AI" : "LOCAL");
        Serial.println(packet.json);
        if (outgoing) xQueueOverwrite(outgoing, &packet);
    }
    delay(10);
}

