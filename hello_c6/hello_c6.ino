// Serial link test for the Glyph C6. It should print "hello 0", "hello 1", ... once a second.
// Arduino IDE (esp32 board package 3.0 or newer): Board "ESP32C6 Dev Module",
// "USB CDC On Boot: Enabled", Serial Monitor 115200.

int counter = 0;

void setup() {
  Serial.begin(115200);
  delay(2000);
  Serial.println();
  Serial.println("Glyph C6 serial test");
}

void loop() {
  Serial.printf("hello %d\n", counter);
  counter++;
  delay(1000);
}
