// ESP32 Dev Module: read MPU6050 at 1000 samples/s and send raw data to the laptop over Wi-Fi.
// No calculation here. All processing is done by drill.py.
#include <Wire.h>
#include <WiFi.h>
#include <WiFiUdp.h>
const uint8_t MPU = 0x68;

const char *WIFI_NAME = "YOUR_WIFI_NAME";
const char *WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
const char *LAPTOP_IP = "0.0.0.0";   // laptop's IPv4 address from ipconfig
const int PORT = 5005;
WiFiUDP udp;

void writeReg(uint8_t reg, uint8_t val) {
  Wire.beginTransmission(MPU); Wire.write(reg); Wire.write(val); Wire.endTransmission();
}
void readRegs(uint8_t reg, uint8_t *dst, int n) {
  Wire.beginTransmission(MPU); Wire.write(reg); Wire.endTransmission(false);
  Wire.requestFrom((int)MPU, n);
  for (int i = 0; i < n; i++) dst[i] = Wire.read();
}
void fifoReset() { writeReg(0x23, 0x00); writeReg(0x6A, 0x04); delay(2); writeReg(0x6A, 0x40); writeReg(0x23, 0x08); }

// Frame: A5 5A | type | length (2 bytes) | millis (4 bytes) | data
void sendFrame(char type, const uint8_t *data, uint16_t len) {
  uint8_t h[9] = {0xA5, 0x5A, (uint8_t)type};
  uint32_t ms = millis();
  memcpy(h + 3, &len, 2);
  memcpy(h + 5, &ms, 4);
  udp.beginPacket(LAPTOP_IP, PORT);     // one frame per packet
  udp.write(h, 9);
  udp.write(data, len);
  udp.endPacket();
}

void setup() {
  Serial.begin(115200);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_NAME, WIFI_PASSWORD);
  while (WiFi.status() != WL_CONNECTED) { delay(500); Serial.print("."); }
  WiFi.setSleep(false);                 // lower delay
  Serial.print("\nconnected, board address ");
  Serial.println(WiFi.localIP());
  Wire.begin(21, 22, 400000);
  writeReg(0x6B, 0x80); delay(100);
  writeReg(0x6B, 0x01); delay(100);
  writeReg(0x1A, 0x01);
  writeReg(0x19, 0x00);
  writeReg(0x1D, 0x01);
  writeReg(0x1C, 0x10);  // +/-8 g
  fifoReset();
}

void loop() {
  uint8_t c[2], b[60];
  readRegs(0x72, c, 2);
  int bytes = (c[0] << 8) | c[1];
  if (bytes >= 500) { fifoReset(); Serial.println("data lost: sending too slow"); return; }
  bytes -= bytes % 6;
  while (bytes > 0) {
    int n = min(bytes, 60);
    readRegs(0x74, b, n);
    sendFrame('V', b, n);
    bytes -= n;
  }
  delay(10);                            // about 10 samples per packet
}
