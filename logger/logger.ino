// Drill data logger, ESP32-C3. Arduino-ESP32 core 3.x, "USB CDC On Boot: Enabled".
// Wiring:
//   INMP441  SCK->GPIO4  WS->GPIO5  SD->GPIO6  L/R->GND  VDD->3V3
//   MPU6050  SDA->GPIO1  SCL->GPIO3  VCC->3V3
//   ACS712   VCC->5V, OUT->10k->GPIO0, GPIO0->20k->GND  (never connect OUT directly)
//   Hall     OUT->GPIO10 (open-collector; output must not be pulled above 3V3)
#include <ESP_I2S.h>
#include <Wire.h>

const int PIN_SCK = 4, PIN_WS = 5, PIN_SD = 6, PIN_SDA = 1, PIN_SCL = 3;
const int PIN_CUR = 0, PIN_HALL = 10;
const uint8_t MPU = 0x68;

I2SClass i2s;

volatile uint32_t pulses = 0;
void IRAM_ATTR onHall() { pulses = pulses + 1; }

// Current: 1 kHz, single-producer single-consumer ring buffer
const int CUR_N = 512;
volatile uint16_t curBuf[CUR_N];
volatile int curHead = 0;
int curTail = 0;
void currentTask(void *) {
  TickType_t t = xTaskGetTickCount();
  for (;;) {
    curBuf[curHead] = analogReadMilliVolts(PIN_CUR);
    curHead = (curHead + 1) % CUR_N;
    vTaskDelayUntil(&t, pdMS_TO_TICKS(1));
  }
}

void mpuWrite(uint8_t reg, uint8_t val) {
  Wire.beginTransmission(MPU); Wire.write(reg); Wire.write(val); Wire.endTransmission();
}
void mpuRead(uint8_t reg, uint8_t *dst, int n) {
  Wire.beginTransmission(MPU); Wire.write(reg); Wire.endTransmission(false);
  Wire.requestFrom((int)MPU, n);
  for (int i = 0; i < n; i++) dst[i] = Wire.read();
}
void fifoReset() { mpuWrite(0x6A, 0x04); mpuWrite(0x6A, 0x40); }

// Frame: A5 5A | type | len(u16) | millis(u32) | payload
void sendFrame(char type, const void *data, uint16_t len) {
  uint8_t h[9] = {0xA5, 0x5A, (uint8_t)type};
  uint32_t ms = millis();
  memcpy(h + 3, &len, 2);
  memcpy(h + 5, &ms, 4);
  Serial.write(h, 9);
  Serial.write((const uint8_t *)data, len);
}

void setup() {
  Serial.setTxBufferSize(8192);
  Serial.begin(921600);

  i2s.setPins(PIN_SCK, PIN_WS, -1, PIN_SD);
  if (!i2s.begin(I2S_MODE_STD, 16000, I2S_DATA_BIT_WIDTH_32BIT,
                 I2S_SLOT_MODE_MONO, I2S_STD_SLOT_LEFT)) {
    while (true) { Serial.println("I2S init failed"); delay(1000); }
  }

  Wire.begin(PIN_SDA, PIN_SCL, 400000);
  mpuWrite(0x6B, 0x01);  // wake
  mpuWrite(0x1A, 0x00);  // widest accel bandwidth
  mpuWrite(0x19, 0x07);  // 1 kHz sample rate
  mpuWrite(0x1C, 0x10);  // +/-8 g
  mpuWrite(0x23, 0x08);  // accel into FIFO
  fifoReset();

  pinMode(PIN_HALL, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(PIN_HALL), onHall, FALLING);
  xTaskCreate(currentTask, "cur", 2048, NULL, 5, NULL);
}

void loop() {
  // Audio: 256 samples = 16 ms
  static int32_t raw[256];
  static int16_t audio[256];
  size_t got = i2s.readBytes((char *)raw, sizeof(raw)) / 4;
  for (size_t i = 0; i < got; i++) audio[i] = constrain(raw[i] >> 14, -32768, 32767);
  sendFrame('A', audio, got * 2);

  // Acceleration: drain the FIFO (big-endian x,y,z)
  uint8_t c[2];
  mpuRead(0x72, c, 2);
  int count = (c[0] << 8) | c[1];
  if (count >= 1020) { fifoReset(); count = 0; }
  count -= count % 6;
  while (count > 0) {
    uint8_t b[60];
    int n = min(count, 60);
    mpuRead(0x74, b, n);
    sendFrame('V', b, n);
    count -= n;
  }

  // Current in millivolts at the pin
  static uint16_t cur[CUR_N];
  int m = 0, head = curHead;
  while (curTail != head) { cur[m++] = curBuf[curTail]; curTail = (curTail + 1) % CUR_N; }
  sendFrame('C', cur, m * 2);

  uint32_t p = pulses;
  sendFrame('R', &p, 4);
}
