// Step 1: read the MPU6050 and send the readings to the laptop. Nothing else.
#include <Wire.h>
#include <WiFi.h>
#include <WiFiUdp.h>

const char *WIFI_NAME = "YOUR_WIFI_NAME";
const char *WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
const char *LAPTOP_IP = "0.0.0.0";      // laptop's IPv4 address from ipconfig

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
  nextSample = micros();
  lastReport = millis();
}

void loop() {
  if ((long)(micros() - nextSample) >= 0) {          // one sample every millisecond
    nextSample += 1000;
    if (readRegs(0x3B, packet + 9 + filled * 6, 6)) { filled++; good++; }
    else bad++;
    if (filled == 20) {
      udp.beginPacket(LAPTOP_IP, 5005);
      udp.write(packet, sizeof(packet));
      udp.endPacket();
      filled = 0;
    }
  }
  if (millis() - lastReport >= 1000) {
    Serial.printf("read %d samples, %d failed\n", good, bad);
    good = bad = 0;
    lastReport = millis();
  }
}
