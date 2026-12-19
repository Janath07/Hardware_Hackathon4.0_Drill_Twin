// Test only: send current (ACS712) and temperature (DHT11) to the laptop over Wi-Fi.
// Needs "DHT sensor library" by Adafruit.
#include <WiFi.h>
#include <WiFiUdp.h>
#include <DHT.h>

const char *WIFI_NAME = "YOUR_WIFI_NAME";
const char *WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
const char *LAPTOP_IP = "0.0.0.0";      // laptop's IPv4 address from ipconfig

const int CURRENT_PIN = 34;             // ACS712 OUT -> 10k -> pin 34 -> 20k -> GND
const int DHT_PIN = 4;
DHT dht(DHT_PIN, DHT11);
WiFiUDP udp;

void setup() {
  Serial.begin(115200);
  dht.begin();
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_NAME, WIFI_PASSWORD);
  while (WiFi.status() != WL_CONNECTED) { delay(500); Serial.print("."); }
  Serial.println("\nWi-Fi connected, sending data");
}

void loop() {
  uint32_t sum = 0;
  for (int i = 0; i < 500; i++) {          // average about half a second
    sum += analogReadMilliVolts(CURRENT_PIN);
    delay(1);
  }
  uint16_t pinMv = sum / 500;
  float temp = dht.readTemperature();
  int16_t tenths = isnan(temp) ? -1000 : (int16_t)(temp * 10);

  uint8_t packet[13] = {0xA5, 0x5A, 'C', 4, 0};   // same format as step2.ino
  memcpy(packet + 9, &pinMv, 2);
  memcpy(packet + 11, &tenths, 2);
  udp.beginPacket(LAPTOP_IP, 5005);
  udp.write(packet, sizeof(packet));
  udp.endPacket();
  Serial.printf("sent: pin %u mV, temperature %.1f C\n", pinMv, tenths / 10.0);
  delay(500);
}
