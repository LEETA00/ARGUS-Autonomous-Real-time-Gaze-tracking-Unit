// ARGUS - ESP32 pan/tilt controller
// Joins WiFi, listens for UDP packets "ex,ey\n" from the laptop (face error, -1..+1, 0 = centred)
// and steers two servos so the face moves toward the centre of the camera image.
//
// Library needed (Arduino IDE > Library Manager): "ESP32Servo"
// Board: ESP32 Dev Module

#include <WiFi.h>
#include <WiFiUdp.h>
#include <ESP32Servo.h>

// ---------- EDIT THESE ----------
const char* ssid     = "YOUR_WIFI_NAME";
const char* password = "YOUR_WIFI_PASSWORD";
// --------------------------------

#define PAN_PIN   18
#define TILT_PIN  19

// ---------- TUNING ----------
const int   PAN_DIR   = -1;     // flip to 1 if the camera turns AWAY from your face (left/right)
const int   TILT_DIR  = 1;      // flip to -1 if it tilts the wrong way (up/down)
const float KP_PAN    = 3.0;    // degrees per update at full error (lower = calmer)
const float KP_TILT   = 3.0;
const float MAX_STEP  = 3.0;    // max degrees moved per update
const float DEADZONE  = 0.08;   // ignore errors smaller than this
const float PAN_MIN   = 10,  PAN_MAX  = 170;
const float TILT_MIN  = 50,  TILT_MAX = 130;
const float PAN_HOME  = 90,  TILT_HOME = 90;
// ----------------------------

const uint16_t UDP_PORT = 4210;   // must match ESP32_UDP_PORT in face_tracker.py

Servo panServo;
Servo tiltServo;
WiFiUDP udp;

float pan = PAN_HOME, tilt = TILT_HOME;

float limitStep(float v) {
  return constrain(v, -MAX_STEP, MAX_STEP);
}

void setup() {
  Serial.begin(115200);

  ESP32PWM::allocateTimer(0);
  ESP32PWM::allocateTimer(1);
  ESP32PWM::allocateTimer(2);
  ESP32PWM::allocateTimer(3);

  panServo.setPeriodHertz(50);
  tiltServo.setPeriodHertz(50);
  panServo.attach(PAN_PIN, 500, 2400);
  tiltServo.attach(TILT_PIN, 500, 2400);

  panServo.write(pan);
  tiltServo.write(tilt);

  WiFi.begin(ssid, password);
  WiFi.setSleep(false);               // lower latency
  Serial.print("Connecting to WiFi");
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.println();
  Serial.print("WiFi connected. IP: ");
  Serial.println(WiFi.localIP());     // <- put this IP in ESP32_IP in face_tracker.py

  udp.begin(UDP_PORT);
  Serial.printf("UDP listening on port %u\n", UDP_PORT);
  Serial.println("Ready. Waiting for face tracking data...");
}

void loop() {
  int packetSize = udp.parsePacket();
  if (packetSize) {
    char buf[32];
    int len = udp.read(buf, sizeof(buf) - 1);
    if (len > 0) {
      buf[len] = 0;

      char* end;
      float ex = strtof(buf, &end);
      if (*end == ',') {
        float ey = strtof(end + 1, nullptr);

        if (fabsf(ex) > DEADZONE)
          pan  = constrain(pan  + PAN_DIR  * limitStep(KP_PAN  * ex), PAN_MIN, PAN_MAX);
        if (fabsf(ey) > DEADZONE)
          tilt = constrain(tilt + TILT_DIR * limitStep(KP_TILT * ey), TILT_MIN, TILT_MAX);

        panServo.write(pan);
        tiltServo.write(tilt);

        Serial.printf("ex=%.3f ey=%.3f -> pan=%.1f tilt=%.1f\n", ex, ey, pan, tilt);
      }
    }
  }
}
