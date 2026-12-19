// Step 1 for the Pcbcupid GLYPH C3: read the MPU6050 and send the readings to the laptop.
// Nothing else. All calculation is done on the laptop.
//
// Wiring (GLYPH C3 I2C pins):  MPU6050 VCC -> 3V3,  GND -> GND,
//                              SDA -> GPIO4,        SCL -> GPIO5
//
// Arduino IDE settings:  Board = "ESP32C3 Dev Module"
//                        USB CDC On Boot = "Enabled"   (otherwise Serial Monitor shows nothing)
//                        Serial Monitor speed = 115200
// If upload fails: hold the BOOT button, press RESET, release BOOT, upload again.
#include <Wire.h>
#include <WiFi.h>
#include <WiFiUdp.h>

const char *WIFI_NAME = "YOUR_WIFI_NAME";
const char *WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
const char *LAPTOP_IP = "0.0.0.0";      // laptop's IPv4 address from ipconfig
const int LAPTOP_PORT = 5005;

const int SDA_PIN = 4;                  // GLYPH C3 default I2C pins
const int SCL_PIN = 5;

const uint8_t MPU = 0x68;               // 0x69 if the AD0 pin is tied to 3V3
WiFiUDP udp;

// Packet: A5 5A | 'V' | length (uint16 LE) | millis (uint32 LE) | 20 samples x (x,y,z int16 big-endian)
const int SAMPLES = 20;
uint8_t packet[9 + SAMPLES * 6];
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
  delay(2000);                          // give the USB serial time to appear
  Serial.println("\nGLYPH C3: vibration sender");

  Wire.begin(SDA_PIN, SCL_PIN, 400000);
  writeReg(0x6B, 0x01); delay(100);     // wake up
  writeReg(0x1C, 0x10); delay(10);      // range +/-8 g (4096 counts per g)
  uint8_t who = 0, range = 0xFF;
  readRegs(0x75, &who, 1);
  if (!readRegs(0x1C, &range, 1)) Serial.println("SENSOR NOT ANSWERING: check the four wires (SDA=GPIO4, SCL=GPIO5)");
  Serial.printf("who am i: 0x%02X (0x68 is normal)\n", who);
  Serial.printf("range setting: 0x%02X (should be 0x10)\n", range);

  packet[0] = 0xA5; packet[1] = 0x5A; packet[2] = 'V';
  packet[3] = SAMPLES * 6; packet[4] = 0;               // payload length, little-endian

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_NAME, WIFI_PASSWORD);
  while (WiFi.status() != WL_CONNECTED) { delay(500); Serial.print("."); }
  WiFi.setSleep(false);
  Serial.println("\nWi-Fi connected, sending data");
  Serial.print("Board address: "); Serial.println(WiFi.localIP());
  nextSample = micros();
  lastReport = millis();
}

void loop() {
  if ((long)(micros() - nextSample) >= 0) {             // one sample every millisecond
    nextSample += 1000;
    if ((long)(micros() - nextSample) > 5000) nextSample = micros();   // fell behind: do not burst
    if (filled == 0) {                                  // time stamp of the first sample
      uint32_t t = millis();
      packet[5] = t; packet[6] = t >> 8; packet[7] = t >> 16; packet[8] = t >> 24;
    }
    if (readRegs(0x3B, packet + 9 + filled * 6, 6)) { filled++; good++; }
    else bad++;
    if (filled == SAMPLES) {
      udp.beginPacket(LAPTOP_IP, LAPTOP_PORT);
      udp.write(packet, sizeof(packet));
      udp.endPacket();
      filled = 0;
    }
  }
  if (millis() - lastReport >= 1000) {
    Serial.printf("read %d samples, %d failed\n", good, bad);   // expect about 1000 and 0
    good = bad = 0;
    lastReport = millis();
  }
}
