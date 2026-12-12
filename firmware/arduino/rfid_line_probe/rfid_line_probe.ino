// rfid_line_probe.ino
// Watches both reader signal wires as plain digital inputs and counts every
// level change. It sees any activity, whatever the baud rate or mode
// (UART or Wiegand), including pulses too fast for a multimeter.
//
// Wiring (Grove 125 kHz reader to the MEGA Sensor Shield):
//   reader black  (GND) -> G
//   reader red    (VCC) -> V
//   reader yellow       -> S of port 17
//   reader white        -> S of port 19   (NOT a G pin)
//
// Every second it prints, for each wire:
//   idle   = level most of the time (HIGH is normal for an idle UART line;
//            LOW all the time means grounded or shorted)
//   edges  = number of level changes (0 = nothing sent)
//   minLow = shortest LOW pulse in microseconds (about 104 us = 9600 baud)

const unsigned long kUsbBaud = 115200;
const unsigned long kWindowMs = 1000;

struct LineStats {
  uint8_t last;
  unsigned long edges;
  unsigned long lowSamples;
  unsigned long samples;
  unsigned long lowStartUs;
  unsigned long minLowUs;
};

LineStats yellow;
LineStats white;

void resetStats(LineStats &s, uint8_t level) {
  s.last = level;
  s.edges = 0;
  s.lowSamples = 0;
  s.samples = 0;
  s.lowStartUs = micros();
  s.minLowUs = 0xFFFFFFFFUL;
}

inline void sample(LineStats &s, uint8_t level, unsigned long nowUs) {
  s.samples++;
  if (!level) {
    s.lowSamples++;
  }
  if (level != s.last) {
    s.edges++;
    if (!level) {
      s.lowStartUs = nowUs;             // falling edge: LOW pulse starts
    } else {
      unsigned long width = nowUs - s.lowStartUs;  // rising edge: LOW pulse ends
      if (width < s.minLowUs) {
        s.minLowUs = width;
      }
    }
    s.last = level;
  }
}

void report(const __FlashStringHelper *name, const LineStats &s) {
  Serial.print(name);
  Serial.print(F(" idle="));
  Serial.print((s.lowSamples * 2 > s.samples) ? F("LOW ") : F("HIGH"));
  Serial.print(F(" edges="));
  Serial.print(s.edges);
  Serial.print(F(" minLow="));
  if (s.minLowUs == 0xFFFFFFFFUL) {
    Serial.print('-');
  } else {
    Serial.print(s.minLowUs);
    Serial.print(F("us"));
  }
}

void setup() {
  Serial.begin(kUsbBaud);
  pinMode(17, INPUT_PULLUP);   // PH0
  pinMode(19, INPUT_PULLUP);   // PD2
  Serial.println(F("READY rfid_line_probe: yellow on pin 17, white on pin 19"));
}

void loop() {
  // Port registers are read directly so the loop samples every few microseconds.
  resetStats(yellow, (PINH & _BV(PH0)) ? 1 : 0);
  resetStats(white, (PIND & _BV(PD2)) ? 1 : 0);

  unsigned long startMs = millis();
  while (millis() - startMs < kWindowMs) {
    unsigned long nowUs = micros();
    sample(yellow, (PINH & _BV(PH0)) ? 1 : 0, nowUs);
    sample(white, (PIND & _BV(PD2)) ? 1 : 0, nowUs);
  }

  report(F("yellow(17)"), yellow);
  Serial.print(F("  |  "));
  report(F("white(19)"), white);
  Serial.println();
}
