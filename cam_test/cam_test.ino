// ESP32-CAM (AI Thinker) test: see the camera in a web browser.
// Takes plain (RGB565) pictures and turns them into JPEG, so it also works with
// cameras that cannot make JPEG. If the camera fails, it prints the chip ID.
#include "esp_camera.h"
#include <WiFi.h>
#include <WebServer.h>
#include <Wire.h>
#include "img_converters.h"

const char *WIFI_NAME = "MADTITAN";
const char *WIFI_PASSWORD = "22222222";

WebServer server(80);

const char PAGE[] PROGMEM = R"HTML(
<!DOCTYPE html><html><head><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ESP32-CAM test</title></head><body style="font-family:sans-serif;text-align:center">
<h3>ESP32-CAM test</h3>
<img id="view" style="max-width:100%"><br><br>
<a href="/capture" download="bit.jpg"><button>Save photo</button></a>
<script>
const view = document.getElementById('view');
function next() { view.src = '/capture?t=' + Date.now(); }
view.onload = () => setTimeout(next, 100);
view.onerror = () => setTimeout(next, 1000);
next();
</script></body></html>
)HTML";

void sendPhoto() {
  camera_fb_t *old = esp_camera_fb_get();      // throw away the stored frame
  if (old) esp_camera_fb_return(old);
  camera_fb_t *frame = esp_camera_fb_get();    // take a fresh one
  if (!frame) { server.send(500, "text/plain", "camera failed"); return; }
  uint8_t *jpg = NULL;
  size_t len = 0;
  bool ok = frame2jpg(frame, 80, &jpg, &len);   // convert to JPEG
  esp_camera_fb_return(frame);
  if (!ok) { server.send(500, "text/plain", "conversion failed"); return; }
  server.setContentLength(len);
  server.send(200, "image/jpeg", "");
  server.client().write(jpg, len);
  free(jpg);
}

// Ask the camera chip who it is. Only used when the camera fails to start.
int readReg(uint8_t addr, uint16_t reg, bool wide) {
  Wire.beginTransmission(addr);
  if (wide) Wire.write(reg >> 8);
  Wire.write(reg & 0xFF);
  if (Wire.endTransmission() != 0 || Wire.requestFrom((int)addr, 1) != 1) return -1;
  return Wire.read();
}

void identifyCamera() {
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcAttach(0, 20000000, 1); ledcWrite(0, 1);              // the camera needs a clock
#else
  ledcSetup(0, 20000000, 1); ledcAttachPin(0, 0); ledcWrite(0, 1);
#endif
  pinMode(32, OUTPUT); digitalWrite(32, LOW);               // camera power on
  delay(100);
  Wire.begin(26, 27, 100000);
  int found = 0;
  for (uint8_t a = 8; a < 120; a++) {
    Wire.beginTransmission(a);
    if (Wire.endTransmission() == 0) { Serial.printf("chip answers at address 0x%02X\n", a); found++; }
  }
  if (!found) { Serial.println("NO CHIP ANSWERS: ribbon cable, camera or power problem"); return; }
  Serial.printf("GC-type id:  %02X %02X\n", readReg(0x3C, 0xF0, false), readReg(0x3C, 0xF1, false));
  Serial.printf("OV3660 id:   %02X %02X\n", readReg(0x3C, 0x300A, true), readReg(0x3C, 0x300B, true));
  Wire.beginTransmission(0x30); Wire.write(0xFF); Wire.write(0x01); Wire.endTransmission();
  Serial.printf("OV2640 id:   %02X %02X\n", readReg(0x30, 0x0A, false), readReg(0x30, 0x0B, false));
}

void setup() {
  Serial.begin(115200);
  delay(500);

  camera_config_t c = {};                      // pin numbers of the AI Thinker board
  c.pin_pwdn = 32;  c.pin_reset = -1;  c.pin_xclk = 0;
  c.pin_sccb_sda = 26;  c.pin_sccb_scl = 27;
  c.pin_d7 = 35;  c.pin_d6 = 34;  c.pin_d5 = 39;  c.pin_d4 = 36;
  c.pin_d3 = 21;  c.pin_d2 = 19;  c.pin_d1 = 18;  c.pin_d0 = 5;
  c.pin_vsync = 25;  c.pin_href = 23;  c.pin_pclk = 22;
  c.xclk_freq_hz = 20000000;
  c.ledc_channel = LEDC_CHANNEL_0;
  c.ledc_timer = LEDC_TIMER_0;
  c.pixel_format = PIXFORMAT_RGB565;
  c.frame_size = FRAMESIZE_QVGA;               // 320 x 240 to start with
  c.jpeg_quality = 12;
  c.fb_count = 1;
  c.fb_location = psramFound() ? CAMERA_FB_IN_PSRAM : CAMERA_FB_IN_DRAM;

  esp_err_t error = esp_camera_init(&c);
  if (error != ESP_OK) {
    Serial.printf("CAMERA FAILED, error 0x%x. Check the ribbon cable and 5V power.\n", error);
    while (true) { identifyCamera(); delay(5000); }
  }
  Serial.println("Camera OK");

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_NAME, WIFI_PASSWORD);
  while (WiFi.status() != WL_CONNECTED) { delay(500); Serial.print("."); }
  WiFi.setSleep(false);

  server.on("/", []() { server.send_P(200, "text/html", PAGE); });
  server.on("/capture", sendPhoto);
  server.begin();
}

void loop() {
  server.handleClient();
  static unsigned long last = 0;
  if (millis() - last > 5000) {                // repeat the address every 5 seconds
    last = millis();
    Serial.print("Open this in your browser:  http://");
    Serial.println(WiFi.localIP());
  }
  delay(2);
}
