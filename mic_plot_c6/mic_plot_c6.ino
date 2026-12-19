// Microphone waveform for the Arduino Serial Plotter, Glyph C6.
// Wiring: mic preamp signal (J) -> A0 (GPIO 0), mic VCC -> 3.3V, GND -> GND.
// Arduino IDE (esp32 board package 3.0 or newer): Board "ESP32C6 Dev Module", "USB CDC On Boot: Enabled".
// Close the Serial Monitor, then open Tools > Serial Plotter (baud 115200).
//
// MODE 1  WAVE = true : the real waveform. 200 samples at 8000 per second (25 ms), shown a few times a second.
//                       Talk or clap near the mic: the wave must swing up and down around 0.
// MODE 2  WAVE = false: the loudness over time (about 20 points a second): "level" and "peak", plus the
//                       "loud_limit" line. Easier to see slow changes, such as a drill starting.
//
// The two flat lines "top" and "bottom" only keep the plot from jumping up and down. Change RANGE to zoom.

const bool WAVE = true;
const int MIC_PIN = 0;                // A0 = GPIO 0
const int RANGE = 400;                // plot height: +/- this many ADC counts
const float LOUD_TIMES = 1.6;         // used for the loud_limit line in MODE 2

const int N = 200;
int16_t buf[N];
float centre = 2048;
float quiet = 0;
int quietWindows = 0;

void setup() {
  Serial.begin(115200);
  delay(2000);
  analogReadResolution(12);
  analogSetPinAttenuation(MIC_PIN, ADC_11db);
}

void loop() {
  unsigned long t0 = micros();
  for (int i = 0; i < N; i++) {                      // record 25 ms at 8000 samples per second
    unsigned long due = t0 + i * 125UL;
    while (micros() < due) {}
    buf[i] = analogRead(MIC_PIN);
  }
  float total = 0;
  for (int i = 0; i < N; i++) total += buf[i];
  centre += (total / N - centre) * 0.2;              // follows the silent level of the mic

  if (WAVE) {
    for (int i = 0; i < N; i++) {
      Serial.print("mic:");        Serial.print(buf[i] - centre, 0);
      Serial.print(",top:");       Serial.print(RANGE);
      Serial.print(",bottom:");    Serial.println(-RANGE);
    }
    delay(150);                                      // a gap so the bursts can be told apart
  } else {
    float sq = 0, peak = 0;
    for (int i = 0; i < N; i++) {
      float x = buf[i] - centre;
      sq += x * x;
      if (fabsf(x) > peak) peak = fabsf(x);
    }
    float rms = sqrt(sq / N);
    if (quietWindows < 80) {                         // first 2 s: learn the quiet level
      quiet = (quiet * quietWindows + rms) / (quietWindows + 1);
      quietWindows++;
    }
    Serial.print("level:");      Serial.print(rms, 0);
    Serial.print(",peak:");      Serial.print(peak, 0);
    Serial.print(",loud_limit:"); Serial.print(LOUD_TIMES * max(quiet, 5.0f), 0);
    Serial.print(",top:");       Serial.print(RANGE);
    Serial.print(",bottom:");    Serial.println(0);
    delay(25);
  }
}
