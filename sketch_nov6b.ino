#include <WiFiS3.h>
#include <WiFiSSLClient.h>
#include "ArduinoGraphics.h"
#include "Arduino_LED_Matrix.h"

ArduinoLEDMatrix matrix;

const char* ssid = "ASHISH";
const char* password = "12345678";
const char* host = "iot-hackathon-2977c-default-rtdb.firebaseio.com";

String path_valve   = "/farm_data/valve_control_simple/V001.json";
String path_sensors = "/farm_data/moisture_readings.json";

WiFiSSLClient client;
int status = WL_IDLE_STATUS;

// -----------------------------------------------------------------------------
// Sensor setup
// -----------------------------------------------------------------------------
#define NUM_SENSORS 25
int soilMoisture[NUM_SENSORS];
char jsonPayload[600];
char requestBuffer[1024];

// -----------------------------------------------------------------------------
// Timing
// -----------------------------------------------------------------------------
unsigned long lastValveFetch   = 0;
unsigned long lastSensorUpload = 0;
const unsigned long FETCH_INTERVAL  = 10000;   // 10 s
const unsigned long UPLOAD_INTERVAL = 30000;   // 30 s

// -----------------------------------------------------------------------------
// Display helper
// -----------------------------------------------------------------------------
String text = "Booting...";

void displayText(const char* message) {
  matrix.beginDraw();
  matrix.stroke(0xFFFFFFFF);
  matrix.textScrollSpeed(50);  // same as your original speed
  matrix.textFont(Font_5x7);
  matrix.beginText(0, 1, 0xFFFFFF);
  matrix.println(message);
  matrix.endText(SCROLL_LEFT);
  matrix.endDraw();
}

// -----------------------------------------------------------------------------
// WiFi + setup
// -----------------------------------------------------------------------------
void setup() {
  Serial.begin(115200);
  while (!Serial);

  matrix.begin();

  // Display initial static text (your original intro)
  matrix.beginDraw();
  matrix.stroke(0xFFFFFFFF);
  const char intro[] = "UNO r4";
  matrix.textFont(Font_4x6);
  matrix.beginText(0, 1, 0xFFFFFF);
  matrix.println(intro);
  matrix.endText();
  matrix.endDraw();

  delay(2000);

  // WiFi connect
  while (status != WL_CONNECTED) {
    Serial.print("Connecting to WiFi: ");
    Serial.println(ssid);
    status = WiFi.begin(ssid, password);
    delay(5000);
  }
  Serial.println("WiFi connected!");
  Serial.print("IP: ");
  Serial.println(WiFi.localIP());

  displayText("ONLINE");

  // Initialize simulated moisture readings
  for (int i = 0; i < NUM_SENSORS; i++) soilMoisture[i] = random(300, 800);
}

// -----------------------------------------------------------------------------
// Fetch Valve Value (GET)
// -----------------------------------------------------------------------------
void fetchValveValue() {
  if (!client.connect(host, 443)) {
    Serial.println("[Valve] Connection failed");
    displayText("ERR");
    return;
  }

  client.print("GET ");
  client.print(path_valve);
  client.println(" HTTP/1.1");
  client.print("Host: ");
  client.println(host);
  client.println("Connection: close");
  client.println();

  String response = "";
  while (client.connected() || client.available()) {
    if (client.available()) response += (char)client.read();
  }
  client.stop();

  int idx = response.lastIndexOf('\n');
  if (idx == -1) return;
  String value = response.substring(idx);
  value.trim();
  int valveState = value.toInt();

  Serial.print("[Valve] Value: ");
  Serial.println(value);

  if (valveState == 1) {
    displayText("    ON    ");
    Serial.println("Valve ON");
  } else if (valveState == 0) {
    displayText("    OFF   ");
    Serial.println("Valve OFF");
  } else {
    displayText("    ERR   ");
    Serial.println("Invalid valve value");
  }
}

// -----------------------------------------------------------------------------
// Send 25 Sensor Values (PUT)
// -----------------------------------------------------------------------------
void sendSensors() {
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("[Sensors] WiFi disconnected");
    return;
  }

  Serial.print("[Sensors] Building JSON... ");

  // Simulate slight variations
  for (int i = 0; i < NUM_SENSORS; i++) {
    soilMoisture[i] = constrain(soilMoisture[i] + random(-10, 11), 300, 800);
  }

  // Build JSON string
  char* pos = jsonPayload;
  int rem = sizeof(jsonPayload);
  int n = snprintf(pos, rem, "{\"timestamp\":%lu", millis());
  pos += n; rem -= n;

  for (int i = 0; i < NUM_SENSORS && rem > 0; i++) {
    n = snprintf(pos, rem, ",\"S%02d\":%d", i + 1, soilMoisture[i]);
    pos += n; rem -= n;
  }
  snprintf(pos, rem, "}");
  int jsonLen = strlen(jsonPayload);

  // Open connection
  if (!client.connect(host, 443)) {
    Serial.println("[Sensors] Connect FAIL");
    return;
  }

  // Build HTTP PUT request
  int len = snprintf(requestBuffer, sizeof(requestBuffer),
    "PUT %s HTTP/1.1\r\n"
    "Host: %s\r\n"
    "Content-Type: application/json\r\n"
    "Content-Length: %d\r\n"
    "Connection: close\r\n\r\n"
    "%s",
    path_sensors.c_str(), host, jsonLen, jsonPayload);

  client.write((uint8_t*)requestBuffer, len);
  delay(1000);

  if (client.find("200 OK") || client.find("204 No Content")) {
    Serial.println("[Sensors] Upload OK");
  } else {
    Serial.println("[Sensors] Upload FAIL");
  }
  client.stop();
}

// -----------------------------------------------------------------------------
// Main Loop
// -----------------------------------------------------------------------------
void loop() {
  unsigned long now = millis();

  // Fetch valve every 10 s
  if (now - lastValveFetch >= FETCH_INTERVAL) {
    lastValveFetch = now;
    fetchValveValue();
  }

  // Upload sensors every 30 s
  if (now - lastSensorUpload >= UPLOAD_INTERVAL) {
    lastSensorUpload = now;
    sendSensors();
  }

  delay(100);
}
