// Drill sound monitor for the Glyph C6: tells you in words if the drill sounds NORMAL, CHIRPING or BREAKING.
// Wiring: mic VCC->3.3V, GND->GND, signal J of the transistor preamp -> pin A0 (GPIO 0, ADC1, works with Wi-Fi).
//         Leave the MSR pad on the back of the board open: it connects the battery divider to A0.
// Arduino IDE (esp32 board package 3.0 or newer): Board "ESP32C6 Dev Module", "USB CDC On Boot: Enabled",
// Serial Monitor at 115200. If the upload fails: hold BOOT while plugging in the USB cable, upload, press RESET.
// Keep the room quiet and the drill OFF for the first 3 seconds.

const int MIC_PIN = 0;             // A0 = GPIO 0 (ADC1 channel 0)
const float LOUD_TIMES = 1.6;       // sound counts as loud above this many times the quiet level
const bool SHOW_LEVELS = true;     // true: print the live loudness 5 times a second, to tune
const int N = 400;                 // 50 ms of sound at 8000 samples per second

float centre = 2048;               // silent level of the mic
float noise = 0;                   // loudness of the quiet room
float normal = 0;                  // slow average loudness while drilling
int chirpCount = 0, lastState = -1;
unsigned long lastLine = 0;
int16_t buf[N];

const char *NAMES[] = {"QUIET", "NORMAL DRILLING", "CHIRPING (squeal, bit is rubbing or worn)", "BREAKING (sudden loud crack)"};

void setup() {
  Serial.begin(115200);
  delay(1500);                                   // give the USB serial time to open on the C6
  analogReadResolution(12);
  analogSetPinAttenuation(MIC_PIN, ADC_11db);
  Serial.println();
  Serial.println("Learning the quiet room (3 s)... drill OFF");
  float sum = 0; int windows = 0;
  unsigned long end = millis() + 3000;
  while (millis() < end) {                       // find the silent level and noise
    long total = 0;
    for (int i = 0; i < N; i++) { buf[i] = analogRead(MIC_PIN); total += buf[i]; delayMicroseconds(100); }
    centre = total / (float)N;
    float s = 0;
    for (int i = 0; i < N; i++) s += (buf[i] - centre) * (buf[i] - centre);
    sum += sqrt(s / N); windows++;
  }
  noise = max(5.0f, sum / windows);
  Serial.printf("Quiet level = %.0f. Now start the drill.\n", noise);
}

void loop() {
  unsigned long t0 = micros();
  for (int i = 0; i < N; i++) {                  // record 50 ms
    unsigned long due = t0 + i * 125UL;
    while (micros() < due) {}
    buf[i] = analogRead(MIC_PIN);
  }
  float total = 0;
  for (int i = 0; i < N; i++) total += buf[i];
  centre += (total / N - centre) * 0.05;

  float sq = 0, peak = 0;
  for (int i = 0; i < N; i++) {
    float x = buf[i] - centre;
    sq += x * x;
    peak = max(peak, fabsf(x));
  }
  float rms = sqrt(sq / N);

  // pitch: count crossings of the centre line (with a dead band so hiss is ignored)
  float band = max(10.0f, 0.3f * rms);
  int crossings = 0, side = 0;
  for (int i = 0; i < N; i++) {
    float x = buf[i] - centre;
    int now = x > band ? 1 : (x < -band ? -1 : 0);
    if (now != 0 && side != 0 && now != side) crossings++;
    if (now != 0) side = now;
  }
  float pitchHz = crossings / 2.0f / 0.05f;      // crossings per 50 ms

  bool loud = rms > LOUD_TIMES * noise;
  int state = loud ? 1 : 0;
  float reference = max(normal, LOUD_TIMES * noise);   // works even before any drilling was heard
  if (loud && peak > 4 * reference && rms > 2.5 * reference) state = 3;   // sudden jump
  if (state != 3 && loud && pitchHz > 2000 && rms > 1.2 * normal) chirpCount++; else chirpCount = 0;
  if (chirpCount >= 3) state = 2;                // high pitch for 150 ms in a row
  if (state == 1) normal = normal == 0 ? rms : normal + (rms - normal) * 0.05;
  if (!loud) normal *= 0.999;

  if (SHOW_LEVELS && millis() - lastLine > 200) Serial.printf("  level %4.0f (quiet %.0f, loud above %.0f)  peak %4.0f\n", rms, noise, LOUD_TIMES * noise, peak);
  if (state != lastState || millis() - lastLine > 1000) {
    lastLine = millis();
    Serial.printf("%-45s loudness %4.0f   pitch %4.0f Hz\n", NAMES[state], rms, pitchHz);
    lastState = state;
  }
}
