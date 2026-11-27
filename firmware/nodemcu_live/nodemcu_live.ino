#include <ESP8266WiFi.h>
#include <ESP8266WebServer.h>

const char* WIFI_NAME = "YOUR_WIFI_NAME";          // fill in locally, don't commit
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
ESP8266WebServer server(80);
const unsigned int CAPACITY = 128;  // about 3.2 s of scans at 40 Hz
String rows[CAPACITY], incoming, session;
unsigned int head = 0, count = 0, generation = 0;
bool overflow = false, haveSequence = false;
unsigned long previousSequence = 0;
unsigned long previousStamp = 0;

// checks a 14-field Uno line: integer fields, ordered timestamps, parseable readings
bool validRow(const String& line, unsigned long& seq, unsigned long& stamp) {
  char buffer[256];
  line.toCharArray(buffer, sizeof(buffer));
  char* part = buffer;
  unsigned long lastTime = 0;
  for (int field = 0; field < 14; field++) {
    char* comma = strchr(part, ',');
    if ((field < 13 && !comma) || (field == 13 && comma) || !*part) return false;
    if (comma) *comma = '\0';
    if (!*part) return false;
    char* end;
    if (field == 4 || field == 7 || field == 10 || field == 13) {
      strtod(part, &end);  // inf/nan are kept so the laptop can show them as gaps
    } else {
      for (char* c=part; *c; c++) if (!isDigit(*c)) return false;
      unsigned long value = strtoul(part, &end, 10);
      if (field == 0) seq = value;
      else {
        if (field == 1) stamp = value;
        else if (value < lastTime || value-stamp > 1000) return false;
        lastTime = value;
      }
    }
    if (end == part || *end) return false;
    if (comma) part = comma + 1;
  }
  return true;
}

void setup() {
  Serial.setRxBufferSize(8192);
  Serial.begin(115200);
  delay(500);
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_NAME, WIFI_PASSWORD);
  session = String(ESP.getChipId(), HEX) + "-" + String(ESP.getCycleCount(), HEX);
  incoming.reserve(256);
  Serial.println("Glove receiver starting; RX is D7.");
  Serial.flush();
  Serial.swap();  // RX moves to D7 (GPIO13); leave D8 unconnected
  server.on("/", []() {
    server.send(200, "text/plain", "Glove receiver ready. Buffered lines: " + String(count) + "\nDashboard reads /samples");
  });
  server.on("/samples", []() {
    String body;
    body.reserve(count * 160);
    for (unsigned int i = 0; i < count; i++) {
      body += rows[(head + CAPACITY - count + i) % CAPACITY];
      body += '\n';
    }
    server.sendHeader("X-Glove-Session", session + "-" + String(generation));
    server.send(200, "text/plain", body);
  });
  server.begin();
}

void loop() {
  unsigned int processed = 0;
  while (Serial.available() && processed++ < 4096) {
    char c = Serial.read();
    if (c == '\n') {
      unsigned long seq, stamp;
      if (!overflow && validRow(incoming, seq, stamp)) {
        // a real Uno restart resets both the sequence and millis()
        bool reset = haveSequence && seq < previousSequence && stamp < previousStamp;
        if (reset) {
          count = 0; head = 0; generation++;
        }
        if (!haveSequence || reset || (seq > previousSequence && stamp > previousStamp)) {
          previousSequence = seq; previousStamp = stamp; haveSequence = true;
          rows[head] = incoming; head = (head + 1) % CAPACITY;
          if (count < CAPACITY) count++;
        }
      }
      incoming = ""; overflow = false;
    } else if (c != '\r') {
      if (incoming.length() < 255) incoming += c;
      else overflow = true;
    }
  }
  server.handleClient();
  yield();
}
