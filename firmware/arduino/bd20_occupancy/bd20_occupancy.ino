// bd20_occupancy.ino
// Block occupancy for B1 (west curve), from one NCE BD20 block detector, on an Arduino Mega 2560.
//
// Wiring:
//   BD20 OUT -> Mega pin 24. The pin uses the Mega's internal pull-up (INPUT_PULLUP).
//   BD20 GND -> Mega GND.
// The BD20 output is open-collector: it pulls OUT to ground when the block is occupied and
// floats when the block is clear. So pin 24 reads LOW when B1 is occupied.
// Nothing here connects to a rail, the EX-CSB1 or the track. The Mega is powered from the Pi's USB port.
//
// USB serial, 115200 baud, one line per report:
//   READY bd20_occupancy B1 pin 24     once at start-up
//   OCC B1 OCCUPIED                    after a change (debounced), and once a second
//   OCC B1 CLEAR
//
// The repeat once a second lets the Pi catch up after it opens the port (opening the port can
// reset the Mega). If no OCC line arrives for a few seconds, the Pi treats B1 as unknown.

const uint8_t kBd20Pin = 24;
const char kBlockName[] = "B1";
const unsigned long kUsbBaud = 115200;
const unsigned long kDebounceMs = 50;   // a level must hold this long before it counts as a change
const unsigned long kReportMs = 1000;   // full-state line this often, changed or not

bool occupied = false;        // the debounced state
bool rawLast = false;         // the level seen on the last loop
unsigned long rawSinceMs = 0; // when rawLast first appeared
unsigned long lastReportMs = 0;

bool readOccupied() {
  return digitalRead(kBd20Pin) == LOW;
}

void printState(bool occ) {
  Serial.print(F("OCC "));
  Serial.print(kBlockName);
  Serial.println(occ ? F(" OCCUPIED") : F(" CLEAR"));
}

void setup() {
  pinMode(kBd20Pin, INPUT_PULLUP);
  Serial.begin(kUsbBaud);

  occupied = readOccupied();
  rawLast = occupied;
  rawSinceMs = millis();
  lastReportMs = millis();

  Serial.print(F("READY bd20_occupancy "));
  Serial.print(kBlockName);
  Serial.println(F(" pin 24"));
  printState(occupied);
}

void loop() {
  unsigned long now = millis();
  bool raw = readOccupied();

  if (raw != rawLast) {
    rawLast = raw;            // the level changed: start timing the new level
    rawSinceMs = now;
  } else if (raw != occupied && now - rawSinceMs >= kDebounceMs) {
    occupied = raw;           // the new level has held long enough: report the change
    printState(occupied);
    lastReportMs = now;
  }

  if (now - lastReportMs >= kReportMs) {
    lastReportMs = now;
    printState(occupied);
  }
}
