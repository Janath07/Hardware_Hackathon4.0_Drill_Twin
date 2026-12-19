// Finds which ESP32 Dev Module pin the DHT11 DATA wire is on. Serial Monitor only, no library.
//
// Wire the DHT11 as before (VCC -> 3.3V, GND -> GND, DATA -> the pin you think is right),
// upload this, and read the Serial Monitor. Every 4 seconds it tries each pin in the
// list below and says which one got an answer from the sensor.
//
// Pins 0, 2, 12, 15 (boot pins) and 6 to 11 (flash) are not tried.
//
// Arduino IDE: Board "ESP32 Dev Module", Serial Monitor 115200.

const int PINS[] = {4, 13, 14, 16, 17, 18, 19, 21, 22, 23, 25, 26, 27, 32, 33};
const int PIN_COUNT = sizeof(PINS) / sizeof(PINS[0]);

// 0 = ok, 1 = no answer, 2 = timeout reading bits, 3 = checksum wrong
int readDHT11(int pin, float &tempC, float &humidity) {
  uint8_t b[5] = {0, 0, 0, 0, 0};

  pinMode(pin, OUTPUT);
  digitalWrite(pin, LOW);
  delay(20);
  pinMode(pin, INPUT_PULLUP);

  noInterrupts();
  int result = 0;
  if (pulseIn(pin, LOW, 1000) == 0) {
    result = 1;
  } else if (pulseIn(pin, HIGH, 1000) == 0) {
    result = 1;
  } else {
    for (int i = 0; i < 40; i++) {
      unsigned long high = pulseIn(pin, HIGH, 500);
      if (high == 0) { result = 2; break; }
      b[i / 8] <<= 1;
      if (high > 40) b[i / 8] |= 1;
    }
  }
  interrupts();

  pinMode(pin, INPUT);                        // leave the pin quiet before trying the next one
  if (result != 0) return result;
  if (b[4] != ((b[0] + b[1] + b[2] + b[3]) & 0xFF)) return 3;

  humidity = b[0] + b[1] * 0.1;
  tempC = b[2] + (b[3] & 0x7F) * 0.1;
  if (b[3] & 0x80) tempC = -tempC;
  return 0;
}

void setup() {
  Serial.begin(115200);
  delay(1500);
  Serial.println();
  Serial.println("DHT11 pin scan");
  delay(1000);
}

void loop() {
  bool found = false;
  Serial.println("---- scanning ----");
  for (int i = 0; i < PIN_COUNT; i++) {
    float t = 0, h = 0;
    int r = readDHT11(PINS[i], t, h);
    if (r == 0) {
      found = true;
      Serial.print("FOUND on GPIO ");
      Serial.print(PINS[i]);
      Serial.print(": ");
      Serial.print(t, 1);
      Serial.print(" C, ");
      Serial.print(h, 0);
      Serial.println(" %");
    } else if (r != 1) {
      Serial.print("something answered on GPIO ");
      Serial.print(PINS[i]);
      Serial.println(" but the data was bad (check wiring and pull-up)");
    }
    delay(1100);                              // the DHT11 needs 1 s between reads
  }
  if (!found) Serial.println("no sensor answered on any pin");
  delay(2000);
}
