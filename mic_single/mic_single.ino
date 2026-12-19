// Single analog microphone on ESP32 Dev Module, one channel.
// Wiring: mic VCC -> 3V3, GND -> GND, OUT -> GPIO4 (ADC2_CH0, right side of the board).
// ADC2 stops working while Wi-Fi is on, so use this for the Serial Plotter test only.
// Open Tools > Serial Plotter at 115200 to see the waveform and its peak.

const int MIC_PIN = 4;          // ADC2 pin (right side), does not work with Wi-Fi on

float centre = 2048;            // the mic's silent level, tracked automatically
float peak = 0;                 // slow-falling peak of the sound
unsigned long lastPrint = 0;

void setup() {
  Serial.begin(115200);
  analogReadResolution(12);     // readings 0..4095
  analogSetPinAttenuation(MIC_PIN, ADC_11db);
}

void loop() {
  int raw = analogRead(MIC_PIN);
  centre += (raw - centre) * 0.001;        // follow the slow drift
  float sound = raw - centre;              // 0 when quiet, swings up and down

  float level = fabs(sound);
  if (level > peak) peak = level;          // peak jumps up at once...
  else peak -= peak * 0.002;               // ...and falls slowly

  if (millis() - lastPrint >= 5) {         // 200 lines per second
    lastPrint = millis();
    Serial.printf("sound:%d peak:%d\n", (int)sound, (int)peak);
  }
  delayMicroseconds(100);                  // about 8 000 samples per second
}
