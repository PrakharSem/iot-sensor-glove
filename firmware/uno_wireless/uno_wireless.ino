#include <Capacitor.h>

// same pins as the USB sketch
Capacitor thumb(2, A0);
Capacitor indexFinger(3, A1);
Capacitor middle(4, A2);
Capacitor ring(5, A3);

const unsigned long SAMPLE_INTERVAL_MS = 25;  // 40 scans per second

unsigned long nextSample = 0;
unsigned long sequence = 0;
bool recording = true;  // starts on power-up, no 'S' needed over Wi-Fi

void setup() {
  Serial.begin(115200);
}

void loop() {
  // 'S' still restarts the sequence if the board is on USB
  if (Serial.available()) {
    char command = Serial.read();

    if (command == 'S') {
      sequence = 0;
      nextSample = millis();
      recording = true;

      Serial.println(
        "sequence,scan_start_ms,"
        "thumb_start_ms,thumb_end_ms,thumb_pf,"
        "index_start_ms,index_end_ms,index_pf,"
        "middle_start_ms,middle_end_ms,middle_pf,"
        "ring_start_ms,ring_end_ms,ring_pf"
      );
    }
  }

  if (!recording) return;

  unsigned long now = millis();
  if ((long)(now - nextSample) < 0) return;

  unsigned long scanStart = millis();

  unsigned long t0 = millis();
  float t = thumb.Measure();
  unsigned long t1 = millis();

  unsigned long i0 = millis();
  float i = indexFinger.Measure();
  unsigned long i1 = millis();

  unsigned long m0 = millis();
  float m = middle.Measure();
  unsigned long m1 = millis();

  unsigned long r0 = millis();
  float r = ring.Measure();
  unsigned long r1 = millis();

  Serial.print(sequence++);
  Serial.print(',');
  Serial.print(scanStart);

  Serial.print(',');
  Serial.print(t0);
  Serial.print(',');
  Serial.print(t1);
  Serial.print(',');
  Serial.print(t, 4);

  Serial.print(',');
  Serial.print(i0);
  Serial.print(',');
  Serial.print(i1);
  Serial.print(',');
  Serial.print(i, 4);

  Serial.print(',');
  Serial.print(m0);
  Serial.print(',');
  Serial.print(m1);
  Serial.print(',');
  Serial.print(m, 4);

  Serial.print(',');
  Serial.print(r0);
  Serial.print(',');
  Serial.print(r1);
  Serial.print(',');
  Serial.println(r, 4);

  nextSample += SAMPLE_INTERVAL_MS;

  // if a scan overran, skip ahead instead of firing a burst of catch-up scans
  if ((long)(millis() - nextSample) >= 0) {
    nextSample = millis() + SAMPLE_INTERVAL_MS;
  }
}
