// DHT11 on the Glyph C3, using the Adafruit DHT library. Serial Monitor only.
//
// Install once in the Arduino IDE (Tools > Manage Libraries):
//   1. "DHT sensor library" by Adafruit
//   2. "Adafruit Unified Sensor" by Adafruit (the DHT library asks for it)
//
// Connections (DHT11 module with 3 pins, pull-up resistor already on it):
//   DHT11 VCC  -> 3.3V of the Glyph C3   (not 5V: the C3 pins are 3.3V only)
//   DHT11 GND  -> GND
//   DHT11 DATA -> GPIO 6 of the Glyph C3 (look for the pin marked 6, IO6 or D6)
// A bare 4-pin DHT11 needs a 10k resistor between VCC and DATA, and pin 3 stays empty.
//
// Arduino IDE: Board "ESP32C3 Dev Module", "USB CDC On Boot: Enabled", Serial Monitor 115200.

#include "DHT.h"

#define DHTPIN 6          // GPIO 6: a plain free pin (not a boot pin, not used by I2C or the ACS712)
#define DHTTYPE DHT11

DHT dht(DHTPIN, DHTTYPE);

void setup() {
  Serial.begin(115200);
  delay(1500);
  Serial.println();
  Serial.println("DHT11 test (Glyph C3, DATA on GPIO 6)");
  dht.begin();
  delay(1000);                       // the DHT11 needs about 1 s after power-up
}

void loop() {
  delay(2000);                       // the DHT11 can only be read about once per second

  float h = dht.readHumidity();
  float t = dht.readTemperature();   // degrees Celsius

  if (isnan(h) || isnan(t)) {
    Serial.println("Failed to read from the DHT11: check DATA pin, 3.3V, GND and the pull-up");
    return;
  }

  Serial.print("Temperature: ");
  Serial.print(t, 1);
  Serial.print(" C   Humidity: ");
  Serial.print(h, 0);
  Serial.println(" %");
}
