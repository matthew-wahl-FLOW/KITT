// mega_pin_test.ino
// Bench test for the KITT Arduino Mega 2560 after the 2026-12-15 track fault (120 V on the rails).
// It checks every pin it can with as little wiring as possible. This is a bench sketch: it replaces
// kitt_mega while it is flashed. Re-flash firmware/arduino/kitt_mega when the test is done.
//
// Serial Monitor: 115200 baud, line ending "Newline" (other settings also work).
// Commands (type the letter, press Enter):
//   a        auto test, NO WIRING. Unplug everything from the shield first (lamp LEDs, BD20, servo).
//            For every pin D2 to D53 and A0 to A15 it checks:
//              1. pull-up: the pin reads HIGH with its internal pull-up on and nothing connected
//              2. drive:   the pin really goes HIGH and LOW when driven as an output
//              3. ADC:     analog pins only, analogRead sees the driven HIGH, LOW and the pull-up
//              4. shorts:  driving one pin LOW pulls no other pin LOW (pin-to-pin shorts)
//            and reads the board's 5 V supply through the internal reference.
//   b        blink: every pin that passed blinks together (1 Hz). Plug an LED + resistor into any
//            S and G pair on the shield (long leg to S) and move it around. Any key stops.
//   w        walk: one pin blinks at a time. Enter = next pin, "b" = back, "q" = quit.
//            Use it to confirm which shield header is which pin.
//   c        chase: D34, D35, D36 light one at a time, 100 ms each, over and over. Any key stops.
//   d [N]    demo: the chase plus a servo on pin N (default 9) swinging end to end at full speed,
//            both continuously until any key. Servo: brown -> G, red -> V, yellow -> S.
//   p        PWM fade: the PWM pins (D2 to D13, D44 to D46) fade up and down together. Any key stops.
//   s N      servo sweep on pin N (example "s 9"). Plug the servo into that S-V-G header. Any key stops.
//            The servo is powered from the shield V rail; use a small servo (SG90 class) on USB power.
//   u        UART loopback. Needs jumpers: D18 to D19 (Serial1), D16 to D17 (Serial2), D14 to D15 (Serial3).
//   v        read the 5 V supply.
//   h or ?   this list.
// Pins D0 and D1 are the USB serial link: if the upload works and this menu prints, they are fine.
//
// Reading the auto test:
//   - A pin that fails only the pull-up check usually has something connected to it. Unplug and rerun.
//   - D13: on some Mega clones the "L" LED hangs straight off D13 and can pull it low. If D13 fails
//     only the pull-up check, see whether the L LED glows faintly. That is not a damaged pin.
//   - D20 and D21 have 10 k pull-ups on a genuine Mega. That does not fail anything here.
//   - A drive failure or a short means the pin, or the trace to it, is damaged. Don't use that pin.

const uint8_t kFirstPin = 2;
const uint8_t kLastPin = 69;          // A15 = digital 69 on the Mega
const uint8_t kPinCount = 70;

// fault flags per pin
const uint8_t F_PULLUP = 0x01;
const uint8_t F_DRIVE_HI = 0x02;
const uint8_t F_DRIVE_LO = 0x04;
const uint8_t F_ADC = 0x08;
const uint8_t F_SHORT = 0x10;

uint8_t fault[kPinCount];
bool tested = false;

const uint8_t kMaxShorts = 24;
uint8_t shortA[kMaxShorts];
uint8_t shortB[kMaxShorts];
uint8_t shortCount = 0;

const uint8_t kPwmPins[] = {2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 44, 45, 46};
const uint8_t kPwmCount = sizeof(kPwmPins);

// ---- helpers ------------------------------------------------------------------------------------

bool isAnalog(uint8_t p) { return p >= A0 && p <= kLastPin; }

void printPin(uint8_t p) {
  if (isAnalog(p)) {
    Serial.print('A');
    Serial.print(p - A0);
  } else {
    Serial.print('D');
    Serial.print(p);
  }
}

// pads the pin label to a fixed width so the result table lines up
void printPinPadded(uint8_t p) {
  printPin(p);
  uint8_t num = isAnalog(p) ? (p - A0) : p;
  uint8_t n = (num >= 10) ? 3 : 2;   // letter + one or two digits
  for (; n < 6; n++) Serial.print(' ');
}

void allSafe() {
  for (uint8_t p = kFirstPin; p <= kLastPin; p++) pinMode(p, INPUT);   // no pull-up, not driven
}

void allPullup() {
  for (uint8_t p = kFirstPin; p <= kLastPin; p++) pinMode(p, INPUT_PULLUP);
}

// true (and the input buffer emptied) if anything was typed
bool keyPressed() {
  if (!Serial.available()) return false;
  delay(20);
  while (Serial.available()) Serial.read();
  return true;
}

int readAdc(uint8_t p) {
  analogRead(p);           // first read after a channel change can be off: discard it
  return analogRead(p);
}

// 5 V supply in mV, measured against the internal 1.1 V bandgap (about +/-10 %)
long readVccMv() {
  ADMUX = _BV(REFS0) | _BV(MUX4) | _BV(MUX3) | _BV(MUX2) | _BV(MUX1);   // AVcc ref, input = 1.1 V bandgap
  ADCSRB &= ~_BV(MUX5);
  delay(3);
  ADCSRA |= _BV(ADSC);
  while (bit_is_set(ADCSRA, ADSC)) {}
  ADCSRA |= _BV(ADSC);     // second conversion, after the reference has settled
  while (bit_is_set(ADCSRA, ADSC)) {}
  unsigned int raw = ADC;
  if (raw == 0) return 0;
  return 1125300L / raw;   // 1.1 * 1023 * 1000
}

void printVcc() {
  long mv = readVccMv();
  Serial.print(F("5V supply: "));
  Serial.print(mv / 1000);
  Serial.print('.');
  long frac = (mv % 1000) / 10;
  if (frac < 10) Serial.print('0');
  Serial.print(frac);
  Serial.print(F(" V  "));
  if (mv >= 4500 && mv <= 5500) Serial.println(F("OK (4.5 to 5.5 V expected; the reading is +/-10 %)"));
  else Serial.println(F("CHECK: outside 4.5 to 5.5 V. Meter 5V to GND on the shield."));
}

// ---- auto test ----------------------------------------------------------------------------------

void addShort(uint8_t a, uint8_t b) {
  if (a > b) { uint8_t t = a; a = b; b = t; }
  for (uint8_t i = 0; i < shortCount; i++)
    if (shortA[i] == a && shortB[i] == b) return;
  if (shortCount < kMaxShorts) {
    shortA[shortCount] = a;
    shortB[shortCount] = b;
    shortCount++;
  }
}

void autoTest() {
  Serial.println();
  Serial.println(F("=== AUTO TEST (nothing should be plugged into the shield) ==="));
  printVcc();

  for (uint8_t p = 0; p < kPinCount; p++) fault[p] = 0;
  shortCount = 0;

  int adcHi[16], adcLo[16], adcPu[16];

  // 1. pull-up check, every pin at once
  allPullup();
  delay(10);
  for (uint8_t p = kFirstPin; p <= kLastPin; p++)
    if (digitalRead(p) == LOW) fault[p] |= F_PULLUP;

  // 2 to 4, one pin at a time, every other pin pulled up
  for (uint8_t p = kFirstPin; p <= kLastPin; p++) {
    pinMode(p, OUTPUT);

    digitalWrite(p, HIGH);
    delayMicroseconds(20);
    if (digitalRead(p) != HIGH) fault[p] |= F_DRIVE_HI;
    if (isAnalog(p)) adcHi[p - A0] = readAdc(p);

    digitalWrite(p, LOW);
    delayMicroseconds(20);
    if (digitalRead(p) != LOW) fault[p] |= F_DRIVE_LO;
    if (isAnalog(p)) adcLo[p - A0] = readAdc(p);

    // shorts: with p held LOW, no other pulled-up pin may read LOW
    delayMicroseconds(50);
    for (uint8_t q = kFirstPin; q <= kLastPin; q++) {
      if (q == p || (fault[q] & F_PULLUP)) continue;
      if (digitalRead(q) == LOW) {
        fault[p] |= F_SHORT;
        fault[q] |= F_SHORT;
        addShort(p, q);
      }
    }

    pinMode(p, INPUT_PULLUP);
    delay(2);
    if (isAnalog(p)) {
      adcPu[p - A0] = readAdc(p);
      uint8_t i = p - A0;
      if (adcHi[i] < 1000 || adcLo[i] > 25 || adcPu[i] < 900) fault[p] |= F_ADC;
    }
  }
  allSafe();
  tested = true;

  // results
  Serial.println();
  Serial.println(F("Pin   Result"));
  uint8_t pass = 0, fail = 0;
  for (uint8_t p = kFirstPin; p <= kLastPin; p++) {
    printPinPadded(p);
    if (fault[p] == 0) {
      Serial.print(F("PASS"));
      pass++;
    } else {
      Serial.print(F("FAIL"));
      fail++;
      if (fault[p] & F_PULLUP) Serial.print(F("  reads LOW with pull-up (shorted to GND, or something plugged in)"));
      if (fault[p] & F_DRIVE_HI) Serial.print(F("  won't drive HIGH"));
      if (fault[p] & F_DRIVE_LO) Serial.print(F("  won't drive LOW"));
      if (fault[p] & F_SHORT) Serial.print(F("  shorted to another pin (see below)"));
      if (fault[p] & F_ADC) Serial.print(F("  ADC out of range"));
    }
    if (isAnalog(p)) {
      uint8_t i = p - A0;
      Serial.print(F("   ADC hi "));
      Serial.print(adcHi[i]);
      Serial.print(F(" lo "));
      Serial.print(adcLo[i]);
      Serial.print(F(" pull-up "));
      Serial.print(adcPu[i]);
    }
    if (p == 24) Serial.print(F("   <- BD20 block B1 input in kitt_mega"));
    if (p == 13 && (fault[p] == F_PULLUP)) Serial.print(F("   (may be the L LED on a clone, see notes)"));
    Serial.println();
  }

  if (shortCount > 0) {
    Serial.println();
    Serial.println(F("Pin-to-pin shorts found:"));
    for (uint8_t i = 0; i < shortCount; i++) {
      Serial.print(F("  "));
      printPin(shortA[i]);
      Serial.print(F(" <-> "));
      printPin(shortB[i]);
      Serial.println();
    }
    if (shortCount == kMaxShorts) Serial.println(F("  (list full; there may be more)"));
  }

  Serial.println();
  Serial.print(F("SUMMARY: "));
  Serial.print(pass + fail);
  Serial.print(F(" pins tested, "));
  Serial.print(pass);
  Serial.print(F(" pass, "));
  Serial.print(fail);
  Serial.println(F(" fail. D0/D1 pass if you can read this."));
  Serial.println(F("Next: 'b' to blink the passed pins with an LED, 'p' for PWM, 's 9' for a servo."));
}

// ---- LED and servo modes ------------------------------------------------------------------------

// A pin that failed only the pull-up check (something loading it, like D13's L LED on a clone) is safe
// to drive, so it stays in. Pins that failed a drive or short check are left out.
bool usable(uint8_t p) { return !tested || (fault[p] & (F_DRIVE_HI | F_DRIVE_LO | F_SHORT)) == 0; }

void blinkAll() {
  if (!tested) Serial.println(F("Note: run 'a' first so damaged pins are left out."));
  uint8_t n = 0;
  for (uint8_t p = kFirstPin; p <= kLastPin; p++)
    if (usable(p)) { pinMode(p, OUTPUT); n++; }
  Serial.print(F("Blinking "));
  Serial.print(n);
  Serial.println(F(" pins at 1 Hz. Move the LED from header to header. Any key stops."));
  bool on = false;
  while (!keyPressed()) {
    on = !on;
    for (uint8_t p = kFirstPin; p <= kLastPin; p++)
      if (usable(p)) digitalWrite(p, on ? HIGH : LOW);
    delay(500);
  }
  allSafe();
  Serial.println(F("Blink stopped."));
}

void walk() {
  if (!tested) Serial.println(F("Note: run 'a' first so damaged pins are left out."));
  Serial.println(F("Walk: Enter = next pin, 'b' + Enter = back, 'q' + Enter = quit."));
  int p = kFirstPin;
  while (true) {
    if (!usable(p)) {   // skip pins that failed
      p++;
      if (p > kLastPin) p = kFirstPin;
      continue;
    }
    Serial.print(F("Now blinking "));
    printPin(p);
    Serial.println();
    pinMode(p, OUTPUT);
    bool on = false;
    unsigned long last = 0;
    while (!Serial.available()) {
      if (millis() - last >= 250) {
        last = millis();
        on = !on;
        digitalWrite(p, on ? HIGH : LOW);
      }
    }
    delay(20);
    char c = (char)Serial.read();
    while (Serial.available()) Serial.read();
    digitalWrite(p, LOW);
    pinMode(p, INPUT);
    if (c == 'q' || c == 'Q') break;
    if (c == 'b' || c == 'B') {
      do { p--; if (p < kFirstPin) p = kLastPin; } while (!usable(p));
    } else {
      p++;
      if (p > kLastPin) p = kFirstPin;
    }
  }
  allSafe();
  Serial.println(F("Walk stopped."));
}

// Chase: one LED at a time on D34, D35, D36, over and over. Only one pin is on at any moment, so
// LEDs sharing one ground resistor all get full brightness.
const uint8_t kChasePins[] = {34, 35, 36};
const uint8_t kChaseCount = sizeof(kChasePins);
const unsigned long kChaseStepMs = 100;

void chase() {
  Serial.println(F("Chase on D34 -> D35 -> D36, 100 ms each. Any key stops."));
  for (uint8_t i = 0; i < kChaseCount; i++) {
    pinMode(kChasePins[i], OUTPUT);
    digitalWrite(kChasePins[i], LOW);
  }
  uint8_t i = 0;
  while (!keyPressed()) {
    digitalWrite(kChasePins[i], HIGH);
    delay(kChaseStepMs);
    digitalWrite(kChasePins[i], LOW);
    i = (i + 1) % kChaseCount;
  }
  allSafe();
  Serial.println(F("Chase stopped."));
}

// Demo: the D34-D36 chase and a servo swinging end to end, both at once, until any key.
// The servo is sent straight to one end, held, then sent straight to the other end, so it moves at
// full speed. Wiring on the shield header: brown -> G, red -> V, yellow -> S.
const uint16_t kServoMinUs = 1000;      // one end (about 0 degrees on most hobby servos)
const uint16_t kServoMaxUs = 2000;      // other end (about 180 degrees)
const unsigned long kServoHoldMs = 700; // time at each end before swinging back

void demo(int pin) {
  if (pin == 0) pin = 9;   // default servo pin
  if (pin < kFirstPin || pin > kLastPin || pin == 34 || pin == 35 || pin == 36) {
    Serial.println(F("Servo pin must be 2 to 69 and not 34 to 36 (the LEDs). Example: d 9"));
    return;
  }
  if (!usable(pin)) {
    Serial.println(F("That pin failed the auto test. Pick another one."));
    return;
  }
  Serial.print(F("Demo: chase on D34-D36 and servo on "));
  printPin(pin);
  Serial.println(F(" swinging end to end. Any key stops."));

  for (uint8_t i = 0; i < kChaseCount; i++) {
    pinMode(kChasePins[i], OUTPUT);
    digitalWrite(kChasePins[i], LOW);
  }
  pinMode(pin, OUTPUT);
  digitalWrite(pin, LOW);

  uint8_t led = 0;
  digitalWrite(kChasePins[led], HIGH);
  unsigned long lastLedMs = millis();
  unsigned long lastSwingMs = millis();
  uint16_t target = kServoMinUs;
  unsigned long swings = 0;

  while (!keyPressed()) {
    // one 50 Hz servo frame: a pulse, then wait out the rest of the 20 ms
    unsigned long frameStart = micros();
    digitalWrite(pin, HIGH);
    delayMicroseconds(target);
    digitalWrite(pin, LOW);

    unsigned long now = millis();
    if (now - lastLedMs >= kChaseStepMs) {
      lastLedMs = now;
      digitalWrite(kChasePins[led], LOW);
      led = (led + 1) % kChaseCount;
      digitalWrite(kChasePins[led], HIGH);
    }
    if (now - lastSwingMs >= kServoHoldMs) {
      lastSwingMs = now;
      target = (target == kServoMinUs) ? kServoMaxUs : kServoMinUs;
      swings++;
      if (swings % 20 == 0) {   // a heartbeat line so a reset or brown-out is easy to spot
        Serial.print(F("  swings: "));
        Serial.println(swings);
      }
    }
    while (micros() - frameStart < 20000UL) {}
  }
  allSafe();
  Serial.println(F("Demo stopped."));
  printVcc();
}

void pwmFade() {
  Serial.println(F("PWM fade on D2 to D13 and D44 to D46. An LED on any of them should fade smoothly. Any key stops."));
  for (uint8_t i = 0; i < kPwmCount; i++)
    if (usable(kPwmPins[i])) pinMode(kPwmPins[i], OUTPUT);
  int level = 0, step = 5;
  while (!keyPressed()) {
    for (uint8_t i = 0; i < kPwmCount; i++)
      if (usable(kPwmPins[i])) analogWrite(kPwmPins[i], level);
    level += step;
    if (level >= 255) { level = 255; step = -step; }
    if (level <= 0) { level = 0; step = -step; }
    delay(15);
  }
  for (uint8_t i = 0; i < kPwmCount; i++) analogWrite(kPwmPins[i], 0);
  allSafe();
  Serial.println(F("Fade stopped."));
}

// Servo pulses are generated in software, so this works on any pin and needs no library.
void servoSweep(int pin) {
  if (pin < kFirstPin || pin > kLastPin) {
    Serial.println(F("Give a pin from 2 to 69, for example: s 9"));
    return;
  }
  if (!usable(pin)) {
    Serial.println(F("That pin failed the auto test. Pick another one."));
    return;
  }
  Serial.print(F("Servo sweep on "));
  printPin(pin);
  Serial.println(F(" (1.0 to 2.0 ms pulses, 50 Hz). Any key stops."));
  pinMode(pin, OUTPUT);
  int us = 1000, step = 10;
  while (!keyPressed()) {
    digitalWrite(pin, HIGH);
    delayMicroseconds(us);
    digitalWrite(pin, LOW);
    unsigned int rest = 20000 - us;   // delayMicroseconds is only accurate up to about 16 ms
    delay(rest / 1000);
    delayMicroseconds(rest % 1000);
    us += step;
    if (us >= 2000 || us <= 1000) step = -step;
  }
  pinMode(pin, INPUT);
  Serial.println(F("Servo stopped. Check the 5 V reading with 'v' if the servo stuttered."));
  printVcc();
}

// ---- UART loopback ------------------------------------------------------------------------------

bool loopOne(HardwareSerial &port) {
  port.begin(9600);
  delay(5);
  while (port.available()) port.read();
  const uint8_t pattern[] = {0x55, 0xAA, 'K', 0x00, 0xFF};
  bool ok = true;
  for (uint8_t i = 0; i < sizeof(pattern) && ok; i++) {
    port.write(pattern[i]);
    unsigned long t0 = millis();
    while (!port.available() && millis() - t0 < 20) {}
    if (!port.available() || port.read() != pattern[i]) ok = false;
  }
  port.end();
  return ok;
}

void uartTest() {
  Serial.println(F("UART loopback (jumpers: D18-D19, D16-D17, D14-D15)."));
  Serial.print(F("  Serial1 TX1 D18 -> RX1 D19: "));
  Serial.println(loopOne(Serial1) ? F("PASS") : F("FAIL or no jumper"));
  Serial.print(F("  Serial2 TX2 D16 -> RX2 D17: "));
  Serial.println(loopOne(Serial2) ? F("PASS") : F("FAIL or no jumper"));
  Serial.print(F("  Serial3 TX3 D14 -> RX3 D15: "));
  Serial.println(loopOne(Serial3) ? F("PASS") : F("FAIL or no jumper"));
  Serial.println(F("  Serial2 RX (D17) is the RFID reader input in kitt_mega."));
  allSafe();
}

// ---- menu ---------------------------------------------------------------------------------------

void help() {
  Serial.println();
  Serial.println(F("=== KITT Mega pin test ==="));
  Serial.println(F("  a      auto test, no wiring (unplug everything from the shield first)"));
  Serial.println(F("  b      blink all passed pins (LED + resistor on any S/G pair)"));
  Serial.println(F("  w      walk one pin at a time"));
  Serial.println(F("  c      chase D34 -> D35 -> D36, over and over"));
  Serial.println(F("  d [N]  chase plus servo on pin N swinging end to end (default 9), e.g. d 9"));
  Serial.println(F("  p      PWM fade (D2 to D13, D44 to D46)"));
  Serial.println(F("  s N    servo sweep on pin N, e.g. s 9"));
  Serial.println(F("  u      UART loopback (jumpers D18-D19, D16-D17, D14-D15)"));
  Serial.println(F("  v      read the 5 V supply"));
  Serial.println(F("  h      this list"));
}

void setup() {
  allSafe();
  Serial.begin(115200);
  Serial.setTimeout(200);
  delay(200);
  help();
  printVcc();
}

void loop() {
  if (!Serial.available()) return;
  String cmd = Serial.readStringUntil('\n');
  cmd.trim();
  if (cmd.length() == 0) return;
  char c = cmd.charAt(0);
  if (c >= 'A' && c <= 'Z') c = c - 'A' + 'a';
  switch (c) {
    case 'a': autoTest(); break;
    case 'b': blinkAll(); break;
    case 'w': walk(); break;
    case 'c': chase(); break;
    case 'd': demo(cmd.substring(1).toInt()); break;
    case 'p': pwmFade(); break;
    case 's': servoSweep(cmd.substring(1).toInt()); break;
    case 'u': uartTest(); break;
    case 'v': printVcc(); break;
    case 'h':
    case '?': help(); break;
    default:
      Serial.print(F("Unknown command: "));
      Serial.println(cmd);
      help();
      break;
  }
}
