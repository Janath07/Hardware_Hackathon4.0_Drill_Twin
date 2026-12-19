// ALL-IN-ONE sender for the Pcbcupid GLYPH C3.
// Reads the MPU6050 (vibration), ACS712 (current), microphone and DHT11 (temperature) at the
// same time and sends everything to the laptop by Wi-Fi (UDP). Nothing is calculated here
// except the three small numbers of the microphone. All decisions are made on the laptop by
// drill_model.py.
//
// Connections (same as the separate tests):
//   MPU6050   VCC -> 3.3V, GND -> GND, SDA -> GPIO 4, SCL -> GPIO 5
//   ACS712    VCC -> 5V,   GND -> GND, OUT -> 10k -> GPIO 3, and GPIO 3 -> 10k -> GND (halves the voltage)
//             Low-voltage DC only for bench tests. Never put mains through the sensor.
//   Mic preamp signal (J)    -> A0 (GPIO 0),  mic VCC -> 3.3V, GND -> GND
//   DHT11     VCC -> 3.3V, GND -> GND, DATA -> D8 (GPIO 8)
//
// Fill in the three lines below (Wi-Fi name, password, laptop IP) and upload.
// Arduino IDE: Board "ESP32C3 Dev Module", "USB CDC On Boot: Enabled", Serial Monitor 115200.
// If the upload fails: hold BOOT, press RESET, release BOOT, upload again.
//
// Every packet to the laptop (UDP port 5005) has the same frame:
//   A5 5A | type | length (uint16 LE) | millis (uint32 LE) | payload
//   'V'  vibration, 20 samples, 1000 per second, each x,y,z as int16 big-endian (4096 counts = 1 g)
//   'C'  current, 50 per second: pin millivolts (uint16 LE), temperature slot (int16 LE, -1000 = none)
//   'M'  microphone, 20 per second: rms, peak, crossings per 50 ms (3 x uint16 LE)
//   'T'  temperature, every 2 s: tenths of a degree C (int16 LE)

#include <Wire.h>
#include <WiFi.h>
#include <WiFiUdp.h>

const char *WIFI_NAME     = "YOUR_WIFI_NAME";
const char *WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
const char *LAPTOP_IP     = "0.0.0.0";          // the laptop's IPv4 address from ipconfig
const int   LAPTOP_PORT   = 5005;

const int SDA_PIN     = 4;                      // MPU6050
const int SCL_PIN     = 5;
const int CURRENT_PIN = 3;                      // ACS712, ADC1
const int MIC_PIN     = 0;                      // A0, ADC1
const int DHT_PIN     = 8;                      // D8
const uint8_t MPU     = 0x68;                   // 0x69 if AD0 is tied to 3.3V

WiFiUDP udp;

// ---------- vibration ('V')
const int V_SAMPLES = 20;
uint8_t vPacket[9 + V_SAMPLES * 6];
int vFilled = 0;
uint32_t vGood = 0, vBad = 0;

// ---------- current ('C')
const int C_AVERAGE = 20;                       // one reading per millisecond, 20 per packet
uint8_t cPacket[13] = {0xA5, 0x5A, 'C', 4, 0};
uint32_t cSum = 0;
int cCount = 0;
uint32_t cSent = 0;
uint16_t lastMv = 0;

// ---------- microphone ('M')
const int MIC_N = 400;                          // 400 samples at 8000 per second = 50 ms
int16_t micBuf[MIC_N];
int micCount = 0;
uint32_t micStartUs = 0;
float micCentre = 2048;                         // silent level of the mic
uint8_t mPacket[15] = {0xA5, 0x5A, 'M', 6, 0};
uint32_t mSent = 0;
uint16_t lastRms = 0, lastPeak = 0;

// ---------- temperature ('T')
const uint32_t TIMEOUT = 0xFFFFFFFF;
int dhtState = 0;                               // 0 = waiting, 1 = start pulse is being held
unsigned long dhtNextMs = 3000, dhtStartMs = 0;
int lastTempTenths = -1000;
uint32_t dhtOk = 0, dhtFail = 0;

// ---------- timing
uint32_t nextMpuUs, nextMicUs;
unsigned long lastReport, lastWifiTry;

void sendUdp(const uint8_t *p, size_t n) {
  udp.beginPacket(LAPTOP_IP, LAPTOP_PORT);
  udp.write(p, n);
  udp.endPacket();
}

void putMillis(uint8_t *p, uint32_t t) {
  p[5] = t; p[6] = t >> 8; p[7] = t >> 16; p[8] = t >> 24;
}

// ---------------------------------------------------------------- MPU6050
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

// One millisecond tick: one vibration sample and one current reading.
void vibrationAndCurrentTick() {
  if (vFilled == 0) putMillis(vPacket, millis());               // time stamp of the first sample
  if (readRegs(0x3B, vPacket + 9 + vFilled * 6, 6)) { vFilled++; vGood++; }
  else vBad++;
  if (vFilled == V_SAMPLES) { sendUdp(vPacket, sizeof(vPacket)); vFilled = 0; }

  cSum += analogReadMilliVolts(CURRENT_PIN);
  if (++cCount == C_AVERAGE) {
    uint16_t mv = cSum / C_AVERAGE;
    int16_t temperature = -1000;                                 // real temperature goes in 'T' packets
    putMillis(cPacket, millis());
    cPacket[9] = mv; cPacket[10] = mv >> 8;
    cPacket[11] = temperature & 0xFF; cPacket[12] = (temperature >> 8) & 0xFF;
    sendUdp(cPacket, sizeof(cPacket));
    lastMv = mv; cSent++; cSum = 0; cCount = 0;
  }
}

// ---------------------------------------------------------------- microphone
void micFinishWindow() {
  uint32_t elapsedUs = micros() - micStartUs;
  float total = 0;
  for (int i = 0; i < MIC_N; i++) total += micBuf[i];
  micCentre += (total / MIC_N - micCentre) * 0.05;

  float sq = 0, peak = 0;
  for (int i = 0; i < MIC_N; i++) {
    float x = micBuf[i] - micCentre;
    sq += x * x;
    peak = max(peak, fabsf(x));
  }
  float rms = sqrt(sq / MIC_N);

  float band = max(10.0f, 0.3f * rms);                           // dead band so hiss is not counted as pitch
  int crossings = 0, side = 0;
  for (int i = 0; i < MIC_N; i++) {
    float x = micBuf[i] - micCentre;
    int now = x > band ? 1 : (x < -band ? -1 : 0);
    if (now != 0 && side != 0 && now != side) crossings++;
    if (now != 0) side = now;
  }
  // If a Wi-Fi send made the window longer than 50 ms, scale the count back to 50 ms.
  uint32_t crNorm = (uint32_t)crossings * 50000UL / (elapsedUs > 1000 ? elapsedUs : 1000);

  uint16_t r = (uint16_t)(rms + 0.5f), pk = (uint16_t)(peak + 0.5f), cr = (uint16_t)crNorm;
  putMillis(mPacket, millis());
  mPacket[9] = r & 0xFF;   mPacket[10] = r >> 8;
  mPacket[11] = pk & 0xFF; mPacket[12] = pk >> 8;
  mPacket[13] = cr & 0xFF; mPacket[14] = cr >> 8;
  sendUdp(mPacket, sizeof(mPacket));
  lastRms = r; lastPeak = pk; mSent++;
}

void micSampleTick() {
  if (micCount == 0) micStartUs = micros();
  micBuf[micCount++] = analogRead(MIC_PIN);
  if (micCount == MIC_N) { micCount = 0; micFinishWindow(); }
}

// ---------------------------------------------------------------- DHT11 (no library)
static uint32_t spin(int level, uint32_t maxUs) {
  uint32_t t0 = micros();
  while (digitalRead(DHT_PIN) == level) {
    if (micros() - t0 > maxUs) return TIMEOUT;
  }
  return micros() - t0;
}

// Called 20 ms after the start pulse began. 0 = ok.
int readDHT11Bits(int &tempTenths) {
  uint8_t b[5] = {0, 0, 0, 0, 0};
  pinMode(DHT_PIN, INPUT_PULLUP);                                // release the line, the sensor answers
  noInterrupts();
  int result = 0;
  if (spin(HIGH, 1000) == TIMEOUT) result = 1;
  else if (spin(LOW, 300) == TIMEOUT) result = 1;
  else if (spin(HIGH, 300) == TIMEOUT) result = 1;
  else {
    for (int i = 0; i < 40; i++) {
      uint32_t lo = spin(LOW, 200);
      uint32_t hi = spin(HIGH, 200);
      if (lo == TIMEOUT || hi == TIMEOUT) { result = 2; break; }
      b[i / 8] <<= 1;
      if (hi > lo) b[i / 8] |= 1;                                // a 1 has a longer high than low
    }
  }
  interrupts();
  if (result != 0) return result;
  if (b[4] != ((b[0] + b[1] + b[2] + b[3]) & 0xFF)) return 3;
  tempTenths = b[2] * 10 + (b[3] & 0x7F);
  if (b[3] & 0x80) tempTenths = -tempTenths;
  return 0;
}

// The 20 ms start pulse is timed with millis() so the other sensors keep running meanwhile.
void dhtTask() {
  unsigned long ms = millis();
  if (dhtState == 0) {
    if ((long)(ms - dhtNextMs) >= 0) {
      pinMode(DHT_PIN, OUTPUT);
      digitalWrite(DHT_PIN, LOW);
      dhtStartMs = ms;
      dhtState = 1;
    }
  } else if (ms - dhtStartMs >= 20) {
    int tenths = 0;
    int r = readDHT11Bits(tenths);
    dhtState = 0;
    dhtNextMs = millis() + 2000;                                 // the DHT11 needs 1 s or more between reads
    if (r == 0) {
      uint8_t p[11] = {0xA5, 0x5A, 'T', 2, 0};
      putMillis(p, millis());
      p[9] = tenths & 0xFF; p[10] = (tenths >> 8) & 0xFF;
      sendUdp(p, sizeof(p));
      lastTempTenths = tenths; dhtOk++;
    } else {
      dhtFail++;
    }
  }
}

// ---------------------------------------------------------------- Wi-Fi
void startWifi() {
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_NAME, WIFI_PASSWORD);
}

// ---------------------------------------------------------------- setup and loop
void setup() {
  Serial.begin(115200);
  delay(2000);                                                   // give the USB serial time to appear
  Serial.println("\nGLYPH C3: all-in-one sender (vibration, current, sound, temperature)");

  Wire.begin(SDA_PIN, SCL_PIN, 400000);
  writeReg(0x6B, 0x01); delay(100);                              // wake up the MPU6050
  writeReg(0x1C, 0x10); delay(10);                               // range +/-8 g (4096 counts per g)
  uint8_t who = 0, range = 0xFF;
  readRegs(0x75, &who, 1);
  if (!readRegs(0x1C, &range, 1)) Serial.println("MPU6050 NOT ANSWERING: check SDA=GPIO4, SCL=GPIO5, 3.3V, GND");
  Serial.printf("MPU6050 who am i: 0x%02X (0x68 is normal), range 0x%02X (should be 0x10)\n", who, range);

  vPacket[0] = 0xA5; vPacket[1] = 0x5A; vPacket[2] = 'V';
  vPacket[3] = V_SAMPLES * 6; vPacket[4] = 0;

  analogReadResolution(12);
  analogSetPinAttenuation(CURRENT_PIN, ADC_11db);                // up to about 2.5 V
  analogSetPinAttenuation(MIC_PIN, ADC_11db);
  for (int i = 0; i < 30; i++) { analogReadMilliVolts(CURRENT_PIN); delay(5); }   // let the ADC settle

  long total = 0;                                                // silent level of the mic
  for (int i = 0; i < 200; i++) { total += analogRead(MIC_PIN); delayMicroseconds(100); }
  micCentre = total / 200.0f;

  startWifi();
  Serial.print("Connecting to Wi-Fi");
  while (WiFi.status() != WL_CONNECTED) { delay(500); Serial.print("."); }
  WiFi.setSleep(false);
  Serial.println();
  Serial.print("Connected. Board address: "); Serial.println(WiFi.localIP());
  Serial.printf("Sending to %s port %d\n", LAPTOP_IP, LAPTOP_PORT);

  nextMpuUs = nextMicUs = micros();
  lastReport = lastWifiTry = millis();
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) {                           // lost the Wi-Fi: try again every 5 s
    if (millis() - lastWifiTry > 5000) { lastWifiTry = millis(); WiFi.disconnect(); startWifi(); }
    return;
  }

  uint32_t now = micros();
  if ((int32_t)(now - nextMicUs) >= 0) {                         // microphone: 8000 per second
    nextMicUs += 125;
    if ((int32_t)(now - nextMicUs) > 2000) nextMicUs = now + 125;     // fell behind: do not burst
    micSampleTick();
  }
  now = micros();
  if ((int32_t)(now - nextMpuUs) >= 0) {                         // vibration and current: 1000 per second
    nextMpuUs += 1000;
    if ((int32_t)(now - nextMpuUs) > 5000) nextMpuUs = now + 1000;    // fell behind: do not burst
    vibrationAndCurrentTick();
  }
  dhtTask();

  if (millis() - lastReport >= 1000) {                           // expect: V 1000, bad 0, C 50, M 20
    lastReport = millis();
    Serial.printf("V %lu/s (bad %lu) | C %lu/s %u mV | M %lu/s rms %u peak %u | T %.1f C (ok %lu, failed %lu)\n",
                  (unsigned long)vGood, (unsigned long)vBad, (unsigned long)cSent, lastMv,
                  (unsigned long)mSent, lastRms, lastPeak,
                  lastTempTenths == -1000 ? NAN : lastTempTenths / 10.0,
                  (unsigned long)dhtOk, (unsigned long)dhtFail);
    vGood = vBad = cSent = mSent = 0;
  }
}
