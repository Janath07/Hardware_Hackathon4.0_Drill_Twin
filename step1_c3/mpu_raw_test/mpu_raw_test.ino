// MPU6050 raw value test for the Pcbcupid GLYPH C3. No Wi-Fi, only the Serial Monitor.
//
// Wiring:  MPU6050 VCC -> 3V3,  GND -> GND,  SDA -> GPIO4,  SCL -> GPIO5
// Arduino IDE:  Board = "ESP32C3 Dev Module",  USB CDC On Boot = "Enabled",  115200 baud
//
// Each line shows:  raw x y z (counts)   and the same in g.
// Sensor lying flat and still: z should be close to 4096 (1 g), x and y close to 0.
// Open Tools > Serial Plotter to see the values as lines.
#include <Wire.h>

const int SDA_PIN = 4;
const int SCL_PIN = 5;
const uint8_t MPU = 0x68;               // 0x69 if the AD0 pin is tied to 3V3
const bool PLOTTER = false;             // true: print only "x:..,y:..,z:.." for the Serial Plotter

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
  Serial.println("\nMPU6050 raw test");

  Wire.begin(SDA_PIN, SCL_PIN, 400000);
  Serial.println("Scanning the I2C wires ...");
  int found = 0;
  for (uint8_t a = 1; a < 127; a++) {
    Wire.beginTransmission(a);
    if (Wire.endTransmission() == 0) { Serial.printf("  device found at 0x%02X\n", a); found++; }
  }
  if (found == 0) Serial.println("  NOTHING FOUND: check VCC, GND, SDA (GPIO4), SCL (GPIO5)");

  writeReg(0x6B, 0x01); delay(100);     // wake up
  writeReg(0x1C, 0x10); delay(10);      // range +/-8 g (4096 counts per g)
  uint8_t who = 0, range = 0xFF;
  readRegs(0x75, &who, 1);
  readRegs(0x1C, &range, 1);
  Serial.printf("who am i: 0x%02X (0x68 is normal)\n", who);
  Serial.printf("range setting: 0x%02X (should be 0x10)\n\n", range);
}

void loop() {
  uint8_t b[6];
  if (!readRegs(0x3B, b, 6)) {
    Serial.println("READ FAILED");
    delay(500);
    return;
  }
  int16_t x = (int16_t)((b[0] << 8) | b[1]);
  int16_t y = (int16_t)((b[2] << 8) | b[3]);
  int16_t z = (int16_t)((b[4] << 8) | b[5]);

  if (PLOTTER) {
    Serial.printf("x:%d,y:%d,z:%d\n", x, y, z);
  } else {
    Serial.printf("raw x=%6d  y=%6d  z=%6d   |   g x=%6.3f  y=%6.3f  z=%6.3f\n",
                  x, y, z, x / 4096.0, y / 4096.0, z / 4096.0);
  }
  delay(50);                            // 20 lines per second
}
