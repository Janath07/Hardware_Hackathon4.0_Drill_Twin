// DHT11 test on the Glyph C3. Serial Monitor only, no library needed.
//
// Wiring (DHT11 module with 3 pins, which already has its pull-up resistor):
//   VCC  -> 3.3V
//   GND  -> GND
//   DATA -> D8 of the Glyph C3 (GPIO 8). GPIO 8 is a boot-strapping pin and may also
//           drive an on-board LED; if it fails, try another free pin (6, 7 or 10) and
//           change DHT_PIN below.
// A bare 4-pin DHT11 needs a 10k resistor between VCC and DATA, and its pin 3 stays empty.
//
// Arduino IDE: Board "ESP32C3 Dev Module", "USB CDC On Boot: Enabled", Serial Monitor 115200.

const int DHT_PIN = 8;
const unsigned long READ_EVERY_MS = 2000;   // the DHT11 needs at least 1 second between reads
const uint32_t TIMEOUT = 0xFFFFFFFF;

uint8_t lastBytes[5];
uint32_t lowUs[40], highUs[40];

// Waits while the pin stays at `level` and returns how long that took in microseconds.
// Returns TIMEOUT if it lasts longer than maxUs.
static uint32_t spin(int level, uint32_t maxUs) {
  uint32_t t0 = micros();
  while (digitalRead(DHT_PIN) == level) {
    if (micros() - t0 > maxUs) return TIMEOUT;
  }
  return micros() - t0;
}

// 0 = ok, 1 = no answer from the sensor, 2 = timeout while reading bits, 3 = checksum wrong
int readDHT11(float &tempC, float &humidity) {
  for (int i = 0; i < 5; i++) lastBytes[i] = 0;
  for (int i = 0; i < 40; i++) { lowUs[i] = 0; highUs[i] = 0; }

  pinMode(DHT_PIN, OUTPUT);
  digitalWrite(DHT_PIN, LOW);
  delay(20);                                  // start signal: hold low for 18 ms or more
  pinMode(DHT_PIN, INPUT_PULLUP);             // release the line, the sensor answers

  noInterrupts();                             // the bits are only 26 us or 70 us wide
  int result = 0;
  if (spin(HIGH, 1000) == TIMEOUT) {          // wait for the sensor to pull the line low
    result = 1;
  } else if (spin(LOW, 300) == TIMEOUT) {     // sensor low, about 80 us
    result = 1;
  } else if (spin(HIGH, 300) == TIMEOUT) {    // sensor high, about 80 us
    result = 1;
  } else {
    for (int i = 0; i < 40; i++) {
      lowUs[i] = spin(LOW, 200);              // about 50 us before every bit
      highUs[i] = spin(HIGH, 200);            // about 26 us for a 0, about 70 us for a 1
      if (lowUs[i] == TIMEOUT || highUs[i] == TIMEOUT) { result = 2; break; }
      lastBytes[i / 8] <<= 1;
      if (highUs[i] > lowUs[i]) lastBytes[i / 8] |= 1;   // a 1 has a longer high than low
    }
  }
  interrupts();

  if (result != 0) return result;
  uint8_t *b = lastBytes;
  if (b[4] != ((b[0] + b[1] + b[2] + b[3]) & 0xFF)) return 3;

  humidity = b[0] + b[1] * 0.1;
  tempC = b[2] + (b[3] & 0x7F) * 0.1;
  if (b[3] & 0x80) tempC = -tempC;
  return 0;
}

void printDebug() {
  Serial.print("  raw bytes: ");
  for (int i = 0; i < 5; i++) { Serial.print(lastBytes[i]); Serial.print(' '); }
  Serial.println();
  Serial.print("  first 8 bits (low/high us): ");
  for (int i = 0; i < 8; i++) {
    Serial.print(lowUs[i] == TIMEOUT ? 9999 : lowUs[i]);
    Serial.print('/');
    Serial.print(highUs[i] == TIMEOUT ? 9999 : highUs[i]);
    Serial.print("  ");
  }
  Serial.println();
}

unsigned long okCount = 0, failCount = 0;

void setup() {
  Serial.begin(115200);
  delay(1000);
  Serial.println();
  Serial.println("DHT11 test (Glyph C3, no library)");
  Serial.print("data pin: GPIO ");
  Serial.println(DHT_PIN);
  Serial.println("Warm the sensor with your fingers to see the temperature rise.");
  Serial.println();

  pinMode(DHT_PIN, INPUT_PULLUP);
  delay(100);
  Serial.println(digitalRead(DHT_PIN) == HIGH ? "DATA line rests HIGH: good"
                                              : "DATA line rests LOW: shorted to GND, wrong pin, or faulty sensor");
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
    if (r == 1) Serial.println("no answer from the sensor: check DATA pin number, wiring, 3V3 and GND");
    if (r == 2) Serial.println("sensor answered but the bits were cut off");
    if (r == 3) Serial.println("data arrived but the checksum is wrong");
    if (r != 1) printDebug();
  }

  delay(READ_EVERY_MS);
}
