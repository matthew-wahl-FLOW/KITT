// bd20_bench_test.ino
// Bench test for NCE BD20 block detectors using only the Arduino Mega: no EX-CSB1, no track power,
// no rails.
//
// Why AC: the BD20 is a current transformer (hardware/parts/nce-bd20.toml). It only sees changing
// current, which is what the CSB1's DCC square wave provides. Steady DC from the Arduino's 5V pin
// through the rails would leave a healthy BD20 reading CLEAR. So this sketch makes its own small
// square-wave current: D22 and D23 switch in opposite directions about 6000 times a second, and a wire
// with a resistor between them, passed through the BD20's hole, carries +/- 5 V / R.
//
// Wiring (see README.md):
//   D22 -> resistor -> wire through the BD20 hole (N turns) -> D23
//   BD20 terminal 1 (GND)   -> Mega G
//   BD20 terminal 2 (LOGIC) -> Mega D24 (the kitt_mega B1 pin; input pull-up, LOW = occupied)
//   BD20 terminal 4 (V+)    -> Mega 5V (5 to 12 V allowed) and the indicator LED long leg
//   indicator LED short leg -> 330 ohm to 1 k -> BD20 terminal 3 (lit while the BD20 detects)
// Resistor: 330 ohm recommended (about 15 mA), 220 ohm minimum (about 18 to 20 mA).
// BD20 trip points from its manual: 8 mA with 1 turn, 4 mA with 2, 2.5 mA with 3, 1.9 mA with 4,
// 1.5 mA with 5.
//
//   D30 -> 220 ohm -> LED -> GND         (drive light: on while the Mega drives the current)
//
// Two-light test, no PC needed: at power-up the current switches on for 3 s and off for 3 s,
// repeating. The drive light on D30 shows when current flows; the BD20 indicator LED (terminals 3 and 4) shows what it sees.
// Both lights on and off together every cycle = pass. BD20 LED stays dark, stays lit, or lags by
// more than a second = fail.
//
// Serial Monitor, 115200 baud. Commands (letter, then Enter):
//   a   auto cycle (the power-up default)
//   t   test sequence: current off (expect CLEAR), on (expect OCCUPIED), off again (expect CLEAR)
//   1   current on and left on        0   current off      (t, 1 and 0 stop the auto cycle)
//   h   command list
// Every detector state change is printed with the time since the last current change.

// ---- detectors: one row per BD20 LOGIC wire. Add pins here to test several at once. --------------
const uint8_t kDetectorPins[] = {24};
const uint8_t kDetectorCount = sizeof(kDetectorPins);

// ---- drive: D22 = PA0, D23 = PA1, switched together through the port register --------------------
const uint8_t kDriveA = 22;
const uint8_t kDriveB = 23;
const unsigned long kHalfPeriodUs = 80;   // about 6.25 kHz, inside the DCC bit rate range

bool driveOn = false;
bool phase = false;
unsigned long lastToggleUs = 0;
unsigned long driveChangedMs = 0;

// ---- drive indicator and auto cycle ------------------------------------------------------------
// D30 -> 220 ohm -> LED -> GND lights whenever the Mega is driving the current. The BD20 indicator LED
// should light and go out in step with it.
const uint8_t kDriveLedPin = 30;
// At power-up the current switches on and off by itself, so the test runs with no PC attached.
bool autoCycle = true;
const unsigned long kAutoOnMs = 3000;
const unsigned long kAutoOffMs = 3000;

bool occupied[kDetectorCount];
bool rawLast[kDetectorCount];
unsigned long rawSinceMs[kDetectorCount];
const unsigned long kDebounceMs = 20;

// ---- helpers -------------------------------------------------------------------------------------

void setDrive(bool on) {
  driveOn = on;
  if (!on) PORTA &= ~(_BV(PA0) | _BV(PA1));   // both LOW: no current
  digitalWrite(kDriveLedPin, on ? HIGH : LOW);
  driveChangedMs = millis();
  Serial.println(on ? F("CURRENT ON") : F("CURRENT OFF"));
}

void tickDrive() {
  if (!driveOn) return;
  unsigned long now = micros();
  if (now - lastToggleUs < kHalfPeriodUs) return;
  lastToggleUs = now;
  phase = !phase;
  uint8_t bits = phase ? _BV(PA0) : _BV(PA1);           // one HIGH, the other LOW
  PORTA = (PORTA & ~(_BV(PA0) | _BV(PA1))) | bits;      // both change in the same instruction
}

bool readOccupied(uint8_t i) { return digitalRead(kDetectorPins[i]) == LOW; }

void printState(uint8_t i) {
  Serial.print(F("BD20 on D"));
  Serial.print(kDetectorPins[i]);
  Serial.print(occupied[i] ? F(" OCCUPIED") : F(" CLEAR"));
  Serial.print(F("   ("));
  Serial.print(millis() - driveChangedMs);
  Serial.println(F(" ms since the current changed)"));
}

void pollDetectors() {
  unsigned long now = millis();
  for (uint8_t i = 0; i < kDetectorCount; i++) {
    bool raw = readOccupied(i);
    if (raw != rawLast[i]) {
      rawLast[i] = raw;
      rawSinceMs[i] = now;
    } else if (raw != occupied[i] && now - rawSinceMs[i] >= kDebounceMs) {
      occupied[i] = raw;
      printState(i);
    }
  }
}

// keeps the drive running and the detectors read while waiting
void runFor(unsigned long ms) {
  unsigned long t0 = millis();
  while (millis() - t0 < ms) {
    tickDrive();
    pollDetectors();
  }
}

// waits up to ms for every detector to reach want; returns true if all did
bool waitAll(bool want, unsigned long ms) {
  unsigned long t0 = millis();
  while (millis() - t0 < ms) {
    tickDrive();
    pollDetectors();
    bool all = true;
    for (uint8_t i = 0; i < kDetectorCount; i++)
      if (occupied[i] != want) all = false;
    if (all) return true;
  }
  return false;
}

void reportStep(const __FlashStringHelper *label, bool want, bool ok) {
  Serial.print(label);
  if (ok) {
    Serial.println(F("PASS"));
    return;
  }
  Serial.print(F("FAIL: "));
  for (uint8_t i = 0; i < kDetectorCount; i++) {
    if (occupied[i] == want) continue;
    Serial.print(F("D"));
    Serial.print(kDetectorPins[i]);
    Serial.print(occupied[i] ? F(" stuck OCCUPIED ") : F(" stuck CLEAR "));
  }
  Serial.println();
}

void testSequence() {
  Serial.println();
  Serial.println(F("=== BD20 TEST ==="));
  setDrive(false);
  bool a = waitAll(false, 3000);
  reportStep(F("1. Current off, expect CLEAR:    "), false, a);

  setDrive(true);
  bool b = waitAll(true, 3000);
  reportStep(F("2. Current on, expect OCCUPIED:  "), true, b);
  runFor(2000);   // stays occupied while the current flows?
  bool held = true;
  for (uint8_t i = 0; i < kDetectorCount; i++)
    if (!occupied[i]) held = false;
  reportStep(F("3. Still OCCUPIED after 2 s:     "), true, held);

  setDrive(false);
  bool c = waitAll(false, 5000);
  reportStep(F("4. Current off, expect CLEAR:    "), false, c);

  Serial.println((a && b && held && c) ? F("RESULT: PASS") : F("RESULT: FAIL (see README for what each step means)"));
}

void help() {
  Serial.println();
  Serial.println(F("=== KITT BD20 bench test ==="));
  Serial.println(F("Drive: D22 -> resistor (330 ohm recommended, 220 ohm min) -> wire through the BD20 hole -> D23"));
  Serial.print(F("Detector LOGIC pins:"));
  for (uint8_t i = 0; i < kDetectorCount; i++) {
    Serial.print(F(" D"));
    Serial.print(kDetectorPins[i]);
  }
  Serial.println();
  Serial.println(F("  a   auto cycle: 3 s on, 3 s off, repeating (the power-up default)"));
  Serial.println(F("  t   test sequence (off, on, off)"));
  Serial.println(F("  1   current on      0   current off   (both stop the auto cycle)"));
  Serial.println(F("  h   this list"));
}

void setup() {
  pinMode(kDriveA, OUTPUT);
  pinMode(kDriveB, OUTPUT);
  pinMode(kDriveLedPin, OUTPUT);
  digitalWrite(kDriveLedPin, LOW);
  PORTA &= ~(_BV(PA0) | _BV(PA1));
  unsigned long now = millis();
  for (uint8_t i = 0; i < kDetectorCount; i++) {
    pinMode(kDetectorPins[i], INPUT_PULLUP);
    occupied[i] = readOccupied(i);
    rawLast[i] = occupied[i];
    rawSinceMs[i] = now;
  }
  Serial.begin(115200);
  Serial.setTimeout(100);
  delay(200);
  help();
  for (uint8_t i = 0; i < kDetectorCount; i++) printState(i);
}

void tickAuto() {
  if (!autoCycle) return;
  unsigned long held = millis() - driveChangedMs;
  if (driveOn && held >= kAutoOnMs) setDrive(false);
  else if (!driveOn && held >= kAutoOffMs) setDrive(true);
}

void loop() {
  tickDrive();
  pollDetectors();
  tickAuto();
  if (!Serial.available()) return;
  String cmd = Serial.readStringUntil('\n');
  cmd.trim();
  if (cmd.length() == 0) return;
  switch (cmd.charAt(0)) {
    case 'a': case 'A': autoCycle = true; Serial.println(F("Auto cycle on.")); break;
    case 't': case 'T': autoCycle = false; testSequence(); break;
    case '1': autoCycle = false; setDrive(true); break;
    case '0': autoCycle = false; setDrive(false); break;
    case 'h': case 'H': case '?': help(); break;
    default:
      Serial.print(F("Unknown command: "));
      Serial.println(cmd);
      help();
      break;
  }
}
