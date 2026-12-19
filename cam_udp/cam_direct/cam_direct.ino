// ESP32-CAM (AI Thinker): makes its OWN Wi-Fi network.
// The laptop joins this network directly (no router or phone hotspot needed)
// and receives live pictures by UDP. View them with cam_view.py
//
// Steps:
//   1. Change AP_NAME and AP_PASSWORD below (password: at least 8 characters).
//   2. Upload (IO0 to GND, press RST, then upload; remove IO0 and press RST).
//   3. On the laptop, join the Wi-Fi network named AP_NAME.
//   4. Run: python cam_view.py
#include "esp_camera.h"
#include "img_converters.h"
#include <WiFi.h>
#include <WiFiUdp.h>

const char *AP_NAME = "DRILLCAM";          // the Wi-Fi name you will see on the laptop
const char *AP_PASSWORD = "drillcam123";   // at least 8 characters
const int PORT = 5006;

// The camera is always 192.168.4.1. The first device that joins gets 192.168.4.2,
// so the laptop is normally 192.168.4.2. Check with ipconfig on the laptop
// (the adapter for DRILLCAM) and change this if it shows a different address.
// (Sending to one address is much faster than broadcasting.)
IPAddress TARGET(192, 168, 4, 2);

WiFiUDP udp;
bool cameraMakesJpeg = true;

bool startCamera(pixformat_t format) {
  camera_config_t c = {};                      // pin numbers of the AI Thinker board
  c.pin_pwdn = 32;  c.pin_reset = -1;  c.pin_xclk = 0;
  c.pin_sccb_sda = 26;  c.pin_sccb_scl = 27;
  c.pin_d7 = 35;  c.pin_d6 = 34;  c.pin_d5 = 39;  c.pin_d4 = 36;
  c.pin_d3 = 21;  c.pin_d2 = 19;  c.pin_d1 = 18;  c.pin_d0 = 5;
  c.pin_vsync = 25;  c.pin_href = 23;  c.pin_pclk = 22;
  c.xclk_freq_hz = 10000000;                   // slower camera clock: fewer FB-OVF errors
  c.ledc_channel = LEDC_CHANNEL_0;
  c.ledc_timer = LEDC_TIMER_0;
  c.pixel_format = format;
  c.frame_size = FRAMESIZE_VGA;                // 640 x 480, needed to see the bit
  c.jpeg_quality = 20;                         // smaller number = better picture, bigger file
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
    udp.beginPacket(TARGET, PORT);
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

  WiFi.mode(WIFI_AP);
  WiFi.softAP(AP_NAME, AP_PASSWORD, 1, 0, 2);  // channel 1, visible, at most 2 devices
  WiFi.setSleep(false);
  Serial.print("Wi-Fi network started: ");
  Serial.println(AP_NAME);
  Serial.print("Camera address: ");
  Serial.println(WiFi.softAPIP());             // normally 192.168.4.1
  Serial.println("Join this network on the laptop, then run cam_view.py");
  Serial.println("Laptop is expected at 192.168.4.2 (check with ipconfig)");
}

void loop() {
  camera_fb_t *frame = esp_camera_fb_get();    // always read, so the buffers never fill up
  if (!frame) { delay(10); return; }
  if (WiFi.softAPgetStationNum() == 0) {       // nobody connected yet: throw the picture away
    esp_camera_fb_return(frame);
    delay(50);
    return;
  }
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
