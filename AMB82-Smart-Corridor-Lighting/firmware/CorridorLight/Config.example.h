#pragma once
// Edit these values locally. Keep Wi-Fi credentials out of GitHub.
const char WIFI_SSID[] = "YOUR_WIFI_SSID";
const char WIFI_PASSWORD[] = "YOUR_WIFI_PASSWORD";
const char MQTT_HOST[] = "test.mosquitto.org";
const unsigned short MQTT_PORT = 1883;
const char MQTT_ROOT[] = "aiot/g5/corridor-71d864bc";
// Each LED has its own 1 kOhm series resistor.
// Printed board numbers match the SDK digital I/O indices.
const unsigned char BOARD_PIN_4 = 4;
const unsigned char BOARD_PIN_5 = 5;
const unsigned char BOARD_PIN_6 = 6;
const unsigned char BOARD_PIN_7 = 7;
const unsigned char BOARD_PIN_8 = 8;
const unsigned char BOARD_PIN_12 = 12;
const unsigned char BOARD_PIN_13 = 13;
const unsigned char BOARD_PIN_16 = 16;
const unsigned char LED_PINS[] = {BOARD_PIN_4, BOARD_PIN_6, BOARD_PIN_7, BOARD_PIN_8, BOARD_PIN_16};
const unsigned char PIR_PIN = BOARD_PIN_5;
const unsigned char LIGHT_ADDRESS = 0x23;
const unsigned long HOLD_MS = 10000;
const unsigned long WARMUP_MS = 60000;

