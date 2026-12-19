// Runs the model on the ESP32-C3 using test holes, and sends results over Wi-Fi.
// profile.h is written by drill.py (menu: Export profile to ESP32).
#include <WiFi.h>
#include <WiFiUdp.h>
#include "drill_features.h"
#include "profile.h"

const char *WIFI_NAME = "YOUR_WIFI_NAME";
const char *WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
const char *LAPTOP_IP = "192.168.1.100";   // from ipconfig on the laptop
const int PORT = 5005;

WiFiUDP udp;

void setup() {
  Serial.begin(115200);
  delay(3000);                      // time for the Serial Monitor to attach
  Serial.println("STEP 1: board started");
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_NAME, WIFI_PASSWORD);
  Serial.println("STEP 2: joining Wi-Fi");
  while (WiFi.status() != WL_CONNECTED) {
    delay(1000);
    Serial.printf("  still trying, status %d\n", WiFi.status());
  }
  Serial.print("STEP 3: connected, C3 address ");
  Serial.println(WiFi.localIP());
}

void loop() {
  for (int h = 0; h < N_TEST; h++) {
    float f[N_FEATURES], d = 0;
    int worst = 0;
    Serial.printf("STEP 4: calculating %s, %d samples\n", TEST_NAME[h], TEST_LEN[h]);
    unsigned long start = millis();
    computeFeatures(TEST_DATA[h], TEST_LEN[h], PROFILE_RPM, f);
    for (int i = 0; i < N_FEATURES; i++) {
      float z = fabsf((f[i] - PROFILE_MU[i]) / PROFILE_SD[i]);
      if (z > d) { d = z; worst = i; }
    }
    char msg[160];
    snprintf(msg, sizeof(msg), "%s: D=%.2f (Python %.2f) %s, %s, took %lu ms",
             TEST_NAME[h], d, TEST_D[h], d > PROFILE_LIMIT ? "ABNORMAL" : "ok",
             FEATURE_NAMES[worst], millis() - start);
    Serial.println(msg);
    udp.beginPacket(LAPTOP_IP, PORT);
    udp.print(msg);
    bool sent = udp.endPacket();
    Serial.println(sent ? "STEP 5: sent to laptop" : "STEP 5: sending FAILED");
    delay(200);                     // pause between test holes only
  }
}
