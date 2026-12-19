// ACS712 current sensor test for the Pcbcupid GLYPH C3. Serial Monitor only, no Wi-Fi.
//
// Wiring:
//   ACS712 VCC -> 5 V (the board's 5V / USB pin; the sensor needs about 5 V)
//   ACS712 GND -> GND
//   ACS712 OUT -> 10k resistor -> SENSOR_PIN, and SENSOR_PIN -> 10k resistor -> GND
//                 (the two 10k resistors halve the voltage so the pin never sees more than 3.3 V)
//   The wire you want to measure goes through the two screw terminals of the sensor.
//   Keep SENSOR_PIN away from GPIO4 and GPIO5 (those are used by the MPU6050).
//
// Arduino IDE:  Board = "ESP32C3 Dev Module",  USB CDC On Boot = "Enabled",  115200 baud
//
// START-UP:  keep the motor OFF (no current) for the first 4 seconds.
//            The sketch measures the "zero current" voltage then.
//            Type  z  in the Serial Monitor (and press Enter) to measure the zero again.
//
// SAFETY:    low-voltage DC only for this test (your 12 V motor supply is fine).
//            Never put mains voltage through the ACS712 on the bench.

const int SENSOR_PIN = 3;            // an ADC1 pin on the C3 (GPIO0 to GPIO4 are ADC1; GPIO4 is the I2C wire).
                                     // Change this to match the pin you used.
const float DIVIDER_RATIO = 0.5;     // 10k + 10k divider: the pin sees half of the sensor output
const float SENSITIVITY = 0.185;     // volts per amp: 5 A module 0.185, 20 A module 0.100, 30 A module 0.066
const float DEADBAND_A = 0.03;       // readings smaller than this are shown as 0.00 A
const bool SHOW_MAGNITUDE = true;    // true: always show a positive current (direction does not matter for load).
                                     // false: keep the sign (negative = current flowing backwards, e.g. back EMF)
const bool PLOTTER = false;          // true: print only current_mA for the Serial Plotter

float zeroV = 2.5;                   // sensor output at zero current (measured at start-up)

// Sensor output voltage (after undoing the divider), averaged over 64 readings to smooth the noise.
float readSensorVolts(float *pinVolts = nullptr) {
  uint32_t sum = 0;
  for (int i = 0; i < 64; i++) {
    sum += analogReadMilliVolts(SENSOR_PIN);
    delayMicroseconds(200);
  }
  float pin = sum / 64.0 / 1000.0;
  if (pinVolts) *pinVolts = pin;
  return pin / DIVIDER_RATIO;
}

void measureZero() {
  Serial.println("Measuring the zero point. Motor must be OFF ...");
  delay(1000);
  for (int i = 0; i < 30; i++) { readSensorVolts(); delay(5); }   // throw away the first readings, the ADC needs to settle
  for (int attempt = 1; attempt <= 5; attempt++) {
    float sum = 0;
    const int N = 100;
    for (int i = 0; i < N; i++) { sum += readSensorVolts(); delay(10); }
    float z = sum / N;
    Serial.printf("Zero point try %d: %.3f V\n", attempt, z);
    if (z >= 2.2 && z <= 2.8) {                                   // believable: about half of 5 V
      zeroV = z;
      Serial.printf("Zero point accepted: %.3f V\n\n", zeroV);
      return;
    }
    delay(500);
  }
  zeroV = 2.5;                                                    // could not measure: use the normal value
  Serial.println("WARNING: the zero point never looked right, so 2.500 V is used.");
  Serial.println("Check the 5 V supply, the divider and the pin number, then type z.\n");
}

void setup() {
  Serial.begin(115200);
  delay(2000);                        // give the USB serial time to appear
  Serial.println("\nACS712 current test (GLYPH C3)");
  analogReadResolution(12);
  analogSetPinAttenuation(SENSOR_PIN, ADC_11db);   // lets the pin read up to about 2.5 V
  delay(2000);                        // time to switch the motor off
  measureZero();
}

void loop() {
  if (Serial.available()) {
    char c = Serial.read();
    if (c == 'z' || c == 'Z') measureZero();
  }

  // Collect readings for 200 ms, then show the average and the swing.
  float sum = 0, lo = 99, hi = -99, pinSum = 0;
  int n = 0;
  unsigned long start = millis();
  while (millis() - start < 200) {
    float pin;
    float v = readSensorVolts(&pin);
    sum += v; pinSum += pin; n++;
    if (v < lo) lo = v;
    if (v > hi) hi = v;
  }
  float volts = sum / n;
  float amps = (volts - zeroV) / SENSITIVITY;
  if (fabs(amps) < DEADBAND_A) amps = 0;
  if (SHOW_MAGNITUDE) amps = fabs(amps);
  float swing_mA = (hi - lo) / SENSITIVITY * 1000.0;   // how much the reading moved in these 200 ms

  if (PLOTTER) {
    Serial.printf("current_mA:%.0f\n", amps * 1000.0);
  } else {
    Serial.printf("pin %.3f V | sensor %.3f V | current %6.3f A (%5.0f mA) | noise +/-%.0f mA\n",
                  pinSum / n, volts, amps, amps * 1000.0, swing_mA / 2);
  }
  if (volts < 0.1)
    Serial.println("No signal from the sensor: check VCC, GND and the OUT wire.");
}
