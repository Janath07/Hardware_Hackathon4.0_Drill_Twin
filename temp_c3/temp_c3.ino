// DHT11 temperature sender for the Glyph C3. Sends the temperature to the laptop by Wi-Fi (UDP),
// the same way the MPU6050 and current sketches do. No library needed for the DHT11.
//
// Connections (DHT11 module with 3 pins, which already has its pull-up resistor):
//   VCC  -> 3.3V
//   GND  -> GND
//   DATA -> D8 of the Glyph C3 (GPIO 8). If D8 gives "no answer", try GPIO 6 or 7 and change DHT_PIN.
// A bare 4-pin DHT11 needs a 10k resistor between VCC and DATA.
//
// Fill in the three lines below, then upload.
// Arduino IDE: Board "ESP32C3 Dev Module", "USB CDC On Boot: Enabled", Serial Monitor 115200.
//
// Packet sent to the laptop (UDP port 5005), same frame as the other sensors:
//   A5 5A | 'T' | length 2 (uint16 LE) | millis (uint32 LE) | temperature in tenths of a degree C (int16 LE)

#include <WiFi.h>
#include <WiFiUdp.h>

const char *WIFI_NAME     = "YOUR_WIFI_NAME";
const char *WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
const char *LAPTOP_IP     = "0.0.0.0";          // the laptop's IP address on that Wi-Fi

const int DHT_PIN = 8;
const unsigned long SEND_EVERY_MS = 2000;        // the DHT11 needs at least 1 second between reads
const int PORT = 5005;
const uint32_t TIMEOUT = 0xFFFFFFFF;

WiFiUDP udp;

static uint32_t spin(int level, uint32_t maxUs) {
  uint32_t t0 = micros();
  while (digitalRead(DHT_PIN) == level) {
    if (micros() - t0 > maxUs) return TIMEOUT;
  }
  return micros() - t0;
}

// 0 = ok, 1 = no answer, 2 = bits cut off, 3 = checksum wrong. tempTenths is in 0.1 degree C.
int readDHT11(int &tempTenths) {
  uint8_t b[5] = {0, 0, 0, 0, 0};

  pinMode(DHT_PIN, OUTPUT);
  digitalWrite(DHT_PIN, LOW);
  delay(20);
  pinMode(DHT_PIN, INPUT_PULLUP);

  noInterrupts();
  int result = 0;
  if (spin(HIGH, 1000) == TIMEOUT) {
    result = 1;
  } else if (spin(LOW, 300) == TIMEOUT) {
    result = 1;
  } else if (spin(HIGH, 300) == TIMEOUT) {
    result = 1;
  } else {
    for (int i = 0; i < 40; i++) {
      uint32_t lo = spin(LOW, 200);
      uint32_t hi = spin(HIGH, 200);
      if (lo == TIMEOUT || hi == TIMEOUT) { result = 2; break; }
      b[i / 8] <<= 1;
      if (hi > lo) b[i / 8] |= 1;               // a 1 has a longer high than low
    }
  }
  interrupts();

  if (result != 0) return result;
  if (b[4] != ((b[0] + b[1] + b[2] + b[3]) & 0xFF)) return 3;

  tempTenths = b[2] * 10 + (b[3] & 0x7F);
  if (b[3] & 0x80) tempTenths = -tempTenths;
  return 0;
}

void connectWifi() {
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_NAME, WIFI_PASSWORD);
  Serial.print("Connecting to Wi-Fi");
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.println();
  Serial.print("Connected. Board IP: ");
  Serial.println(WiFi.localIP());
}

void setup() {
  Serial.begin(115200);
  delay(1500);
  Serial.println();
  Serial.println("DHT11 temperature sender (Glyph C3)");
  connectWifi();
  delay(1000);                                    // the DHT11 needs about 1 s after power-up
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) connectWifi();

  int tenths = 0;
  int r = readDHT11(tenths);

  if (r == 0) {
    uint8_t p[11];
    uint32_t ms = millis();
    p[0] = 0xA5; p[1] = 0x5A; p[2] = 'T';
    p[3] = 2;    p[4] = 0;                        // payload length 2
    p[5] = ms & 0xFF; p[6] = (ms >> 8) & 0xFF; p[7] = (ms >> 16) & 0xFF; p[8] = (ms >> 24) & 0xFF;
    p[9] = tenths & 0xFF; p[10] = (tenths >> 8) & 0xFF;
    udp.beginPacket(LAPTOP_IP, PORT);
    udp.write(p, sizeof(p));
    udp.endPacket();
    Serial.print("sent temperature ");
    Serial.print(tenths / 10.0, 1);
    Serial.println(" C");
  } else {
    if (r == 1) Serial.println("no answer from the DHT11: check the DATA pin, 3.3V, GND");
    if (r == 2) Serial.println("DHT11 answered but the bits were cut off");
    if (r == 3) Serial.println("DHT11 checksum wrong");
  }

  delay(SEND_EVERY_MS);
}
