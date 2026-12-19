// ESP32-CAM (AI Thinker) : the Wi-Fi HUB of the Drill Twin, and the sender of the drill bit pictures.
//
//   This camera makes its own Wi-Fi network (default name DrillCAM). The Glyph C6 and the laptop both join it.
//   Nothing else (router, hotspot) is needed. The laptop has no internet while it is on this network.
//
//        Glyph C6  ---+
//                     +--- Wi-Fi "DrillCAM" made by this camera ---> laptop (hub.py)
//        ESP32-CAM ---+
//
//
// ARDUINO IDE SETTINGS
//   Board: "AI Thinker ESP32-CAM"      Port: the camera's COM port      Upload speed: 115200
//   To upload with an ESP32-CAM-MB base board: just press Upload. If it says "Connecting....", hold BOOT, tap RST.
//   To upload with an FTDI adapter: connect IO0 to GND, press RST, upload, then remove the wire and press RST.
//
#include "esp_camera.h"
#include "img_converters.h"
#include <WiFi.h>
#include <WiFiUdp.h>

// THE NETWORK
const bool  OWN_NETWORK   = true;                // true: this camera makes the Wi-Fi.  false: it joins an existing Wi-Fi.
const char *NET_NAME      = "DrillCAM";          // name of the network (made by the camera, or the one to join)
const char *NET_PASSWORD  = "drillcam123";       // at least 8 characters. Change it to your own, and use the same in the C6 sketch.
const char *SEND_TO       = "192.168.4.255";     // used only until hub.py announces the laptop (it does so every second).
                                                 // Then the pictures go straight to the laptop, which is much faster.
                                                 // On the camera's own network leave this. On a router use the laptop's ipconfig address.
const int   LAPTOP_PORT   = 5006;                // hub.py listens for pictures here. Do not change.

// TUNING (change only if needed)
const framesize_t PICTURE_SIZE = FRAMESIZE_VGA;  // 640 x 480. Needed to see the tip of a small bit.
const int  JPEG_QUALITY  = 15;                   // 10 = best picture, 63 = smallest. Try 20 if you see FB-OVF or lag.
const int  XCLK_MHZ      = 10;                   // camera clock. 10 is gentle; 20 is faster but can overflow the buffer.
const int  FRAME_GAP_MS  = 120;                  // at most about 8 pictures a second. Raise it if the live picture lags.

WiFiUDP udp;
WiFiUDP helloUdp;                                // listens for the laptop's "here I am" message from hub.py
IPAddress laptopIp;                              // the laptop's real address, learned from that message
bool laptopKnown = false;
const int HELLO_PORT = 5008;
bool cameraMakesJpeg = true;
uint32_t sentPictures = 0, lastReport = 0, lastSend = 0;

bool startCamera(pixformat_t format) {
  camera_config_t c = {};                         // pin numbers of the AI Thinker board
  c.pin_pwdn = 32;  c.pin_reset = -1;  c.pin_xclk = 0;
  c.pin_sccb_sda = 26;  c.pin_sccb_scl = 27;
  c.pin_d7 = 35;  c.pin_d6 = 34;  c.pin_d5 = 39;  c.pin_d4 = 36;
  c.pin_d3 = 21;  c.pin_d2 = 19;  c.pin_d1 = 18;  c.pin_d0 = 5;
  c.pin_vsync = 25;  c.pin_href = 23;  c.pin_pclk = 22;
  c.xclk_freq_hz = XCLK_MHZ * 1000000;
  c.ledc_channel = LEDC_CHANNEL_0;
  c.ledc_timer = LEDC_TIMER_0;
  c.pixel_format = format;
  c.frame_size = PICTURE_SIZE;
  c.jpeg_quality = JPEG_QUALITY;
  c.fb_count = psramFound() ? 2 : 1;
  c.fb_location = psramFound() ? CAMERA_FB_IN_PSRAM : CAMERA_FB_IN_DRAM;
  c.grab_mode = CAMERA_GRAB_LATEST;               // always the newest picture
  if (esp_camera_init(&c) == ESP_OK) return true;
  esp_camera_deinit();
  return false;
}

// A picture is too big for one packet, so it goes in pieces. Each piece starts with 3 bytes:
// picture number, piece number, number of pieces. (hub.py puts them back together.)
void sendPicture(const uint8_t *data, size_t len) {
  static uint8_t number = 0;
  const size_t PIECE = 1400;
  size_t count = (len + PIECE - 1) / PIECE;
  if (count > 255) return;                        // far too big: skip this picture
  number++;
  for (size_t i = 0; i < count; i++) {
    size_t n = min(PIECE, len - i * PIECE);
    uint8_t head[3] = {number, (uint8_t)i, (uint8_t)count};
    if (laptopKnown) udp.beginPacket(laptopIp, LAPTOP_PORT);   // straight to the laptop: fast
    else             udp.beginPacket(SEND_TO, LAPTOP_PORT);    // before it is found: broadcast (slow)
    udp.write(head, 3);
    udp.write(data + i * PIECE, n);
    udp.endPacket();
    delay(1);                                     // let Wi-Fi keep up
  }
  sentPictures++;
}

// hub.py sends the two letters "DT" every second. Whoever sent it is the laptop: remember its address.
void checkHello() {
  while (helloUdp.parsePacket() > 0) {
    char b[3] = {0, 0, 0};
    helloUdp.read(b, 2);
    if (b[0] == 'D' && b[1] == 'T' && (!laptopKnown || laptopIp != helloUdp.remoteIP())) {
      laptopIp = helloUdp.remoteIP();
      laptopKnown = true;
      Serial.print("Laptop found at ");
      Serial.println(laptopIp);
    }
  }
}

void startNetwork() {
  if (OWN_NETWORK) {
    WiFi.mode(WIFI_AP);
    WiFi.softAPConfig(IPAddress(192, 168, 4, 1), IPAddress(192, 168, 4, 1), IPAddress(255, 255, 255, 0));
    WiFi.softAP(NET_NAME, NET_PASSWORD, 1, 0, 4);        // channel 1, visible, up to 4 devices
    WiFi.setSleep(false);
    Serial.printf("Wi-Fi network \"%s\" is on. Camera address %s. Join it with the C6 and the laptop.\n",
                  NET_NAME, WiFi.softAPIP().toString().c_str());
    return;
  }
  WiFi.mode(WIFI_STA);
  WiFi.begin(NET_NAME, NET_PASSWORD);
  Serial.print("Connecting to Wi-Fi");
  uint32_t t0 = millis();
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
    if (millis() - t0 > 20000) { Serial.println("\nStill trying. Check the name and password."); t0 = millis(); }
  }
  WiFi.setSleep(false);                           // sleeping Wi-Fi makes pictures arrive in bursts
  Serial.printf("\nWi-Fi connected. Camera address %s\n", WiFi.localIP().toString().c_str());
}

void setup() {
  Serial.begin(115200);
  delay(500);
  if (!startCamera(PIXFORMAT_JPEG)) {
    cameraMakesJpeg = false;
    if (!startCamera(PIXFORMAT_RGB565)) {
      Serial.println("CAMERA FAILED. Check the ribbon cable (blue side towards the board) and use a good 5 V supply.");
      while (true) delay(1000);
    }
  }
  Serial.println(cameraMakesJpeg ? "Camera OK (makes JPEG itself)" : "Camera OK (ESP32 converts to JPEG)");
  startNetwork();
  helloUdp.begin(HELLO_PORT);
  Serial.printf("Sending pictures to %s port %d until the laptop is found\n", SEND_TO, LAPTOP_PORT);
}

void loop() {
  if (!OWN_NETWORK && WiFi.status() != WL_CONNECTED) startNetwork();

  checkHello();
  camera_fb_t *frame = esp_camera_fb_get();       // always fetch, so the buffer never backs up
  if (!frame) { delay(10); return; }
  if (millis() - lastSend >= FRAME_GAP_MS) {
    lastSend = millis();
    if (cameraMakesJpeg) {
      sendPicture(frame->buf, frame->len);
    } else {
      uint8_t *jpg = NULL;
      size_t len = 0;
      if (frame2jpg(frame, 40, &jpg, &len)) { sendPicture(jpg, len); free(jpg); }
    }
  }
  esp_camera_fb_return(frame);

  if (millis() - lastReport >= 5000) {            // one line every 5 s: pictures per second
    Serial.printf("%.1f pictures/s sent", sentPictures * 1000.0 / (millis() - lastReport));
    if (OWN_NETWORK) Serial.printf(" | devices on the network: %d (the C6 and the laptop make 2)", WiFi.softAPgetStationNum());
    Serial.print(laptopKnown ? " | laptop found" : " | laptop NOT found yet (is hub.py running?)");
    Serial.println();
    sentPictures = 0;
    lastReport = millis();
  }
}
