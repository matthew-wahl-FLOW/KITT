// kitt_mega.ino
// KITT's one sketch for the Arduino Mega 2560 on /dev/ttyACM0 (version 2). It does four jobs at once:
//   * block occupancy from the NCE BD20 detector(s)            -> "OCC" lines
//   * tag reads from the Grove 125 kHz RFID reader             -> "TAG" / "ERR" lines
//   * the track-power lamp, driven by one letter from the Pi   <- "G" "B" "R" "F" "Y" "O"
//   * the Pi temperature bar (12 LED pins), one letter         <- "a" .. "z"  (version 2)
// It replaces mega_io (lamp + BD20), bd20_occupancy and rfid_reader_mega, which each wanted the whole Mega.
// See README.md in this folder for the pin map, the serial protocol and the bench check.
//
// Pin map (the only pins this sketch touches):
//   0, 1    USB serial to the Pi (115200 baud)
//   17      RX2 (Serial2) <- RFID reader TX (yellow wire), 9600 baud. Internal pull-up on, so the line idles
//           high when no reader is plugged in. Pin 16 (TX2) is claimed by Serial2 and left unconnected:
//           the reader is never sent anything.
//   24      <- BD20 OUT for block B1 (west curve). INPUT_PULLUP; the BD20 output is open-collector,
//           LOW = occupied, floating = clear.
//   31      -> 220 ohm -> yellow lamp LED -> GND
//   32      -> 220 ohm -> red lamp LED -> GND
//   33      -> 220 ohm -> green lamp LED -> GND
//   2..13   -> resistor -> temperature bar LED 1..12 -> GND (kBarPins; LEDs 11, 12 on 12, 13 are spare;
//           13 also lights the board's "L" LED). Resistor 220 ohm or more (the LED kit's own).
// Kept free on purpose: 18, 19 (Serial1; PR 62's RFID sketch read pin 19), 20, 21 (I2C, for the signal
// drivers). Nothing here connects to a rail, the EX-CSB1 or the track. The Mega is powered from the Pi's USB.
//
// USB serial, 115200 baud, one line per message (lines end "\r\n").
// Mega -> Pi:
//   READY kitt_mega 2 occ B1:24 rfid serial2:17 lamp 33,32,31 bar 2,3,4,5,6,7,8,9,10,11,12,13
//                                        at start-up, and in reply to "?" (the bar's pins, LED 1 first)
//   OCC B1 OCCUPIED | OCC B1 CLEAR       after a change (debounced 50 ms), and every block once a second
//   TAG 0A1B2C3D4E                       one line per tag read (the same tag within 1.5 s is one read)
//   ERR frame_length | ERR checksum | ERR frame_overflow    a bad frame from the RFID reader
//   OK green | OK blink | OK red | OK flash | OK yellow | OK dark   reply to each lamp letter
//   WATCHDOG flash                       the lamp went to red flashing: no letter for 3 s
//   OK bar <n> | OK bar <n> blink | OK bar unknown    reply to each bar letter
//   WATCHDOG bar                         the bar went to unknown: no bar letter for 5 s
//   BAD 0xNN                             a byte from the Pi that is not a command (NN = its hex value)
// Pi -> Mega, one character each; line ends and spaces are ignored:
//   G  green steady    track power on
//   B  green blinking  track power on, a train known running (0.5 s on, 0.5 s off)
//   R  red steady      track power off
//   F  red flashing    track power unknown (0.5 s on, 0.5 s off). Also the state at power-up.
//   Y  yellow steady   track short (nothing on the Pi sends it yet)
//   O  all dark
//   ?  print the READY line again (no restart)
//   a .. m   temperature bar: 0 .. 12 LEDs lit, steady
//   n .. y   temperature bar: 1 .. 12 LEDs lit, the top lit one blinking (0.5 s on, 0.5 s off)
//   z        temperature bar unknown: all off, LED 1 slow-blinking (1 s on, 1 s off). Also at power-up.
// Watchdog: while green (steady or blinking), red or yellow is lit and no lamp letter has arrived for 3 s,
//   the lamp goes to red flashing and the Mega prints "WATCHDOG flash". The Pi repeats its letter every second.
// Bar watchdog: no bar letter for 5 s while the bar shows a level: unknown, and "WATCHDOG bar".
// Version 1's lines are unchanged, apart from the READY line's version and "bar" pins.
//
// The line formats are the ones the single-purpose sketches printed, so the Pi's readers keep working,
// with one change: a bad lamp command is "BAD 0xNN", not "ERR", so it is never shown as an RFID reader error.

#include <string.h>

// ---- identity -----------------------------------------------------------------------------------
const char kHello[] = "READY kitt_mega 2 occ B1:24 rfid serial2:17 lamp 33,32,31 bar 2,3,4,5,6,7,8,9,10,11,12,13";
const unsigned long kUsbBaud = 115200;

// ---- block detectors ----------------------------------------------------------------------------
struct Detector {
  const char *block;   // the block name the Pi knows (kitt/layouts/*/occupancy.toml)
  uint8_t pin;
  bool occupied;       // the debounced state
  bool rawLast;        // the level seen on the last loop
  unsigned long rawSinceMs;
};

// One row per BD20 output. B2-B6 have no detector fitted yet: add a row here (and to the READY line,
// README.md and hardware/wiring/kitt-system.toml) when one is wired.
Detector detectors[] = {
  {"B1", 24, false, false, 0},
};
const uint8_t kDetectorCount = sizeof(detectors) / sizeof(detectors[0]);
const unsigned long kDebounceMs = 50;   // a level must hold this long before it counts as a change
const unsigned long kReportMs = 1000;   // every block's state this often, changed or not
unsigned long lastReportMs = 0;

// ---- RFID reader --------------------------------------------------------------------------------
// Frame (RDM6300-style; verify on the bench): STX 0x02, 10 ASCII hex ID chars, 2 ASCII hex checksum
// chars, ETX 0x03. Checksum = XOR of the five ID bytes.
#define RFID_SERIAL Serial2
const uint8_t kRfidRxPin = 17;              // RX2: must match RFID_SERIAL
const unsigned long kReaderBaud = 9600;
const unsigned long kRepeatHoldMs = 1500;   // the same tag within this window is one read
const uint8_t kStx = 0x02;
const uint8_t kEtx = 0x03;
const uint8_t kIdChars = 10;
const uint8_t kPayloadChars = kIdChars + 2;  // ID + checksum

uint8_t frame[kPayloadChars];
uint8_t frameLen = 0;
bool inFrame = false;
char lastTag[kIdChars + 1] = "";
unsigned long lastTagMs = 0;
bool haveLastTag = false;

// ---- track-power lamp ---------------------------------------------------------------------------
const uint8_t kGreenPin = 33;
const uint8_t kRedPin = 32;
const uint8_t kYellowPin = 31;
const unsigned long kFlashMs = 500;
const unsigned long kWatchdogMs = 3000;   // a lit lamp goes to red flashing after this long with no letter

enum Mode { DARK, GREEN_ON, RED_ON, RED_FLASH, YELLOW_ON, GREEN_FLASH };
Mode mode = DARK;
bool flashLit = false;
unsigned long lastToggleMs = 0;
unsigned long lastLetterMs = 0;

// ---- Pi temperature bar (version 2) --------------------------------------------------------------
const uint8_t kBarPins[] = {2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13};   // LED 1 first
const uint8_t kBarCount = sizeof(kBarPins) / sizeof(kBarPins[0]);
const unsigned long kBarBlinkMs = 500;      // the top lit LED when very hot
const unsigned long kBarUnknownMs = 1000;   // LED 1 when unknown
const unsigned long kBarWatchdogMs = 5000;  // no bar letter this long: unknown

bool barUnknown = true;     // at power-up nothing is known
uint8_t barLit = 0;
bool barBlink = false;
bool barFlashLit = true;
unsigned long barToggleMs = 0;
unsigned long lastBarMs = 0;

// ================================================================================================

bool readOccupied(const Detector &d) {
  return digitalRead(d.pin) == LOW;
}

void printOcc(const Detector &d) {
  Serial.print(F("OCC "));
  Serial.print(d.block);
  Serial.println(d.occupied ? F(" OCCUPIED") : F(" CLEAR"));
}

void pollDetectors(unsigned long now) {
  for (uint8_t i = 0; i < kDetectorCount; i++) {
    Detector &d = detectors[i];
    bool raw = readOccupied(d);
    if (raw != d.rawLast) {
      d.rawLast = raw;            // the level changed: start timing the new level
      d.rawSinceMs = now;
    } else if (raw != d.occupied && now - d.rawSinceMs >= kDebounceMs) {
      d.occupied = raw;           // the new level has held long enough: report the change
      printOcc(d);
    }
  }
  if (now - lastReportMs >= kReportMs) {
    lastReportMs = now;
    for (uint8_t i = 0; i < kDetectorCount; i++) printOcc(detectors[i]);
  }
}

// Returns the value of one hex digit, or -1 if the character is not hex.
int hexValue(uint8_t c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  return -1;
}

// Validates a 12-character payload and writes the 10-character uppercase ID to outId (kIdChars + 1 bytes).
bool decodeFrame(const uint8_t *data, char *outId) {
  uint8_t x = 0;
  for (uint8_t i = 0; i < 5; i++) {
    int hi = hexValue(data[2 * i]);
    int lo = hexValue(data[2 * i + 1]);
    if (hi < 0 || lo < 0) return false;
    x ^= (uint8_t)((hi << 4) | lo);
  }
  int ckHi = hexValue(data[10]);
  int ckLo = hexValue(data[11]);
  if (ckHi < 0 || ckLo < 0) return false;
  if (x != (uint8_t)((ckHi << 4) | ckLo)) return false;
  for (uint8_t i = 0; i < kIdChars; i++) {
    uint8_t c = data[i];
    if (c >= 'a' && c <= 'f') c = c - 'a' + 'A';
    outId[i] = (char)c;
  }
  outId[kIdChars] = '\0';
  return true;
}

// Reports a tag unless it is a repeat of the one read moments ago. Every read of a tag still in range
// extends the hold, so a card held at the reader gives exactly one TAG line.
void handleTag(const char *id, unsigned long now) {
  bool repeat = haveLastTag && strcmp(id, lastTag) == 0 && now - lastTagMs < kRepeatHoldMs;
  strcpy(lastTag, id);
  lastTagMs = now;
  haveLastTag = true;
  if (!repeat) {
    Serial.print(F("TAG "));
    Serial.println(id);
  }
}

void pollReader(unsigned long now) {
  while (RFID_SERIAL.available() > 0) {
    uint8_t c = (uint8_t)RFID_SERIAL.read();
    if (c == kStx) {
      inFrame = true;
      frameLen = 0;
      continue;
    }
    if (!inFrame) continue;
    if (c == kEtx) {
      inFrame = false;
      if (frameLen != kPayloadChars) {
        Serial.println(F("ERR frame_length"));
      } else {
        char id[kIdChars + 1];
        if (decodeFrame(frame, id)) handleTag(id, now);
        else Serial.println(F("ERR checksum"));
      }
      frameLen = 0;
      continue;
    }
    if (c == '\r' || c == '\n') continue;   // some reader variants add a line end inside the frame
    if (frameLen >= kPayloadChars) {
      inFrame = false;
      frameLen = 0;
      Serial.println(F("ERR frame_overflow"));
      continue;
    }
    frame[frameLen++] = c;
  }
}

void applyLamp() {
  bool green = (mode == GREEN_ON) || (mode == GREEN_FLASH && flashLit);
  bool red = (mode == RED_ON) || (mode == RED_FLASH && flashLit);
  digitalWrite(kGreenPin, green ? HIGH : LOW);
  digitalWrite(kRedPin, red ? HIGH : LOW);
  digitalWrite(kYellowPin, mode == YELLOW_ON ? HIGH : LOW);
}

void setMode(Mode next) {
  mode = next;
  flashLit = true;  // a flash starts lit
  lastToggleMs = millis();
  applyLamp();
}

void tickLamp(unsigned long now) {
  if ((mode == RED_FLASH || mode == GREEN_FLASH) && now - lastToggleMs >= kFlashMs) {
    lastToggleMs = now;
    flashLit = !flashLit;
    applyLamp();
  }
  if ((mode == GREEN_ON || mode == GREEN_FLASH || mode == RED_ON || mode == YELLOW_ON) &&
      now - lastLetterMs >= kWatchdogMs) {
    setMode(RED_FLASH);   // no letter for a while: the Pi may be gone, so show unknown
    Serial.println(F("WATCHDOG flash"));
  }
}

void applyBar() {
  for (uint8_t i = 0; i < kBarCount; i++) {
    bool on;
    if (barUnknown) on = (i == 0) && barFlashLit;
    else on = i < barLit && !(barBlink && i + 1 == barLit && !barFlashLit);
    digitalWrite(kBarPins[i], on ? HIGH : LOW);
  }
}

void setBar(bool unknown, uint8_t lit, bool blink) {
  bool same = unknown == barUnknown && (unknown || (lit == barLit && blink == barBlink));
  barUnknown = unknown;
  barLit = lit;
  barBlink = blink;
  if (!same) {
    barFlashLit = true;   // a blink starts lit
    barToggleMs = millis();
  }
  applyBar();
}

void tickBar(unsigned long now) {
  unsigned long period = barUnknown ? kBarUnknownMs : kBarBlinkMs;
  if ((barUnknown || (barBlink && barLit > 0)) && now - barToggleMs >= period) {
    barToggleMs = now;
    barFlashLit = !barFlashLit;
    applyBar();
  }
  if (!barUnknown && now - lastBarMs >= kBarWatchdogMs) {
    setBar(true, 0, false);   // the Pi stopped sending: never show a stale temperature
    Serial.println(F("WATCHDOG bar"));
  }
}

// One bar letter: 'a'..'m' steady, 'n'..'y' top blinking, 'z' unknown.
void handleBar(uint8_t c) {
  lastBarMs = millis();
  if (c == 'z') {
    setBar(true, 0, false);
    Serial.println(F("OK bar unknown"));
    return;
  }
  bool blink = c >= 'n';
  uint8_t lit = blink ? c - 'n' + 1 : c - 'a';
  setBar(false, lit, blink);
  Serial.print(F("OK bar "));
  Serial.print(lit);
  if (blink) Serial.print(F(" blink"));
  Serial.println();
}

void printBad(uint8_t c) {
  const char digits[] = "0123456789ABCDEF";
  Serial.print(F("BAD 0x"));
  Serial.print(digits[c >> 4]);
  Serial.println(digits[c & 0x0F]);
}

void pollPi() {
  while (Serial.available() > 0) {
    uint8_t c = (uint8_t)Serial.read();
    switch (c) {
      case 'G': lastLetterMs = millis(); setMode(GREEN_ON); Serial.println(F("OK green")); break;
      case 'R': lastLetterMs = millis(); setMode(RED_ON); Serial.println(F("OK red")); break;
      case 'F': lastLetterMs = millis(); if (mode != RED_FLASH) setMode(RED_FLASH); Serial.println(F("OK flash")); break;
      case 'B': lastLetterMs = millis(); if (mode != GREEN_FLASH) setMode(GREEN_FLASH); Serial.println(F("OK blink")); break;
      case 'Y': lastLetterMs = millis(); setMode(YELLOW_ON); Serial.println(F("OK yellow")); break;
      case 'O': lastLetterMs = millis(); setMode(DARK); Serial.println(F("OK dark")); break;
      case '?': Serial.println(kHello); break;
      case '\n':
      case '\r':
      case ' ': break;
      default:
        if (c >= 'a' && c <= 'z') handleBar(c);
        else printBad(c);
        break;
    }
  }
}

void setup() {
  pinMode(kGreenPin, OUTPUT);
  pinMode(kRedPin, OUTPUT);
  pinMode(kYellowPin, OUTPUT);
  for (uint8_t i = 0; i < kBarCount; i++) pinMode(kBarPins[i], OUTPUT);
  setBar(true, 0, false);   // at power-up the bar is unknown: LED 1 slow-blinking
  setMode(RED_FLASH);   // at power-up the state is unknown: red flashing until the Pi says otherwise

  unsigned long now = millis();
  for (uint8_t i = 0; i < kDetectorCount; i++) {
    Detector &d = detectors[i];
    pinMode(d.pin, INPUT_PULLUP);
    d.occupied = readOccupied(d);
    d.rawLast = d.occupied;
    d.rawSinceMs = now;
  }
  lastReportMs = now;
  lastLetterMs = now;

  Serial.begin(kUsbBaud);
  RFID_SERIAL.begin(kReaderBaud);
  pinMode(kRfidRxPin, INPUT_PULLUP);   // idle high with the reader unplugged, so noise is not read as frames
  Serial.println(kHello);
  for (uint8_t i = 0; i < kDetectorCount; i++) printOcc(detectors[i]);
}

void loop() {
  unsigned long now = millis();
  tickLamp(now);
  tickBar(now);
  pollDetectors(now);
  pollReader(now);
  pollPi();
}
