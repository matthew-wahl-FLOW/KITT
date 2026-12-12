// mega_io.ino
// SUPERSEDED by firmware/arduino/kitt_mega (this plus the RFID reader). Kept for bench tests only.
// All sensor and light work for KITT on the one Arduino Mega 2560:
//   * the NCE BD20 block detector for B1 (west curve), read on pin 24;
//   * the track-power status lights: green on pin 33, red on pin 32, yellow on pin 31.
// Block-status lamps are not here yet.
//
// Wiring:
//   BD20 OUT -> pin 24 (the S pin of the port labelled 24). The pin uses the internal pull-up.
//               The BD20 output is open-collector: LOW = B1 occupied, floating = clear.
//   BD20 GND -> G (any G pin).
//   Green power LED:  pin 33 -> 220 ohm -> LED anode; cathode -> GND.
//   Red power LED:    pin 32 -> 220 ohm -> LED anode; cathode -> GND.
//   Yellow power LED: pin 31 -> 220 ohm -> LED anode; cathode -> GND.
// The Mega is powered from the Pi's USB port. Nothing here connects to a rail, the EX-CSB1 or the track.
//
// USB serial, 115200 baud.
// Block occupancy, sent without being asked:
//   READY mega_io B1 pin 24 power 33 32 31   once at start-up
//   OCC B1 OCCUPIED                          after a change (debounced), and once a second
//   OCC B1 CLEAR
// Track-power lights, one command letter per line, each answered with one line:
//   G  green steady      (track power on)       -> "OK green"
//   B  green blinking    (track on, train known running) -> "OK blink"  (0.5 s on, 0.5 s off)
//   R  red steady        (track power off)      -> "OK red"
//   F  red flashing      (track power unknown)  -> "OK flash"  (0.5 s on, 0.5 s off)
//   Y  yellow steady     (track short)          -> "OK yellow"
//   O  all dark                                 -> "OK dark"
//   anything else                               -> "ERR"
// At power-up the lamps show red flashing (unknown) until a command arrives.
//
// Watchdog: while green (solid or blinking), red or yellow is lit and no command has arrived for 3 s, the lamps go to red
//   flashing (unknown) and the Mega prints "WATCHDOG flash". The Pi repeats its letter every second.

const uint8_t kBd20Pin = 24;
const uint8_t kGreenPin = 33;
const uint8_t kRedPin = 32;
const uint8_t kYellowPin = 31;
const char kBlockName[] = "B1";
const unsigned long kUsbBaud = 115200;
const unsigned long kDebounceMs = 50;   // a level must hold this long before it counts as a change
const unsigned long kReportMs = 1000;   // occupancy line this often, changed or not
const unsigned long kFlashMs = 500;
const unsigned long kWatchdogMs = 3000;   // lit lamps go to red flashing after this long with no command

enum Mode { DARK, GREEN_ON, RED_ON, RED_FLASH, YELLOW_ON, GREEN_FLASH };

Mode mode = DARK;
bool flashLit = false;
unsigned long lastToggleMs = 0;
unsigned long lastCommandMs = 0;   // when the Pi last sent a command

bool occupied = false;         // the debounced BD20 state
bool rawLast = false;          // the level seen on the last loop
unsigned long rawSinceMs = 0;  // when rawLast first appeared
unsigned long lastReportMs = 0;

bool readOccupied() {
  return digitalRead(kBd20Pin) == LOW;
}

void printOcc(bool occ) {
  Serial.print(F("OCC "));
  Serial.print(kBlockName);
  Serial.println(occ ? F(" OCCUPIED") : F(" CLEAR"));
}

void applyLeds() {
  bool green = (mode == GREEN_ON) || (mode == GREEN_FLASH && flashLit);
  digitalWrite(kGreenPin, green ? HIGH : LOW);
  bool red = (mode == RED_ON) || (mode == RED_FLASH && flashLit);
  digitalWrite(kRedPin, red ? HIGH : LOW);
  digitalWrite(kYellowPin, mode == YELLOW_ON ? HIGH : LOW);
}

void setMode(Mode next) {
  mode = next;
  flashLit = true;  // a flash starts lit
  lastToggleMs = millis();
  applyLeds();
}

void setup() {
  pinMode(kBd20Pin, INPUT_PULLUP);
  pinMode(kGreenPin, OUTPUT);
  pinMode(kRedPin, OUTPUT);
  pinMode(kYellowPin, OUTPUT);
  Serial.begin(kUsbBaud);

  setMode(RED_FLASH);   // at power-up the state is unknown: red flashing until the Pi says otherwise
  occupied = readOccupied();
  rawLast = occupied;
  rawSinceMs = millis();
  lastReportMs = millis();
  lastCommandMs = millis();

  Serial.println(F("READY mega_io B1 pin 24 power 33 32 31"));
  printOcc(occupied);
}

void loop() {
  unsigned long now = millis();

  if ((mode == RED_FLASH || mode == GREEN_FLASH) && now - lastToggleMs >= kFlashMs) {
    lastToggleMs = now;
    flashLit = !flashLit;
    applyLeds();
  }

  bool raw = readOccupied();
  if (raw != rawLast) {
    rawLast = raw;            // the level changed: start timing the new level
    rawSinceMs = now;
  } else if (raw != occupied && now - rawSinceMs >= kDebounceMs) {
    occupied = raw;           // the new level has held long enough: report the change
    printOcc(occupied);
    lastReportMs = now;
  }
  if (now - lastReportMs >= kReportMs) {
    lastReportMs = now;
    printOcc(occupied);
  }

  if ((mode == GREEN_ON || mode == GREEN_FLASH || mode == RED_ON || mode == YELLOW_ON) &&
      now - lastCommandMs >= kWatchdogMs) {
    setMode(RED_FLASH);   // no command for a while: the Pi may be gone, so show unknown
    Serial.println(F("WATCHDOG flash"));
  }

  while (Serial.available() > 0) {
    char c = Serial.read();
    switch (c) {
      case 'G': lastCommandMs = millis(); setMode(GREEN_ON); Serial.println(F("OK green")); break;
      case 'R': lastCommandMs = millis(); setMode(RED_ON); Serial.println(F("OK red")); break;
      case 'F': lastCommandMs = millis(); if (mode != RED_FLASH) setMode(RED_FLASH); Serial.println(F("OK flash")); break;
      case 'B': lastCommandMs = millis(); if (mode != GREEN_FLASH) setMode(GREEN_FLASH); Serial.println(F("OK blink")); break;
      case 'Y': lastCommandMs = millis(); setMode(YELLOW_ON); Serial.println(F("OK yellow")); break;
      case 'O': lastCommandMs = millis(); setMode(DARK); Serial.println(F("OK dark")); break;
      case '\n':
      case '\r': break;
      default: Serial.println(F("ERR")); break;
    }
  }
}
