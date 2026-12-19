// DHT11 test on the Glyph C3. Serial Monitor only, no Wi-Fi, no extra library needed.
//
// Wiring (DHT11 module with 3 pins, which already has its pull-up resistor):
//   VCC  -> 3.3V
//   GND  -> GND
//   DATA -> GPIO 6 of the Glyph C3 (look for the pin marked 6, IO6 or D6)
// A bare 4-pin DHT11 needs a 10k resistor between VCC and DATA.
//
// Arduino IDE: Board "ESP32C3 Dev Module", "USB CDC On Boot: Enabled", Serial Monitor 115200.

const int DHT_PIN = 6;     // if nothing is read, try GPIO 7 or 10
const unsigned long READ_EVERY_MS = 2000;   // the DHT11 needs at least 1 second between reads

// 0 = ok, 1 = no answer from the sensor, 2 = timeout while reading bits, 3 = checksum wrong
int readDHT11(float &tempC, float &humidity) {
  uint8_t b[5] = {0, 0, 0, 0, 0};

  pinMode(DHT_PIN, OUTPUT);
  digitalWrite(DHT_PIN, LOW);
  delay(20);                                  // start signal: hold low for 18 ms or more
  pinMode(DHT_PIN, INPUT_PULLUP);             // release the line, the sensor answers

  noInterrupts();                             // the bits are only 26 us or 70 us wide
  int result = 0;
  if (pulseIn(DHT_PIN, LOW, 200) == 0) {      // sensor pulls low for about 80 us
    result = 1;
  } else if (pulseIn(DHT_PIN, HIGH, 200) == 0) {   // then high for about 80 us
    result = 1;
  } else {
    for (int i = 0; i < 40; i++) {
      unsigned long high = pulseIn(DHT_PIN, HIGH, 200);   // short high = 0, long high = 1
      if (high == 0) { result = 2; break; }
      b[i / 8] <<= 1;
      if (high > 40) b[i / 8] |= 1;
    }
  }
  interrupts();

  if (result != 0) return result;
  if (b[4] != ((b[0] + b[1] + b[2] + b[3]) & 0xFF)) return 3;

  humidity = b[0] + b[1] * 0.1;
  tempC = b[2] + (b[3] & 0x7F) * 0.1;
  if (b[3] & 0x80) tempC = -tempC;
  return 0;
}

unsigned long okCount = 0, failCount = 0;

void setup() {
  Serial.begin(115200);
  delay(1500);
  Serial.println();
  Serial.println("DHT11 test");
  Serial.print("data pin: GPIO ");
  Serial.println(DHT_PIN);
  Serial.println("Warm the sensor with your fingers to see the temperature rise.");
  Serial.println();
  delay(1000);                                // the DHT11 needs about 1 s after power-up
}

void loop() {
  float t = 0, h = 0;
  int r = readDHT11(t, h);

  if (r == 0) {
    okCount++;
    Serial.print("temperature ");
    Serial.print(t, 1);
    Serial.print(" C   humidity ");
    Serial.print(h, 0);
    Serial.print(" %   (ok ");
    Serial.print(okCount);
    Serial.print(", failed ");
    Serial.print(failCount);
    Serial.println(")");
  } else {
    failCount++;
    if (r == 1) Serial.println("no answer from the sensor: check DATA pin number, wiring, 3.3V and GND");
    if (r == 2) Serial.println("sensor started but the data was cut off: try reading again, check the pull-up");
    if (r == 3) Serial.println("data arrived but the checksum is wrong: noise or a loose wire");
  }

  delay(READ_EVERY_MS);
}
