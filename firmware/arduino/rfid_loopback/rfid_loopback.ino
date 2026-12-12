// rfid_loopback.ino
// Loopback test for the Mega's Serial2 receive path (pin 17 = RX2).
//
// Wiring: a jumper wire from pin 16 (TX2) to pin 17 (RX2).
// Disconnect the reader's yellow wire from pin 17 first, so nothing else drives that line.
//
// The sketch sends one known byte per second on pin 16 and prints every byte
// it receives on pin 17. If the bytes it receives match the bytes it sent,
// the receive path works, and the problem is on the reader side.

const unsigned long kUsbBaud = 115200;      // Serial Monitor speed
const unsigned long kTestBaud = 9600;       // same speed as the reader
const unsigned long kSendEveryMs = 1000;    // one test byte per second
const unsigned long kSummaryEveryMs = 10000;

uint8_t txByte = 0xA5;
unsigned long lastSendMs = 0;
unsigned long lastSummaryMs = 0;
unsigned long sentCount = 0;
unsigned long receivedCount = 0;

void printHex(uint8_t b) {
  Serial.print(F("0x"));
  if (b < 0x10) {
    Serial.print('0');
  }
  Serial.print(b, HEX);
}

void setup() {
  Serial.begin(kUsbBaud);
  Serial2.begin(kTestBaud);
  lastSendMs = millis();
  lastSummaryMs = millis();
  Serial.println(F("READY rfid_loopback (jumper from pin 16 to pin 17)"));
}

void loop() {
  unsigned long now = millis();

  if (now - lastSendMs >= kSendEveryMs) {
    lastSendMs = now;
    Serial2.write(txByte);
    sentCount++;
    Serial.print(F("SENT "));
    printHex(txByte);
    Serial.println();
    txByte = (txByte == 0xA5) ? 0x5A : 0xA5;
  }

  while (Serial2.available() > 0) {
    uint8_t b = (uint8_t)Serial2.read();
    receivedCount++;
    Serial.print(F("RECEIVED "));
    printHex(b);
    Serial.println();
  }

  if (now - lastSummaryMs >= kSummaryEveryMs) {
    lastSummaryMs = now;
    Serial.print(F("SUMMARY sent="));
    Serial.print(sentCount);
    Serial.print(F(" received="));
    Serial.println(receivedCount);
  }
}
