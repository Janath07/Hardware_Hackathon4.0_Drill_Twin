// Step 3: vibration, current, temperature AND microphone to the laptop.
// Needs the library "DHT sensor library" by Adafruit, and ESP32 board package 3.x.
// Set MIC_DIGITAL below to match your microphone.
#include <Wire.h>
#include <WiFi.h>
#include <WiFiUdp.h>
#include <DHT.h>
#include <ESP_I2S.h>

#define MIC_DIGITAL 1      // 1 = INMP441 (pins SCK, WS, SD)   0 = analog module (one OUT pin)
const int MIC_SCK = 26, MIC_WS = 25, MIC_SD = 33;    // digital mic. Its L/R pin goes to GND.
const int MIC_ANALOG = 35;                           // analog mic OUT, powered from 3V3

const char *WIFI_NAME = "YOUR_WIFI_NAME";
const char *WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
const char *LAPTOP_IP = "0.0.0.0";      // laptop's IPv4 address from ipconfig

const int CURRENT_PIN = 34;             // ACS712 output, through the two resistors
const int DHT_PIN = 4;
DHT dht(DHT_PIN, DHT11);
volatile int16_t tempTenths = -1000;    // -1000 means "no reading"
uint8_t side[9 + 4] = {0xA5, 0x5A, 'C', 4, 0};
uint32_t currentSum = 0;
const uint8_t MPU = 0x68;
WiFiUDP udp;
uint8_t packet[9 + 20 * 6] = {0xA5, 0x5A, 'V', 120, 0};   // label + 20 samples
int filled = 0, good = 0, bad = 0;
unsigned long nextSample, lastReport;

void writeReg(uint8_t reg, uint8_t val) {
  Wire.beginTransmission(MPU); Wire.write(reg); Wire.write(val); Wire.endTransmission();
}
bool readRegs(uint8_t reg, uint8_t *dst, int n) {
  Wire.beginTransmission(MPU); Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom((int)MPU, n) != n) return false;
  for (int i = 0; i < n; i++) dst[i] = Wire.read();
  return true;
}

// The DHT11 is slow, so it is read on the other processor core to keep vibration timing steady.
void readTemperature(void *) {
  for (;;) {
    float t = dht.readTemperature();
    tempTenths = isnan(t) ? -1000 : (int16_t)(t * 10);
    vTaskDelay(pdMS_TO_TICKS(3000));
  }
}

// The microphone runs on the other core too, so vibration timing is not disturbed.
void sendSound(void *) {
  static uint8_t pkt[9 + 640] = {0xA5, 0x5A, 'A', 0x80, 0x02};   // 320 samples
  static int16_t out[320];
  WiFiUDP soundUdp;
#if MIC_DIGITAL
  static int32_t raw[320];
  I2SClass i2s;
  i2s.setPins(MIC_SCK, MIC_WS, -1, MIC_SD);
  if (!i2s.begin(I2S_MODE_STD, 16000, I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_MONO, I2S_STD_SLOT_LEFT)) {
    Serial.println("MIC FAILED to start");
    vTaskDelete(NULL);
  }
#endif
  for (;;) {
#if MIC_DIGITAL
    size_t got = i2s.readBytes((char *)raw, sizeof(raw));
    if (got < sizeof(raw)) { vTaskDelay(1); continue; }
    for (int i = 0; i < 320; i++) out[i] = constrain(raw[i] >> 14, -32768, 32767);
#else
    for (int i = 0; i < 320; i++) {          // about 8000 samples per second
      out[i] = (analogRead(MIC_ANALOG) - 2048) * 16;
      delayMicroseconds(100);
    }
    vTaskDelay(1);
#endif
    memcpy(pkt + 9, out, 640);
    soundUdp.beginPacket(LAPTOP_IP, 5005);
    soundUdp.write(pkt, sizeof(pkt));
    soundUdp.endPacket();
  }
}

void setup() {
  Serial.begin(115200);
  delay(1000);
  Wire.begin(21, 22, 400000);
  writeReg(0x6B, 0x01); delay(100);     // wake up
  writeReg(0x1C, 0x10); delay(10);      // range +/-8 g
  uint8_t range = 0xFF;
  if (!readRegs(0x1C, &range, 1)) Serial.println("SENSOR NOT ANSWERING: check the four wires");
  Serial.printf("range setting: 0x%02X (should be 0x10)\n", range);

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_NAME, WIFI_PASSWORD);
  while (WiFi.status() != WL_CONNECTED) { delay(500); Serial.print("."); }
  WiFi.setSleep(false);
  Serial.println("\nWi-Fi connected, sending data");
  dht.begin();
  xTaskCreatePinnedToCore(readTemperature, "temp", 4096, NULL, 1, NULL, 0);
  xTaskCreatePinnedToCore(sendSound, "mic", 8192, NULL, 1, NULL, 0);
  nextSample = micros();
  lastReport = millis();
}

void loop() {
  if ((long)(micros() - nextSample) >= 0) {          // one sample every millisecond
    nextSample += 1000;
    if (readRegs(0x3B, packet + 9 + filled * 6, 6)) { filled++; good++; }
    else bad++;
    static int reads = 0;
    static uint16_t currentMv = 0;
    currentSum += analogReadMilliVolts(CURRENT_PIN);
    if (++reads == 20) { currentMv = currentSum / 20; currentSum = 0; reads = 0; }
    if (filled == 20) {
      udp.beginPacket(LAPTOP_IP, 5005);
      udp.write(packet, sizeof(packet));
      udp.endPacket();
      filled = 0;
      int16_t t = tempTenths;
      memcpy(side + 9, &currentMv, 2);
      memcpy(side + 11, &t, 2);
      udp.beginPacket(LAPTOP_IP, 5005);
      udp.write(side, sizeof(side));
      udp.endPacket();
    }
  }
  if (millis() - lastReport >= 1000) {
    Serial.printf("read %d samples, %d failed, current pin %u mV, temperature %.1f C\n",
                  good, bad, analogReadMilliVolts(CURRENT_PIN), tempTenths / 10.0);
    good = bad = 0;
    lastReport = millis();
  }
}
