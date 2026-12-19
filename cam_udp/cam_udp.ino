// ESP32-CAM (AI Thinker): send live pictures to the laptop by UDP.
// View them with cam_view.py
#include "esp_camera.h"
#include "img_converters.h"
#include <WiFi.h>
#include <WiFiUdp.h>

const char *WIFI_NAME = "MADTITAN";
const char *WIFI_PASSWORD = "22222222";
const char *LAPTOP_IP = "0.0.0.0";      // laptop's IPv4 address from ipconfig
const int PORT = 5006;

WiFiUDP udp;
bool cameraMakesJpeg = true;

bool startCamera(pixformat_t format) {
  camera_config_t c = {};                      // pin numbers of the AI Thinker board
  c.pin_pwdn = 32;  c.pin_reset = -1;  c.pin_xclk = 0;
  c.pin_sccb_sda = 26;  c.pin_sccb_scl = 27;
  c.pin_d7 = 35;  c.pin_d6 = 34;  c.pin_d5 = 39;  c.pin_d4 = 36;
  c.pin_d3 = 21;  c.pin_d2 = 19;  c.pin_d1 = 18;  c.pin_d0 = 5;
  c.pin_vsync = 25;  c.pin_href = 23;  c.pin_pclk = 22;
  c.xclk_freq_hz = 20000000;
  c.ledc_channel = LEDC_CHANNEL_0;
  c.ledc_timer = LEDC_TIMER_0;
  c.pixel_format = format;
  c.frame_size = FRAMESIZE_VGA;                // 640 x 480, needed to see the bit
  c.jpeg_quality = 15;                         // smaller number = better picture
  c.fb_count = psramFound() ? 2 : 1;
  c.fb_location = psramFound() ? CAMERA_FB_IN_PSRAM : CAMERA_FB_IN_DRAM;
  c.grab_mode = CAMERA_GRAB_LATEST;            // always the newest picture
  if (esp_camera_init(&c) == ESP_OK) return true;
  esp_camera_deinit();
  return false;
}

// A picture is too big for one packet, so it goes in pieces.
// Each piece starts with: picture number, piece number, number of pieces.
void sendPicture(const uint8_t *data, size_t len) {
  static uint8_t number = 0;
  const size_t PIECE = 1400;
  uint8_t pieces = (len + PIECE - 1) / PIECE;
  number++;
  for (uint8_t i = 0; i < pieces; i++) {
    size_t n = min(PIECE, len - i * PIECE);
    uint8_t head[3] = {number, i, pieces};
    udp.beginPacket(LAPTOP_IP, PORT);
    udp.write(head, 3);
    udp.write(data + i * PIECE, n);
    udp.endPacket();
    delay(1);                                  // let Wi-Fi keep up
  }
}

void setup() {
  Serial.begin(115200);
  delay(500);
  if (!startCamera(PIXFORMAT_JPEG)) {
    cameraMakesJpeg = false;
    if (!startCamera(PIXFORMAT_RGB565)) {
      Serial.println("CAMERA FAILED. Check the ribbon cable and power.");
      while (true) delay(1000);
    }
  }
  Serial.println(cameraMakesJpeg ? "Camera OK (makes JPEG itself)" : "Camera OK (ESP32 converts to JPEG)");

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_NAME, WIFI_PASSWORD);
  while (WiFi.status() != WL_CONNECTED) { delay(500); Serial.print("."); }
  WiFi.setSleep(false);
  Serial.println("\nWi-Fi connected, sending pictures");
}

void loop() {
  camera_fb_t *frame = esp_camera_fb_get();
  if (!frame) { delay(10); return; }
  if (cameraMakesJpeg) {
    sendPicture(frame->buf, frame->len);
  } else {
    uint8_t *jpg = NULL;
    size_t len = 0;
    if (frame2jpg(frame, 40, &jpg, &len)) {    // 40: lower quality, faster
      sendPicture(jpg, len);
      free(jpg);
    }
  }
  esp_camera_fb_return(frame);
}
