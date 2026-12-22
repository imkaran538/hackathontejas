/*
  Crop Health node: ESP32-CAM (AI-Thinker)

  - Sends FIXED sensor values to the dashboard: 28.6 C, 82 % humidity, 75 % soil moisture
  - Takes a photo when you click "Request camera photo" on the dashboard, and uploads it

  Arduino IDE setup
    Board    : "AI Thinker ESP32-CAM"   (PSRAM: Enabled)
    Flashing : connect GPIO0 to GND while uploading, remove it and press RESET to run
    No extra libraries needed.

  Server: run server.py on your PC, put the PC's LAN IP below, allow port 8000 in the firewall.
*/
#include "esp_camera.h"
#include <WiFi.h>
#include <HTTPClient.h>

// ------------------------------------------------------------ CONFIGURATION
const char* WIFI_SSID = "Karan's Galaxy A16";
const char* WIFI_PASS = "karan.net18";
const char* SERVER    = "http://10.227.104.176:8000";  // PC running server.py (no trailing slash)
const char* API_KEY   = "";                           // same as API_KEY on the server, or leave ""

// ------------------------------------------------------------ FIXED SENSOR VALUES
const float TEMPERATURE_C     = 28.6;
const float HUMIDITY_PCT      = 82.0;
const float SOIL_MOISTURE_PCT = 75.0;

// ------------------------------------------------------------ CAMERA (AI-Thinker pins)
#define PWDN_GPIO_NUM     32
#define RESET_GPIO_NUM    -1
#define XCLK_GPIO_NUM      0
#define SIOD_GPIO_NUM     26
#define SIOC_GPIO_NUM     27
#define Y9_GPIO_NUM       35
#define Y8_GPIO_NUM       34
#define Y7_GPIO_NUM       39
#define Y6_GPIO_NUM       36
#define Y5_GPIO_NUM       21
#define Y4_GPIO_NUM       19
#define Y3_GPIO_NUM       18
#define Y2_GPIO_NUM        5
#define VSYNC_GPIO_NUM    25
#define HREF_GPIO_NUM     23
#define PCLK_GPIO_NUM     22

const unsigned long SENSOR_INTERVAL_MS = 10000;  // resend the values every 10 s so the dashboard shows "live"
const unsigned long POLL_INTERVAL_MS   = 2000;   // ask the server "capture now?" every 2 s

unsigned long lastSensorPost = 0;
unsigned long lastPoll = 0;
bool cameraReady = false;

// ------------------------------------------------------------ Wi-Fi
bool connectWiFi(uint32_t timeoutMs) {
  if (WiFi.status() == WL_CONNECTED) return true;
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  uint32_t t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < timeoutMs) {
    delay(250);
    Serial.print(".");
  }
  if (WiFi.status() == WL_CONNECTED) {
    Serial.print("\nWi-Fi connected, IP ");
    Serial.println(WiFi.localIP());
    return true;
  }
  Serial.println("\nWi-Fi connect failed");
  return false;
}

void addKey(HTTPClient &http) {
  if (API_KEY[0] != '\0') http.addHeader("X-Key", API_KEY);
}

// ------------------------------------------------------------ Camera
void setupCamera() {
  camera_config_t config = {};
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer = LEDC_TIMER_0;
  config.pin_d0 = Y2_GPIO_NUM;
  config.pin_d1 = Y3_GPIO_NUM;
  config.pin_d2 = Y4_GPIO_NUM;
  config.pin_d3 = Y5_GPIO_NUM;
  config.pin_d4 = Y6_GPIO_NUM;
  config.pin_d5 = Y7_GPIO_NUM;
  config.pin_d6 = Y8_GPIO_NUM;
  config.pin_d7 = Y9_GPIO_NUM;
  config.pin_xclk = XCLK_GPIO_NUM;
  config.pin_pclk = PCLK_GPIO_NUM;
  config.pin_vsync = VSYNC_GPIO_NUM;
  config.pin_href = HREF_GPIO_NUM;
  config.pin_sccb_sda = SIOD_GPIO_NUM;
  config.pin_sccb_scl = SIOC_GPIO_NUM;
  config.pin_pwdn = PWDN_GPIO_NUM;
  config.pin_reset = RESET_GPIO_NUM;
  config.xclk_freq_hz = 20000000;
  config.pixel_format = PIXFORMAT_JPEG;

  if (psramFound()) {
    config.frame_size = FRAMESIZE_VGA;
    config.jpeg_quality = 10;
    config.fb_count = 2;
    config.fb_location = CAMERA_FB_IN_PSRAM;
    config.grab_mode = CAMERA_GRAB_LATEST;   // always the newest frame
  } else {
    config.frame_size = FRAMESIZE_CIF;
    config.jpeg_quality = 12;
    config.fb_count = 1;
    config.fb_location = CAMERA_FB_IN_DRAM;
    config.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
  }

  esp_err_t err = esp_camera_init(&config);
  if (err != ESP_OK) {
    Serial.printf("Camera init failed 0x%x (check the ribbon cable and use a solid 5 V supply)\n", err);
    cameraReady = false;
    return;
  }
  cameraReady = true;
  Serial.println("Camera ready");

  // If the picture is upside down or mirrored, uncomment:
  // sensor_t *s = esp_camera_sensor_get();
  // s->set_vflip(s, 1);
  // s->set_hmirror(s, 1);
}

bool captureAndUpload() {
  if (!cameraReady) return false;

  // Discard the first frames: right after idle they are stale or badly exposed.
  for (int i = 0; i < 2; i++) {
    camera_fb_t *d = esp_camera_fb_get();
    if (d) esp_camera_fb_return(d);
    delay(100);
  }
  camera_fb_t *fb = esp_camera_fb_get();
  if (!fb) {
    Serial.println("Camera capture failed");
    return false;
  }

  bool ok = false;
  if (WiFi.status() == WL_CONNECTED) {
    HTTPClient http;
    http.setConnectTimeout(5000);
    http.setTimeout(20000);                   // the server runs the leaf model before answering
    http.begin(String(SERVER) + "/api/cam/upload");
    http.addHeader("Content-Type", "image/jpeg");
    addKey(http);
    int code = http.POST(fb->buf, fb->len);
    if (code == 200) {
      Serial.printf("Photo uploaded (%u bytes)\n", (unsigned)fb->len);
      ok = true;
    } else {
      Serial.printf("Photo upload failed: %d\n", code);
    }
    http.end();
  }
  esp_camera_fb_return(fb);
  return ok;
}

// Asks the server if the dashboard button was clicked. Each poll also shows the camera as "online" on the dashboard.
void pollServerForCapture() {
  if (!cameraReady || WiFi.status() != WL_CONNECTED) return;

  bool want = false;
  HTTPClient http;
  http.setConnectTimeout(3000);
  http.setTimeout(4000);
  http.begin(String(SERVER) + "/api/cam/poll");
  addKey(http);
  int code = http.GET();
  if (code == 200) {
    String payload = http.getString();
    payload.replace(" ", "");
    payload.replace("\n", "");
    payload.replace("\r", "");
    want = payload.indexOf("\"capture\":true") >= 0;
  } else if (code == 401) {
    Serial.println("Poll rejected (401): API_KEY does not match the server");
  } else if (code < 0) {
    Serial.printf("Poll failed: %s\n", HTTPClient::errorToString(code).c_str());
  }
  http.end();

  if (want) {
    Serial.println("Dashboard requested a photo");
    captureAndUpload();
  }
}

// ------------------------------------------------------------ Fixed sensor values
void sendSensors() {
  if (WiFi.status() != WL_CONNECTED) return;

  char body[128];
  snprintf(body, sizeof(body),
           "{\"temperature_c\":%.1f,\"humidity_pct\":%.1f,\"soil_moisture_pct\":%.1f}",
           TEMPERATURE_C, HUMIDITY_PCT, SOIL_MOISTURE_PCT);

  HTTPClient http;
  http.setConnectTimeout(5000);
  http.setTimeout(8000);
  http.begin(String(SERVER) + "/api/sensors");
  http.addHeader("Content-Type", "application/json");
  addKey(http);
  int code = http.POST(String(body));
  if (code == 200) Serial.println("Sensor values sent");
  else Serial.printf("Sensor post failed: %d\n", code);
  http.end();
}

// ------------------------------------------------------------ Arduino entry points
void setup() {
  Serial.begin(115200);
  Serial.println();
  WiFi.persistent(false);
  WiFi.setAutoReconnect(true);
  setupCamera();
  connectWiFi(20000);
  sendSensors();
  lastSensorPost = millis();
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) {            // recover from router reboots / weak signal
    static unsigned long lastTry = 0;
    if (millis() - lastTry > 10000) {
      lastTry = millis();
      connectWiFi(10000);
    }
  }

  if (millis() - lastSensorPost >= SENSOR_INTERVAL_MS) {
    lastSensorPost = millis();
    sendSensors();
  }

  if (millis() - lastPoll >= POLL_INTERVAL_MS) {
    lastPoll = millis();
    pollServerForCapture();
  }

  delay(20);
}
