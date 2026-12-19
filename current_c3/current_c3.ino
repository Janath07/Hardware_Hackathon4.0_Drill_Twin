// ACS712 current sender for the Pcbcupid GLYPH C3: reads the sensor and sends it to the laptop.
// Nothing else. All calculation (zero point, amps, HIGH / LOW) is done on the laptop,
// by current_monitor.py.
//
// Wiring (same as the Serial Monitor test):
//   ACS712 VCC -> 5 V,  GND -> GND
//   ACS712 OUT -> 10k -> SENSOR_PIN, and SENSOR_PIN -> 10k -> GND   (halves the voltage)
//   Low-voltage DC only for bench tests. Never put mains through the sensor.
//
// Arduino IDE settings:  Board = "ESP32C3 Dev Module"
//                        USB CDC On Boot = "Enabled"
//                        Serial Monitor speed = 115200
// If upload fails: hold the BOOT button, press RESET, release BOOT, upload again.
#include <WiFi.h>
#include <WiFiUdp.h>

const char *WIFI_NAME = "YOUR_WIFI_NAME";
const char *WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
const char *LAPTOP_IP = "0.0.0.0";      // laptop's IPv4 address from ipconfig
const int LAPTOP_PORT = 5005;

const int SENSOR_PIN = 3;               // an ADC1 pin (GPIO0 to GPIO4). GPIO4 and GPIO5 are the MPU6050 wires.
const int SEND_EVERY_MS = 20;           // 50 packets per second
const int AVERAGE_OF = 32;              // readings averaged into each packet (smooths the noise)

WiFiUDP udp;

// Packet: A5 5A | 'C' | length = 4 (uint16 LE) | millis (uint32 LE) | pin millivolts (uint16 LE) | temperature (int16 LE, -1000 = none)
uint8_t packet[13] = {0xA5, 0x5A, 'C', 4, 0};
unsigned long nextSend, lastReport;
int sent = 0;
uint16_t lastMv = 0;

void setup() {
  Serial.begin(115200);
  delay(2000);                          // give the USB serial time to appear
  Serial.println("\nGLYPH C3: current sender");

  analogReadResolution(12);
  analogSetPinAttenuation(SENSOR_PIN, ADC_11db);          // lets the pin read up to about 2.5 V
  for (int i = 0; i < 30; i++) { analogReadMilliVolts(SENSOR_PIN); delay(5); }   // let the ADC settle

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_NAME, WIFI_PASSWORD);
  while (WiFi.status() != WL_CONNECTED) { delay(500); Serial.print("."); }
  WiFi.setSleep(false);
  Serial.println("\nWi-Fi connected, sending data");
  Serial.print("Board address: "); Serial.println(WiFi.localIP());
  nextSend = millis();
  lastReport = millis();
}

void loop() {
  if ((long)(millis() - nextSend) >= 0) {
    nextSend += SEND_EVERY_MS;
    if ((long)(millis() - nextSend) > 200) nextSend = millis();    // fell behind: do not burst

    uint32_t sum = 0;
    for (int i = 0; i < AVERAGE_OF; i++) {
      sum += analogReadMilliVolts(SENSOR_PIN);
      delayMicroseconds(100);
    }
    uint16_t mv = sum / AVERAGE_OF;
    int16_t temperature = -1000;                           // no temperature sensor in this test
    uint32_t t = millis();
    packet[5] = t; packet[6] = t >> 8; packet[7] = t >> 16; packet[8] = t >> 24;
    packet[9] = mv; packet[10] = mv >> 8;
    packet[11] = temperature & 0xFF; packet[12] = (temperature >> 8) & 0xFF;

    udp.beginPacket(LAPTOP_IP, LAPTOP_PORT);
    udp.write(packet, sizeof(packet));
    udp.endPacket();
    sent++;
    lastMv = mv;
  }
  if (millis() - lastReport >= 1000) {
    Serial.printf("sent %d packets, last pin reading %u mV\n", sent, lastMv);   // expect about 50
    sent = 0;
    lastReport = millis();
  }
}
