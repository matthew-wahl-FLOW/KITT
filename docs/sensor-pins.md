# Reassigning sensor pins (design only)

**Status: design, 2026-12-11. Nothing here is built.** KITT LINK shows where each sensor is wired
(Sensors tab, "Where this sensor is used"), but it cannot change a pin. This page sets out what an
admin-mode pin change would have to respect, so the feature can be built later without weakening
anything. It is not a procedure to follow today.

## Rules that do not change

- **KITT LINK never writes to a board.** It stays view-only (`tests/unit/test_link_monitor.py`,
  `VIEWER_MODULES`). A pin change made in KITT LINK only edits the Pi's pin table and prepares the
  next firmware. The board is changed by reflashing it, outside KITT LINK.
- **The firmware is the source of the pin map.** What a board does with a pin is what its sketch
  says: the CSB1's `myAutomation.ino` and `myConfig.h`, and the Mega's sketch (`kitt_mega`; its pin map
  is in `firmware/arduino/kitt_mega/README.md`). A pin table on the Pi that disagrees with the flashed firmware is wrong,
  not the firmware.
- **No runtime pin definitions.** DCC-EX can define sensors, turnouts and outputs over the serial
  link (`<S id vpin pullup>`, `<T id ...>`, `<Z id vpin iflag>`), but those definitions live in the
  CSB1's RAM and are lost on every restart. Saving them with `<E>` (EEPROM) is blocked in KITT
  (`dccex_serial.py` `ALLOWED_PATTERNS` does not allow it, and the Throttle window's debug mode
  refuses `<E>`). A layout that works only until the next power cut is not allowed. So pins are
  never set this way, in any mode.

## One KITT pin table

A single file on the Pi, for example `hardware/wiring/pins.toml`, lists every pin KITT uses, one
row per pin:

| Field | Meaning |
|---|---|
| `board` | `csb1` or `mega` (later: more boards) |
| `pin` | the board's pin number, or the CSB1 VPIN |
| `sensor` | the sensor id as on the Sensors tab (`occ:B1`, `turnout:T1`, `device:ir`) |
| `kind` | `digital-in`, `digital-out`, `analog-in`, `serial-rx`, `serial-tx`, `pwm`, `i2c` |
| `pullup` | true or false, for inputs |
| `firmware` | the sketch and constant that must match (`kitt_mega detectors[] B1`) |
| `commissioned` | the date the commissioning test last passed for this sensor, or empty |

`kitt-system.toml` (the drawings) and the sketches would be checked against this table, so the
wiring drawing, the firmware and the Sensors tab cannot disagree without a test failing.

### Validation before anything is saved

A change is refused, with the reason, when:

- the pin is already used on that board (**duplicate**), unless the other row is removed in the same change;
- the pin is **reserved** on that board: on the Mega, pins 0 and 1 (USB serial), 17 (Serial2 RX, the
  RFID reader), 20 and 21 (I2C), and any pin the sketch claims for itself; on the CSB1, the motor shield's
  pins and VPINs already given to another sensor or turnout;
- the pin cannot do the job (**wrong type**): an analog input on a digital-only pin, PWM on a pin
  without it, an interrupt-driven input on a pin without an interrupt;
- the sensor id is not on the Sensors tab, or the board is not in `kitt-system.toml`;
- admin mode has re-locked since the change was started (checked again on save, as for every admin change).

## How a change would flow

1. **Admin mode** (typed `admin` in the Console). On the Sensors tab, pick a sensor and choose a
   new pin. KITT LINK shows what else uses that pin and every file that names the sensor (the
   where-used index).
2. **Validate** as above. Nothing is saved if any check fails.
3. **Save and audit.** The pin table is written atomically, and the change is logged to
   `services/data/admin_audit.jsonl` with who, when, before and after. If the audit line cannot be
   written, the change is undone (the same rule as every admin change).
4. **Prepare the firmware.** KITT shows the lines of the sketch that must change (for a Mega pin, the
   pin constant; for a CSB1 sensor, the `SENSOR_` alias or `occupancy_sensor` in `map.toml`). It
   may write a candidate sketch file in the repository for review. It never flashes it.
5. **Reflash outside KITT LINK**, with the layout stopped and track power off: the Arduino IDE or
   `arduino-cli` for the Mega, the EX-Installer or the IDE for the CSB1.
6. **Until it is commissioned, the sensor counts as unknown.** The Sensors tab marks it "pin changed,
   not commissioned"; occupancy logic treats its block as UNKNOWN, so manual driving gets a warning
   and anything automatic refuses to use the block (owner decisions of 2026-12-11).
7. **Re-run the commissioning test for each changed sensor**: trigger it at its place on the layout
   and check that the Sensors tab shows the change on the expected sensor, and only that one (the
   written procedure now; an admin wizard later). Record the date in `commissioned`.

## What stays out of scope

- Changing a pin while trains run, or without reflashing.
- Any path from KITT LINK to a serial port.
- Pins for outputs that move things (turnout motors, the lift, the elevator): the same table can list
  them, but each also needs its own safety review (IR foul checks for turnouts, limit switches for the
  lift and elevator) before it is wired.
