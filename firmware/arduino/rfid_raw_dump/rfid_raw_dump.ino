// rfid_raw_dump.ino
// Shows every byte the 125 kHz train RFID reader sends to the Mega, as hex.
// Use it to check that the reader is powered and sending data, and to confirm
// the frame format before you trust rfid_reader_mega.ino.
//
// Wiring (Grove reader to the MEGA Sensor Shield):
//   reader black (GND) -> G (any G pin on the shield)
//   reader red   (VCC) -> V (5 V, any V pin on the shield)
//   reader yellow (TX) -> S of the port labelled 17 (Serial2 RX, pin 17)
//   reader white (RX)  -> not connected
//
// Open the Serial Monitor at 115200 baud, then hold a tag near the reader.

const unsigned long kReaderBaud = 9600;     // Grove 125 kHz reader default
const unsigned long kUsbBaud = 115200;      // Serial Monitor speed
const unsigned long kIdleGapMs = 50;        // silence that ends one printed line
const unsigned long kSilentWarnMs = 5000;   // repeat the warning this often

unsigned long lastByteMs = 0;
unsigned long lastWarnMs = 0;
bool sawAnyByte = false;
bool lineOpen = false;

void setup() {
  Serial.begin(kUsbBaud);
  Serial2.begin(kReaderBaud);
  lastWarnMs = millis();
  Serial.println(F("READY rfid_raw_dump"));
}

void loop() {
  // Print each byte as two hex digits. Bytes that arrive close together share one line.
  while (Serial2.available() > 0) {
    uint8_t b = (uint8_t)Serial2.read();
    if (!lineOpen) {
      Serial.print(F("BYTES: "));
      lineOpen = true;
    }
    if (b < 0x10) {
      Serial.print('0');
    }
    Serial.print(b, HEX);
    Serial.print(' ');
    lastByteMs = millis();
    sawAnyByte = true;
  }

  unsigned long now = millis();

  // End the line once the reader has been quiet for a moment.
  if (lineOpen && (now - lastByteMs) > kIdleGapMs) {
    Serial.println();
    lineOpen = false;
  }

  // Until the first byte arrives, repeat a hint about wiring and power.
  if (!sawAnyByte && (now - lastWarnMs) > kSilentWarnMs) {
    Serial.println(F("no bytes from reader yet: check 5 V, GND and the yellow TX wire on pin 17"));
    lastWarnMs = now;
  }
}
