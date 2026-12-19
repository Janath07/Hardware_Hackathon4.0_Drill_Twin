// ACS712 current sensor on ESP32 Dev Module. Starts at zero.
// Wiring: ACS712 VCC->VIN (5V), GND->GND, OUT->10k->GPIO34->20k->GND
// Keep the motor OFF while it starts.

const int PIN = 34;
const float MV_PER_AMP = 185.0;   // 5A module: 185   20A module: 100   30A module: 66
const float DIVIDER = 1.5;        // undoes the 10k / 20k resistors
const float IGNORE_AMPS = 0.05;   // smaller than this is noise, shown as 0

float zeroMv = 0;

// Average of many readings over 200 ms. Returns millivolts at the SENSOR output.
float readSensorMv(float *swing) {
  uint32_t sum = 0, n = 0;
  int low = 5000, high = 0;
  unsigned long start = millis();
  while (millis() - start < 200) {
    int mv = analogReadMilliVolts(PIN);
    sum += mv; n++;
    low = min(low, mv); high = max(high, mv);
    delayMicroseconds(200);
  }
  if (swing) *swing = (high - low) * DIVIDER;
  return (float)sum / n * DIVIDER;
}

void setup() {
  Serial.begin(115200);
  delay(1000);
  Serial.println();
  Serial.println("Finding zero. Keep the motor OFF...");
  for (int i = 0; i < 10; i++) zeroMv += readSensorMv(NULL);
  zeroMv /= 10;
  Serial.printf("Zero = %.0f mV (should be about 2500)\n", zeroMv);
  if (zeroMv < 2200 || zeroMv > 2800)
    Serial.println("WARNING: zero is wrong. Check 5V, GND and both resistors.");
}

void loop() {
  float swing;
  float amps = (readSensorMv(&swing) - zeroMv) / MV_PER_AMP;
  if (fabs(amps) < IGNORE_AMPS) amps = 0;
  Serial.printf("current: %6.2f A    noise: %4.0f mV\n", amps, swing);
  delay(300);
}
