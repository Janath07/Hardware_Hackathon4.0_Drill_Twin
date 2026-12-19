// Microphone sender for the Glyph C3. Listens to the drill sound and sends ONLY the three
// numbers the laptop needs, 20 times a second (not the raw sound).
//
// Wiring: mic VCC->3.3V, GND->GND, signal J of the transistor preamp -> pin A0 (GPIO 0, ADC1).
// Fill in the three Wi-Fi lines, then upload.
// Arduino IDE: Board "ESP32C3 Dev Module", "USB CDC On Boot: Enabled", Serial Monitor 115200.
//
// Packet sent to the laptop (UDP port 5005), same frame as the other sensors:
//   A5 5A | 'M' | length 6 (uint16 LE) | millis (uint32 LE) | rms (uint16 LE) | peak (uint16 LE) | crossings (uint16 LE)
//   rms       = loudness of the last 50 ms
//   peak      = biggest swing in the last 50 ms
//   crossings = how many times the sound crossed its centre line (the laptop turns this into pitch)
// The laptop (mic_monitor.py) decides NORMAL / CHIRPING / BREAKING, so you can tune it without re-uploading.

#include <WiFi.h>
#include <WiFiUdp.h>

const char *WIFI_NAME     = "YOUR_WIFI_NAME";
const char *WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
const char *LAPTOP_IP     = "0.0.0.0";          // the laptop's IP address on that Wi-Fi

const int MIC_PIN = 0;               // A0 = GPIO 0 (ADC1 channel 0)
const int PORT = 5005;
const int N = 400;                   // 50 ms of sound at 8000 samples per second

WiFiUDP udp;
float centre = 2048;                 // silent level of the mic
int16_t buf[N];
unsigned long lastPrint = 0, sentCount = 0;

void connectWifi() {
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_NAME, WIFI_PASSWORD);
  Serial.print("Connecting to Wi-Fi");
  while (WiFi.status() != WL_CONNECTED) { delay(500); Serial.print("."); }
  Serial.println();
  Serial.print("Connected. Board IP: ");
  Serial.println(WiFi.localIP());
}

void setup() {
  Serial.begin(115200);
  delay(1500);
  analogReadResolution(12);
  analogSetPinAttenuation(MIC_PIN, ADC_11db);
  Serial.println();
  Serial.println("Microphone sender (Glyph C3)");
  connectWifi();
  // find the silent level of the mic before the first window
  long total = 0;
  for (int i = 0; i < N; i++) { total += analogRead(MIC_PIN); delayMicroseconds(100); }
  centre = total / (float)N;
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) connectWifi();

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

  float band = max(10.0f, 0.3f * rms);           // dead band so hiss is not counted as pitch
  int crossings = 0, side = 0;
  for (int i = 0; i < N; i++) {
    float x = buf[i] - centre;
    int now = x > band ? 1 : (x < -band ? -1 : 0);
    if (now != 0 && side != 0 && now != side) crossings++;
    if (now != 0) side = now;
  }

  uint16_t r = (uint16_t)(rms + 0.5f), pk = (uint16_t)(peak + 0.5f), cr = (uint16_t)crossings;
  uint32_t ms = millis();
  uint8_t p[15];
  p[0] = 0xA5; p[1] = 0x5A; p[2] = 'M';
  p[3] = 6;    p[4] = 0;
  p[5] = ms & 0xFF; p[6] = (ms >> 8) & 0xFF; p[7] = (ms >> 16) & 0xFF; p[8] = (ms >> 24) & 0xFF;
  p[9] = r & 0xFF;  p[10] = r >> 8;
  p[11] = pk & 0xFF; p[12] = pk >> 8;
  p[13] = cr & 0xFF; p[14] = cr >> 8;
  udp.beginPacket(LAPTOP_IP, PORT);
  udp.write(p, sizeof(p));
  udp.endPacket();
  sentCount++;

  if (millis() - lastPrint > 1000) {
    lastPrint = millis();
    Serial.printf("sent %lu packets, last: rms %u peak %u crossings %u\n", sentCount, r, pk, cr);
  }
}
