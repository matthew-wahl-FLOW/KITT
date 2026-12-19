// kitt_mega.ino
// KITT's one sketch for the Arduino Mega 2560 on /dev/ttyACM0 (version 2). It does four jobs at once:
//   * block occupancy from the NCE BD20 detector(s)            -> "OCC" lines
//   * tag reads from the Grove 125 kHz RFID reader             -> "TAG" / "ERR" lines
//   * the track-power lamp, driven by one letter from the Pi   <- "G" "B" "R" "F" "Y" "O"
//   * the Pi temperature bar (a PCA9685 LED board), one letter <- "a" .. "z"  (version 2)
//   * the block occupancy lights (a PCA9685 LED board), a line  <- "L" + 12 digits  (version 2)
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
//   20, 21  I2C SDA, SCL -> the PCA9685 LED boards (hut-0 pin map, owner-approved 2026-12-12)
//   5       -> OE of the temperature bar's PCA9685 (0x43). Pull-up to the board's VDD at the board: HIGH = dark.
//   4       -> OE of the block lights' PCA9685 (0x46). Same pull-up. Channels 0..11: lights 2, 3 of B1..B6
//           (sourced), 12, 13: light 4 "Pi lost" (sourced), 14, 15: light 5 "Mega lost" (self-flashing LEDs,
//           SUNK on purpose: lit when the board is not driven, dark while kitt_mega holds them HIGH).
//           Bar LED 1..10 on channels 0..9 (10, 11 spare): channel -> 470 ohm-1 kohm -> LED -> GND (sourced).
// Not used here, reserved by the hut-0 map: 2 (DCC in), 46 (servo board's OE), A13
// (turnout lights' OE), 18, 19 (Serial1). Nothing here connects to a rail, the EX-CSB1 or the track.
//
// USB serial, 115200 baud, one line per message (lines end "\r\n").
// Mega -> Pi:
//   READY kitt_mega 2 occ B1:24 rfid serial2:17 lamp 33,32,31 bar 0,1,2,3,4,5,6,7,8,9,10,11 bar_board 0x43 bar_oe 5
//         lights 0x46:0,...,0x46:11 pilost 0x46:12,0x46:13 megalost 0x46:14,0x46:15 lights_oe 4   (one line)
//                                        at start-up, and in reply to "?" (the bar's channels, LED 1 first)
//   OCC B1 OCCUPIED | OCC B1 CLEAR       after a change (debounced 50 ms), and every block once a second
//   TAG 0A1B2C3D4E                       one line per tag read (the same tag within 1.5 s is one read)
//   ERR frame_length | ERR checksum | ERR frame_overflow    a bad frame from the RFID reader
//   OK green | OK blink | OK red | OK flash | OK yellow | OK dark   reply to each lamp letter
//   WATCHDOG flash                       the lamp went to red flashing: no letter for 3 s
//   OK bar <n> | OK bar <n> blink | OK bar unknown    reply to each bar letter
//   WATCHDOG bar                         the bar went to unknown: no bar letter for 5 s
//   FAULT bar i2c 0x43 <reason>          the bar's board stopped answering: its OE is let go (dark); retried each second
//   OK bar i2c 0x43                      the bar's board answers again (after a FAULT line)
//   OK lights <12 digits>                reply to a good block-lights line
//   WATCHDOG lights                      no good block-lights line for 5 s: every light unknown, light 4 blinks
//   BAD lights                           a block-lights line that was not exactly "L" + 12 digits 0-3 + line end
//   FAULT lights i2c 0x46 <reason> / OK lights i2c 0x46   the block lights' board stopped / answers again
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
//   L<12 digits>\n   block lights 2 and 3 of B1..B6 in order (B1 light 2, B1 light 3, B2 light 2, ...):
//            0 off, 1 steady, 2 fast blink (0.25 s), 3 unknown (0.1 s wink every 2 s). Applied only if all 12
//            digits and the line end arrive within 50 ms; anything else prints "BAD lights" and changes nothing.
// Watchdog: while green (steady or blinking), red or yellow is lit and no lamp letter has arrived for 3 s,
//   the lamp goes to red flashing and the Mega prints "WATCHDOG flash". The Pi repeats its letter every second.
// Bar watchdog: no bar letter for 5 s while the bar shows a level: unknown, and "WATCHDOG bar".
// Version 1's lines are unchanged, apart from the READY line's version and "bar" pins.
//
// The line formats are the ones the single-purpose sketches printed, so the Pi's readers keep working,
// with one change: a bad lamp command is "BAD 0xNN", not "ERR", so it is never shown as an RFID reader error.

#include <string.h>
#include <Wire.h>

// ---- identity -----------------------------------------------------------------------------------
const char kHello[] =
    "READY kitt_mega 2 occ B1:24 rfid serial2:17 lamp 33,32,31 bar 0,1,2,3,4,5,6,7,8,9,10,11 bar_board 0x43 bar_oe 5"
    " lights 0x46:0,0x46:1,0x46:2,0x46:3,0x46:4,0x46:5,0x46:6,0x46:7,0x46:8,0x46:9,0x46:10,0x46:11"
    " pilost 0x46:12,0x46:13 megalost 0x46:14,0x46:15 lights_oe 4";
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
// ---- PCA9685 LED boards (I2C) ------------------------------------------------------------------
// Every LED is SOURCED (channel -> resistor -> LED -> GND). A PCA9685 drives its outputs LOW at power-up and while
// its OE is high (MODE2 OUTNE=00, NXP datasheet Rev. 4, Table 11), so a board the Mega does not drive is DARK.
// The Mega writes every channel first and only then pulls OE low; if the board stops answering, OE is let go.
const uint8_t kPcaMode1 = 0x00;
const uint8_t kPcaMode2 = 0x01;
const uint8_t kPcaLed0 = 0x06;           // LED0_ON_L; each channel has 4 registers
const uint8_t kMode1Run = 0x20;          // register auto-increment on, oscillator on (SLEEP 0), all-call off
const uint8_t kMode2SourcedDark = 0x04;  // totem-pole, not inverted, OUTNE=00: outputs LOW (dark) while OE is high
const unsigned long kI2cTimeoutUs = 3000;   // a stuck bus never stalls the loop (OCC must keep coming)
const unsigned long kBoardRetryMs = 1000;
const unsigned long kBoardCheckMs = 1000;   // read MODE1 this often: a board that lost power comes back asleep
const uint8_t kMode1Check = 0x30;           // AI and SLEEP: must read as kMode1Run's 0x20
const uint8_t kErrBoardReset = 6;           // our own code: the board answered but had lost its settings

struct LedBoard {
  const char *name;     // in FAULT / OK lines
  uint8_t addr;
  uint8_t oePin;        // HIGH = outputs off (dark)
  uint8_t mode2;        // from the board's wiring and the state it must show when not driven
  bool ok;              // the board took the last write
  bool faultSaid;       // a FAULT line was printed for the current failure
  uint16_t want;        // channels that should be on
  uint16_t have;        // channels as last written (while ok)
  unsigned long retryMs;
  unsigned long checkMs;
};

const uint8_t kBarAddr = 0x43;          // the temperature bar's PCA9685 (hut-0 pin map)
const uint8_t kBarOePin = 5;            // its OE: HIGH = dark
const uint8_t kBarCount = 12;           // bar positions = channels 0..11, LED 1 first (10 fitted, 10 and 11 spare)
LedBoard barBoard = {"bar", kBarAddr, kBarOePin, kMode2SourcedDark, false, false, 0, 0, 0, 0};

// ---- block occupancy lights (owner-approved meanings, docs/block-lights.md) ------------------------
const uint8_t kLightsAddr = 0x46;
const uint8_t kLightsOePin = 4;
const uint8_t kLightCount = 12;             // lights 2 and 3 of six blocks, channels 0..11
const uint8_t kPiLostMask = 0x30;           // in the high byte: channels 12, 13 (light 4, sourced)
const uint16_t kMegaLostBits = 0xC000;      // channels 14, 15 (light 5, sunk): HIGH keeps them dark
const unsigned long kLightsWatchdogMs = 5000;
const unsigned long kLightsLineMs = 50;     // a whole "L" line must arrive within this
// Channels 14, 15 are sunk on purpose: MODE2 OUTNE=00 drives every output LOW at power-up and while OE is high,
// which leaves the sourced lights dark and lights light 5. So the defaults suit this board too.
LedBoard lightsBoard = {"lights", kLightsAddr, kLightsOePin, kMode2SourcedDark, false, false, 0, 0, 0, 0};

uint8_t lightState[kLightCount];            // 0 off, 1 steady, 2 fast blink, 3 unknown
bool piLost = false;                        // the lights' watchdog fired: light 4 blinks
unsigned long lastLightsMs = 0;
int8_t lightsLen = -1;                      // digits read of an "L" line in progress, -1 = none
char lightsBuf[kLightCount];
unsigned long lightsStartMs = 0;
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
  uint16_t want = 0;
  for (uint8_t i = 0; i < kBarCount; i++) {
    bool on;
    if (barUnknown) on = (i == 0) && barFlashLit;
    else on = i < barLit && !(barBlink && i + 1 == barLit && !barFlashLit);
    if (on) want |= (uint16_t)1 << i;
  }
  barBoard.want = want;   // written to the board by tickBoard()
}

void tickLights(unsigned long now) {
  if (!piLost && now - lastLightsMs >= kLightsWatchdogMs) {
    for (uint8_t i = 0; i < kLightCount; i++) lightState[i] = 3;   // never a stale picture
    piLost = true;
    Serial.println(F("WATCHDOG lights"));
  }
  if (lightsLen >= 0 && now - lightsStartMs > kLightsLineMs) {
    lightsLen = -1;                                                // a line that stopped half way
    Serial.println(F("BAD lights"));
  }
  uint16_t want = kMegaLostBits;
  bool fast = (now / 250) % 2 == 0;
  bool wink = now % 2000 < 100;
  for (uint8_t i = 0; i < kLightCount; i++) {
    uint8_t st = lightState[i];
    if (st == 1 || (st == 2 && fast) || (st == 3 && wink)) want |= (uint16_t)1 << i;
  }
  if (piLost && (now / 500) % 2 == 0) want |= (uint16_t)kPiLostMask << 8;
  lightsBoard.want = want;
}

void applyLights() {
  for (uint8_t i = 0; i < kLightCount; i++) lightState[i] = lightsBuf[i] - '0';
  lastLightsMs = millis();
  piLost = false;
  Serial.print(F("OK lights "));
  for (uint8_t i = 0; i < kLightCount; i++) Serial.print(lightsBuf[i]);
  Serial.println();
}

// One byte of an "L" line. Returns false if the byte ended the line badly and must be read as a command.
bool lightsByte(uint8_t c) {
  if (lightsLen < kLightCount && c >= '0' && c <= '3') {
    lightsBuf[lightsLen++] = (char)c;
    return true;
  }
  bool lineEnd = c == '\n' || c == '\r';
  if (lightsLen == kLightCount && lineEnd) {
    lightsLen = -1;
    applyLights();
    return true;
  }
  lightsLen = -1;
  Serial.println(F("BAD lights"));
  return lineEnd;   // a line end is used up; any other byte is read as a command
}

void printHex2(uint8_t v) {
  const char digits[] = "0123456789ABCDEF";
  Serial.print(digits[v >> 4]);
  Serial.print(digits[v & 0x0F]);
}

uint8_t pcaWrite(uint8_t addr, uint8_t reg, const uint8_t *data, uint8_t n) {
  Wire.beginTransmission(addr);
  Wire.write(reg);
  Wire.write(data, n);
  return Wire.endTransmission();   // 0 = acknowledged
}

// Reads one register into *value. Returns 0 if the board answered.
uint8_t pcaRead(uint8_t addr, uint8_t reg, uint8_t *value) {
  Wire.beginTransmission(addr);
  Wire.write(reg);
  uint8_t err = Wire.endTransmission(false);
  if (err) return err;
  if (Wire.requestFrom(addr, (uint8_t)1) != 1) return 2;
  *value = Wire.read();
  return 0;
}

uint8_t pcaChannel(const LedBoard &b, uint8_t ch, bool on) {
  // Full ON: LEDn_ON_H bit 4. Full OFF: LEDn_OFF_H bit 4 (it wins over full ON).
  uint8_t regs[4] = {0, (uint8_t)(on ? 0x10 : 0x00), 0, (uint8_t)(on ? 0x00 : 0x10)};
  return pcaWrite(b.addr, kPcaLed0 + 4 * ch, regs, 4);
}

void printBoard(const __FlashStringHelper *word, const LedBoard &b) {
  Serial.print(word);
  Serial.print(b.name);
  Serial.print(F(" i2c 0x"));
  printHex2(b.addr);
}

void boardFault(LedBoard &b, uint8_t err) {
  digitalWrite(b.oePin, HIGH);    // dark: a board the Mega cannot reach must not keep a stale picture
  b.ok = false;
  b.retryMs = millis();
  if (!b.faultSaid) {
    printBoard(F("FAULT "), b);
    if (err == 2) Serial.println(F(" no_answer"));
    else if (err == 3) Serial.println(F(" refused"));
    else if (err == 5) Serial.println(F(" timeout"));
    else if (err == kErrBoardReset) Serial.println(F(" reset"));
    else Serial.println(F(" bus_error"));
    b.faultSaid = true;
  }
}

// (Re)start a board: configure it and write every channel, and only then enable its outputs.
void boardStart(LedBoard &b) {
  uint8_t mode1 = kMode1Run;
  uint8_t err = pcaWrite(b.addr, kPcaMode1, &mode1, 1);
  if (!err) err = pcaWrite(b.addr, kPcaMode2, &b.mode2, 1);
  for (uint8_t ch = 0; !err && ch < 16; ch++) err = pcaChannel(b, ch, b.want & ((uint16_t)1 << ch));
  if (err) {
    boardFault(b, err);
    return;
  }
  b.have = b.want;
  b.ok = true;
  digitalWrite(b.oePin, LOW);
  if (b.faultSaid) {
    printBoard(F("OK "), b);
    Serial.println();
    b.faultSaid = false;
  }
}

// Write the channels that changed; retry a board that stopped answering once a second.
void tickBoard(LedBoard &b, unsigned long now) {
  if (!b.ok) {
    if (now - b.retryMs >= kBoardRetryMs) {
      b.retryMs = now;
      boardStart(b);
    }
    return;
  }
  if (now - b.checkMs >= kBoardCheckMs) {
    b.checkMs = now;
    uint8_t mode1 = 0;
    uint8_t err = pcaRead(b.addr, kPcaMode1, &mode1);
    if (!err && (mode1 & kMode1Check) != (kMode1Run & kMode1Check)) err = kErrBoardReset;   // lost power?
    if (err) {
      boardFault(b, err);                // say so, and dark meanwhile
      if (err == kErrBoardReset) boardStart(b);   // it answers: set it up and rewrite every channel now
      return;
    }
  }
  uint16_t changed = b.want ^ b.have;
  for (uint8_t ch = 0; changed != 0 && ch < 16; ch++) {
    uint16_t bit = (uint16_t)1 << ch;
    if (!(changed & bit)) continue;
    uint8_t err = pcaChannel(b, ch, b.want & bit);
    if (err) {
      boardFault(b, err);
      return;
    }
    b.have ^= bit;
    changed &= ~bit;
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
    if (lightsLen >= 0 && lightsByte(c)) continue;
    if (c == 'L') {
      lightsLen = 0;
      lightsStartMs = millis();
      continue;
    }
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
  digitalWrite(barBoard.oePin, HIGH);   // dark until the board has been written (the pull-up already holds it)
  pinMode(barBoard.oePin, OUTPUT);
  digitalWrite(lightsBoard.oePin, HIGH);   // block lights dark, light 5 flashing, until the board is written
  pinMode(lightsBoard.oePin, OUTPUT);
  for (uint8_t i = 0; i < kLightCount; i++) lightState[i] = 3;   // power-up: every light unknown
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

  Wire.begin();
  Wire.setWireTimeout(kI2cTimeoutUs, true);   // reset the bus on a timeout rather than hang
  tickLights(millis());                       // channel picture first: light 5 held dark, lights unknown
  boardStart(barBoard);                       // a missing board prints one FAULT line and is retried
  boardStart(lightsBoard);
}

void loop() {
  unsigned long now = millis();
  tickLamp(now);
  tickBar(now);
  tickBoard(barBoard, now);
  tickLights(now);
  tickBoard(lightsBoard, now);
  pollDetectors(now);
  pollReader(now);
  pollPi();
}
