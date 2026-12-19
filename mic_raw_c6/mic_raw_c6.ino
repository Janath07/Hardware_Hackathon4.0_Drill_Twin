// Raw analog test for the Glyph C6. Prints the value of A0, A1, A2 and A3 five times a second.
// Use it to see which pin the microphone preamp signal is really on. Serial Monitor only.
//
// Wiring: mic preamp signal (J) -> A0 (GPIO 0), mic VCC -> 3.3V, GND -> GND.
// Arduino IDE (esp32 board package 3.0 or newer): Board "ESP32C6 Dev Module",
// "USB CDC On Boot: Enabled", Serial Monitor 115200.

const int PINS[4] = {0, 1, 2, 3};          // A0, A1, A2, A3

void setup() {
  Serial.begin(115200);
  delay(2000);
  Serial.println();
  Serial.println("Glyph C6 analog test: A0 A1 A2 A3 (raw 0-4095, millivolts)");
  Serial.println("Make some noise near the mic: the value of the pin with the mic should jump around.");
  analogReadResolution(12);
  for (int i = 0; i < 4; i++) analogSetPinAttenuation(PINS[i], ADC_11db);
}

void loop() {
  for (int i = 0; i < 4; i++) {
    int lo = 4095, hi = 0;                 // smallest and largest reading in 20 ms: shows if the signal moves
    long sum = 0;
    for (int k = 0; k < 40; k++) {
      int v = analogRead(PINS[i]);
      sum += v;
      if (v < lo) lo = v;
      if (v > hi) hi = v;
      delayMicroseconds(500);
    }
    Serial.printf("A%d avg %4ld (%4u mV) swing %4d   ", i, sum / 40, (unsigned)analogReadMilliVolts(PINS[i]), hi - lo);
  }
  Serial.println();
  delay(100);
}
