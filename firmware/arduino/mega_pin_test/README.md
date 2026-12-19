# mega_pin_test: bench test for the KITT Arduino Mega

A bench sketch that checks the Mega 2560 and its sensor shield pin by pin. It was written after the
2026-12-15 track fault, when 120 V reached the rails and damaged the Pi and the motor drivers. Use it
whenever the Mega may have been damaged.

**This sketch replaces `kitt_mega` while it is on the board.** Re-flash `firmware/arduino/kitt_mega`
when the test is done. Until then the Pi gets no `READY`, `OCC` or lamp replies from the Mega.

## Running it

1. Unplug the Mega from the Pi. Unplug everything from the shield (lamp LEDs on D31 to D33, the BD20
   lead on D24, anything else). The shield itself can stay on.
2. Plug the Mega into a PC over USB.
3. In the Arduino IDE, open `mega_pin_test.ino`, pick **Arduino Mega or Mega 2560** and its COM port,
   and upload. With `arduino-cli`:
   ```
   arduino-cli compile --fqbn arduino:avr:mega:cpu=atmega2560 firmware/arduino/mega_pin_test
   arduino-cli upload -p COM5 --fqbn arduino:avr:mega:cpu=atmega2560 firmware/arduino/mega_pin_test
   ```
   (use the Mega's own port in place of `COM5`, or `/dev/ttyACM0` on the Pi with `mega_feed` stopped).
4. Open the Serial Monitor at 115200 baud. Type a command letter and press Enter.

| Command | Wiring needed | What it does |
|---|---|---|
| `a` | none | Auto test of D2 to D53 and A0 to A15, plus the 5 V supply reading. Prints PASS or FAIL per pin |
| `b` | LEDs with resistors on any S and G pairs | Every pin that passed blinks together at 1 Hz |
| `w` | one LED with a resistor | One pin blinks at a time. Enter steps to the next pin, `b` goes back, `q` quits |
| `c` | LEDs on D34, D35, D36 | Chase: one LED at a time, 100 ms each, repeating |
| `d [N]` | LEDs on D34 to D36, servo on pin N (default 9) | The chase plus the servo swinging end to end at full speed, both continuous |
| `p` | an LED on a PWM pin | D2 to D13 and D44 to D46 fade up and down together |
| `s N` | servo on pin N | Servo sweeps slowly from end to end |
| `u` | jumpers D18 to D19, D16 to D17, D14 to D15 | Loopback test of Serial1, Serial2 and Serial3 |
| `v` | none | 5 V supply reading (internal 1.1 V reference, about plus or minus 10 %) |
| `h` | none | Command list |

Any key stops `b`, `c`, `d`, `p` and `s`. Servo wiring on a shield header: brown to G, red to V,
yellow to S. On USB power use a small servo (SG90 class).

## What the auto test checks

For each pin, with nothing connected:

1. **Pull-up:** with the internal pull-up on, the pin reads HIGH. A LOW reading means the pin is
   shorted to ground or something is still plugged into it.
2. **Drive:** driven as an output, the pin reads back HIGH and then LOW.
3. **ADC (A0 to A15):** `analogRead` sees the driven HIGH (above 1000), the driven LOW (below 25) and
   the pull-up (above 900).
4. **Shorts:** with the pin driven LOW, no other pulled-up pin reads LOW.

D0 and D1 are the USB serial link. If the upload works and the menu prints, they work.

A drive failure or a pin-to-pin short means the pin or its trace is damaged; don't use that pin. A
pin that fails only the pull-up check is safe to drive, so `b`, `w` and `p` still include it.

## Known results

- **D13** fails only the pull-up check on the KITT Mega. The likely cause is the onboard L LED loading
  the pin (not confirmed). D13 drives normally and `kitt_mega` does not use it.
- **D20 and D21** have 10 kΩ pull-ups on a genuine Mega. They pass.

## Result on 2026-12-16

Run after the 2026-12-15 track fault: 67 of 68 pins pass (D13 as above), no pin-to-pin shorts, all 16
ADC channels in range. The LED chase and a small servo on D9 ran with no resets. The BD20 detector on
block B1 was not tested; it is wired to the rails and needs its own check once track power is back.
