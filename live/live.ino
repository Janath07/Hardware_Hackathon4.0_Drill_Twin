// Live vibration monitor: learns "normal" from the first 20 events, then scores each one.
#include <Wire.h>
#include "drill_features.h"

const int SDA_PIN = 21, SCL_PIN = 22;
const uint8_t MPU = 0x68;
const float RPM = 0;          // spindle RPM, 0 = unknown (rotation tone unused)
const int LEARN = 20;         // healthy events to learn from

void writeReg(uint8_t reg, uint8_t val) {
  Wire.beginTransmission(MPU); Wire.write(reg); Wire.write(val); Wire.endTransmission();
}
void readRegs(uint8_t reg, uint8_t *dst, int n) {
  Wire.beginTransmission(MPU); Wire.write(reg); Wire.endTransmission(false);
  Wire.requestFrom((int)MPU, n);
  for (int i = 0; i < n; i++) dst[i] = Wire.read();
}
void fifoReset() { writeReg(0x23, 0x00); writeReg(0x6A, 0x04); delay(2); writeReg(0x6A, 0x40); writeReg(0x23, 0x08); }

int16_t win[20][3], hole[MAX_HOLE * 3];
int winN = 0, holeN = 0;
bool inHole = false;

float quiet[150];             // 3 seconds of 20 ms windows with nothing happening
int quietN = 0;
float high = 0, low = 0;

float table[LEARN][N_FEATURES], mu[N_FEATURES], sd[N_FEATURES], limit = 0;
int learned = 0, number = 0;
bool flags[3] = {false, false, false};

int byValue(const void *a, const void *b) {
  float d = *(const float *)a - *(const float *)b;
  return (d > 0) - (d < 0);
}

float windowRms() {
  float total = 0;
  for (int axis = 0; axis < 3; axis++) {
    float mean = 0, sq = 0;
    for (int i = 0; i < 20; i++) mean += win[i][axis] / 4096.0f;
    mean /= 20;
    for (int i = 0; i < 20; i++) {
      float v = win[i][axis] / 4096.0f - mean;
      sq += v * v;
    }
    total += sq / 20;
  }
  return sqrtf(total);
}

void setLevels() {            // same rule as find_holes() in drill.py
  qsort(quiet, quietN, sizeof(float), byValue);
  float m0 = quiet[quietN / 2];
  static float dev[150];
  for (int i = 0; i < quietN; i++) dev[i] = fabsf(quiet[i] - m0);
  qsort(dev, quietN, sizeof(float), byValue);
  float s0 = 1.4826f * dev[quietN / 2];
  high = fmaxf(m0 + 5 * s0, 2 * m0);
  low = fmaxf(m0 + 2 * s0, 1.5f * m0);
  Serial.printf("idle %.4f g. Event starts above %.4f g\n", m0, high);
  Serial.printf("Now make %d NORMAL events, about 1 second apart.\n", LEARN);
}

void train() {                // first 14 set mean and spread, last 6 set the threshold
  int fitN = LEARN * 7 / 10;
  for (int j = 0; j < N_FEATURES; j++) {
    float m = 0, v = 0;
    for (int i = 0; i < fitN; i++) m += table[i][j];
    m /= fitN;
    for (int i = 0; i < fitN; i++) v += (table[i][j] - m) * (table[i][j] - m);
    bool isLog = (j >= 3 && j <= 6) || j == 9;
    float floorSd = isLog ? 0.1f : 0.05f * fabsf(m) + 1e-6f;
    mu[j] = m;
    sd[j] = fmaxf(sqrtf(v / (fitN - 1)), floorSd);
  }
  float worst = 0;
  for (int i = fitN; i < LEARN; i++)
    for (int j = 0; j < N_FEATURES; j++) worst = fmaxf(worst, fabsf((table[i][j] - mu[j]) / sd[j]));
  limit = fmaxf(3.5f, 1.1f * worst);
  Serial.printf("LEARNING DONE. Threshold %.1f. Monitoring now.\n", limit);
}

void handleEvent() {
  float f[N_FEATURES];
  computeFeatures(hole, holeN, RPM, f);
  if (learned < LEARN) {
    memcpy(table[learned++], f, sizeof(f));
    Serial.printf("learned %d of %d (%d samples)\n", learned, LEARN, holeN);
    if (learned == LEARN) train();
    return;
  }
  float d = 0;
  int worst = 0;
  for (int j = 0; j < N_FEATURES; j++) {
    float z = fabsf((f[j] - mu[j]) / sd[j]);
    if (z > d) { d = z; worst = j; }
  }
  flags[number % 3] = d > limit;
  number++;
  int count = flags[0] + flags[1] + flags[2];
  const char *state = (d > 3 * limit || count >= 2) ? "ALERT" : (d > limit ? "watch" : "ok");
  Serial.printf("event %d  D=%.1f  %s  (%s)\n", number, d, state, FEATURE_NAMES[worst]);
}

void addWindow() {
  float r = windowRms();
  if (quietN < 150) {
    quiet[quietN++] = r;
    if (quietN == 150) setLevels();
    return;
  }
  if (!inHole && r > high) { inHole = true; holeN = 0; }
  if (!inHole) return;
  if (r >= low && holeN + 20 <= MAX_HOLE) {
    memcpy(&hole[holeN * 3], win, sizeof(win));
    holeN += 20;
    return;
  }
  inHole = false;
  if (holeN >= 60) {          // ignore bumps shorter than 60 ms
    handleEvent();
    fifoReset();              // drop what arrived while calculating
    winN = 0;
  }
}

void setup() {
  Serial.begin(115200);
  delay(1000);
  Wire.begin(SDA_PIN, SCL_PIN, 400000);
  writeReg(0x6B, 0x80); delay(100);
  writeReg(0x6B, 0x01); delay(100);
  writeReg(0x1A, 0x01);
  writeReg(0x19, 0x00);
  writeReg(0x1D, 0x01);
  writeReg(0x1C, 0x10);
  Serial.println("Keep the sensor STILL for 3 seconds...");
  fifoReset();
}

void loop() {
  uint8_t c[2], b[60];
  readRegs(0x72, c, 2);
  int bytes = (c[0] << 8) | c[1];
  if (bytes >= 500) { fifoReset(); winN = 0; inHole = false; return; }

  bytes -= bytes % 6;
  while (bytes > 0) {
    int n = min(bytes, 60);
    readRegs(0x74, b, n);
    bytes -= n;
    for (int s = 0; s < n; s += 6) {
      for (int i = 0; i < 3; i++) win[winN][i] = (int16_t)((b[s + 2 * i] << 8) | b[s + 2 * i + 1]);
      if (++winN == 20) {
        winN = 0;
        addWindow();
      }
    }
  }
}
