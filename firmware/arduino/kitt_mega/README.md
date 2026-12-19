# kitt_mega: KITT's one Arduino Mega sketch

Arduino C++ for the Arduino Mega 2560 on `/dev/ttyACM0`. Version 2 does four jobs at once:

- **block occupancy** from the NCE BD20 detector on block B1 (`OCC` lines);
- **tag reads** from the Seeed Grove 125 kHz RFID reader (`TAG` / `ERR` lines);
- **the track-power lamp**, driven by single letters from the Pi;
- **the block occupancy lights** (version 2): lights 2-5 of B1-B6 on a PCA9685 LED board (I2C 0x46), driven by one
  line from the Pi (`docs/block-lights.md`);
- **the Pi temperature bar** (version 2), 10 LEDs on a PCA9685 LED board (I2C 0x43), driven by single lowercase letters
  from the Pi (`docs/pi-temp-bar.md`).

It replaces three single-purpose sketches that each needed the whole Mega: `mega_io` (lamp + BD20),
`bd20_occupancy` and `rfid_reader_mega`. Its lines use the same formats as those sketches, so the Pi's readers
needed no change, apart from one: a bad lamp command now prints `BAD 0xNN` instead of `ERR`, so it is never
shown as an RFID reader error.

## Pin map

| Pin | Direction | Connected to | Notes |
|---|---|---|---|
| 0, 1 | USB | the Pi | USB serial, 115200 baud |
| 17 (RX2) | in, pull-up | RFID reader TX (yellow wire) | Serial2, 9600 baud. The pull-up keeps it quiet with no reader plugged in |
| 16 (TX2) | (out) | not connected | claimed by Serial2; the reader is never sent anything |
| 24 | in, pull-up | BD20 OUT, block B1 (west curve) | open collector: LOW = occupied |
| 31 | out | 220 Ω → yellow LED → GND | track short (nothing sends it yet) |
| 32 | out | 220 Ω → red LED → GND | track power off / unknown |
| 33 | out | 220 Ω → green LED → GND | track power on |
| 20, 21 | I2C | SDA, SCL → the PCA9685 LED boards | owner-approved hut-0 pin map (2026-12-12) |
| 5 | out | OE of the temperature bar's PCA9685 (`kBarOePin`) | LOW = lit, HIGH = dark. Pull-up to the board's VDD **at the board** |
| 4 | out | OE of the block lights' PCA9685 (`kLightsOePin`) | the same; HIGH also lights light 5 ("Mega lost") |
| 18, 19 | | **kept free** | Serial1 (RS-485 on later huts). PR 62's `rfid_reader_mega` read the reader on pin 19 |
| 2, 46, A13 | | **not used here** | hut-0 map: DCC in, the servo board's OE, the turnout lights' OE |

**Temperature bar board (PCA9685 at `kBarAddr` = 0x43).** Channels 0–9 are bar LEDs 1–10, LED 1 first:
2 blue, 2 green, 3 yellow, 3 red. Channels 10 and 11 are spare positions, and 12–15 are unused. Every LED is
**sourced**: channel → resistor → LED → GND, with 470 Ω–1 kΩ (a channel sources only about 10 mA at 5 V; not
the 220 Ω used on Mega pins). The board's LED power comes from its own VDD, and its GND is tied to the Mega's
through the cable.

**Why the bar is dark when the Mega isn't driving it.** A PCA9685 drives its outputs LOW at power-up and
while OE is high (MODE2 OUTNE = 00; NXP datasheet Rev. 4, Table 11). With sourced LEDs, LOW is dark. So:
- **Power-up:** `kitt_mega` holds OE high, configures the board (MODE1 0x20, MODE2 0x04), writes every channel,
  and only then pulls OE low.
- **Reset, bootloader wait or a dead Mega:** pin 5 is released, the pull-up takes OE high, and the bar goes dark.
- **A board that stops answering:** `kitt_mega` lets OE go high (dark), prints
  `FAULT bar i2c 0x43 <no_answer|refused|timeout|bus_error>` once, retries every second, and prints
  `OK bar i2c 0x43` when the board answers again. It then rewrites every channel before taking OE back.
- **No hang on a stuck bus:** the I2C bus has a 3 ms timeout (`Wire.setWireTimeout`), so a stuck bus can't
  stall the sketch (its `OCC` lines must keep coming, or `mega_feed` resets the Mega).

**Block lights board (PCA9685 at `kLightsAddr` = 0x46).** The meanings were approved by the owner
(`docs/block-lights.md`):

| Channels | Light | Wiring | Shows |
|---|---|---|---|
| 0-11 | light 2 (sensor) and light 3 (logic) of B1-B6, in that order | sourced, about 470 Ω | from the Pi's `L` line: off, steady (occupied), fast blink 0.25 s (about to enter), a 0.1 s wink every 2 s (unknown; also at power-up and after the watchdog) |
| 12, 13 | light 4 "Pi lost" (red), B1-B3 and B4-B6 | sourced | blinks 0.5 s when no good `L` line has come for 5 s |
| 14, 15 | light 5 "Mega lost" (red, self-flashing), B1-B3 and B4-B6 | **sunk on purpose** (LED supply → R → LED → channel) | dark while `kitt_mega` holds the channel HIGH; flashes whenever the board isn't driven (power-up, Mega reset or dead, OE released after a board fault) |

The chip's defaults suit this mix: with OUTNE = 00 every output is LOW when not driven, so the sourced lights
are dark and light 5 is lit. If light 5 ever needs a transistor, it must conduct when the channel is LOW (a PNP or
P-MOSFET high-side switch), or light 5 would go dark exactly when the Mega is lost.

**The `L` line is strict.** `L` + exactly 12 digits 0-3 + a line end, all within 50 ms. Anything else (too few
digits, another character, a pause) prints `BAD lights` and changes nothing, so a lost byte can never shift a
light's state onto its neighbour. `mega_feed` writes the whole line in one go, under the same holds as the lamp
letters.

**Check the OE pull-up.** Ready-made PCA9685 breakouts often pull OE **low** on the board itself. A weak external
pull-up then can't lift OE above the chip's 3.5 V threshold, and the bar would stay lit through a Mega reset.
Use about 1 kΩ to the board's VDD, or remove the board's pull-down, and confirm it on the bench (step 5 below).

**Known gap:** a board that still acknowledges writes but has a stuck output isn't detected.

Reader VCC → 5V and GND → G. BD20 GND → G. Nothing here connects to a rail, the EX-CSB1 or the track.
The Mega is powered from the Pi's USB port.

**Pin 17 or pin 19?** The wiring file (`hardware/wiring/kitt-system.toml`) and the bench sketches
(`rfid_raw_dump`, `rfid_loopback`) put the reader's yellow wire on pin 17, so this sketch reads Serial2.
`rfid_reader_mega` read Serial1 (pin 19). If tags do not show on the bench, check which pin the yellow wire
is on. To use pin 19, change `#define RFID_SERIAL Serial2` to `Serial1` and update the README, the READY line
and the wiring file.

**PLACEHOLDER:** blocks B2–B6 have no detector fitted. Each new BD20 gets a row in `detectors[]`, its own
free pin, and matching entries in the READY line, this table and the wiring file.

## Serial protocol (USB, 115200 baud)

Mega → Pi, one line each:

| Line | When |
|---|---|
| `READY kitt_mega 2 occ B1:24 rfid serial2:17 lamp 33,32,31 bar 0,1,…,11 bar_board 0x43 bar_oe 5 lights 0x46:0,…,0x46:11 pilost 0x46:12,0x46:13 megalost 0x46:14,0x46:15 lights_oe 4` (one line) | at start-up, and in reply to `?`. `2` is the protocol version; `bar` lists the bar's board channels, LED 1 first (`pi_temp_bar.parse_bar_pins` counts them); `bar_board` and `bar_oe` name its PCA9685 and OE pin; `lights` lists the block lights' channels (`block_lights.parse_light_pins` counts them), and `pilost` / `megalost` / `lights_oe` name lights 4 and 5 and that board's OE pin (version 1 had none of these) |
| `OCC B1 OCCUPIED` / `OCC B1 CLEAR` | after a change (debounced 50 ms), and every block once a second |
| `TAG 0A1B2C3D4E` | a tag read. The same tag within 1.5 s counts as one read |
| `ERR frame_length` / `ERR checksum` / `ERR frame_overflow` | a bad frame from the RFID reader |
| `OK green` / `OK blink` / `OK red` / `OK flash` / `OK yellow` / `OK dark` | reply to each lamp letter |
| `WATCHDOG flash` | the lamp went to red flashing: no letter for 3 s while lit |
| `OK bar <n>` / `OK bar <n> blink` / `OK bar unknown` | reply to each bar letter |
| `WATCHDOG bar` | the bar went to unknown: no bar letter for 5 s |
| `FAULT bar i2c 0x43 <reason>` / `OK bar i2c 0x43` | the bar's board stopped answering (bar dark) / answers again |
| `OK lights <12 digits>` | reply to a good block-lights line |
| `WATCHDOG lights` | no good block-lights line for 5 s: every light unknown, light 4 blinks |
| `BAD lights` | a block-lights line that wasn't exactly `L` + 12 digits 0-3 + a line end |
| `FAULT lights i2c 0x46 <reason>` / `OK lights i2c 0x46` | the block lights' board stopped answering (lights 2-4 dark, light 5 flashing) / answers again |
| `BAD 0xNN` | a byte from the Pi that is not a command |

Pi → Mega, one character each (line ends and spaces ignored):

| Letter | Lamp |
|---|---|
| `G` | green steady: track power on |
| `B` | green blinking: track power on, a train known to be running |
| `R` | red steady: track power off |
| `F` | red flashing: unknown. Also the state at power-up |
| `Y` | yellow steady: short (nothing on the Pi sends it yet) |
| `O` | all dark |
| `?` | print the READY line again, without a restart |
| `a` … `m` | temperature bar: 0 … 12 LEDs lit, steady |
| `n` … `y` | temperature bar: 1 … 12 LEDs lit, the top lit one blinking (0.5 s on, 0.5 s off) |
| `z` | temperature bar unknown: all off, LED 1 slow-blinking (1 s on, 1 s off). Also the state at power-up |
| `L` + 12 digits | block lights 2 and 3 of B1..B6 in order (B1 light 2, B1 light 3, B2 light 2, …): 0 off, 1 steady, 2 fast blink, 3 unknown |

**Watchdog:** while green, blinking green, red or yellow is lit and no letter has arrived for 3 s, the lamp goes
to red flashing. The Pi repeats its letter every second. **Bar watchdog:** no bar letter for 5 s while the bar
shows a level: unknown, so a stale temperature is never shown. `mega_feed` sends the bar letter about once a
second, only right after a line from the Mega, and only to firmware whose READY lists `bar` pins.

## Who talks to the Mega

Opening the Mega's port can reset it (on a Pi with HUPCL on; on KITT's Pi HUPCL is off, so it does not), and two
writers would interleave, so the port has **one owner: `mega_feed`**
(`services/pi_services/mega_feed.py`). It holds an exclusive lock, passes every line to KITT LINK, and is the
only program that writes to the Mega. It writes only the six lamp letters and `?`.

The supervised lap's `--lamp` (`power_lamp.FeedLamp`) never opens the port. It connects to `mega_feed`'s lamp
socket (`$XDG_RUNTIME_DIR/kitt-mega-lamp.sock`, mode 0600, one client at a time) and sends letters there:

```
CSB1 <p1 MAIN> → lap (LampTap, PowerBelief) → FeedLamp → lamp socket → mega_feed → /dev/ttyACM0 → kitt_mega
```

- The lap sends each change at once, and repeats its letter every second.
- `mega_feed` forwards only `G B R F Y O`, and drops anything else.
- When the lap disconnects (it ends or crashes), `mega_feed` sends `F` at once.
- When the Mega restarts (a `READY` line), `mega_feed` sends the lap's current letter again.
- If the lap, `mega_feed` or the USB link stops, the Mega's watchdog shows red flashing within 3 s.
- If `mega_feed` reads `READY` from a sketch without a lamp (`rfid_reader_mega`, `bd20_occupancy`), it sends no
  letters and KITT LINK shows them as refused.

After each port opening `mega_feed` writes nothing until it has read a `READY` line: the Mega's bootloader
waits about a second after a reset, and a byte arriving then can keep it in the bootloader, so the sketch
never starts. Letters from the lap are kept meanwhile, and the newest one goes out as soon as `READY`
arrives. If no `READY` line arrives within 3 s (the port opened without resetting the Mega), `mega_feed`
sends `?` once; after a reset it asks again at most every 10 s while the Mega talks without a `READY`. Only a
`READY` ends the hold. The older `mega_io` answers `?` with a bare `ERR`, which `mega_feed` does not pass on and
which does not end the hold.
If the lamp socket cannot be served, `mega_feed` keeps reading the sensors and writes nothing.

**A reset while letters flow.** The Mega's bootloader stays stuck if a byte arrives during its wait after a
reset: on the bench (2026-12-11), three presses of RESET during lamp traffic left it stuck three times. So
`mega_feed` watches for silence: `kitt_mega` reports `OCC` every second. After 2 s with no line `mega_feed` holds
the lamp letters, so none is in flight at a reset; after 3 s it drops anything queued for the Mega and resets it
with a DTR pulse, with nothing else on the line. On the bench this brought `READY` back in about 1.1 s every time. This Pi has HUPCL off, so opening
or reopening the port does not reset the Mega; the DTR pulse is the reset. Each reset follows at least
3 s of silence (10 s after a reset that brought no `READY`), at most 3 in any 60 s. Then `mega_feed` leaves the
letters held and says so in KITT LINK, again for each new silence after a `READY` (press the Mega's RESET button
or replug its USB cable, with no lap running). If the Mega talks again after a reset but its
`READY` was lost, `mega_feed` asks `?` instead of resetting it again. A reset stops counting 60 s after it was sent; a `READY` and 10 s of normal reporting end a give-up. Meanwhile the lamp shows red flashing, then dark while the Mega restarts, and KITT LINK
shows the detector as stale.

## Build and flash

`/dev/ttyUSB0` is the EX-CSB1. **Do not upload to it.** On the KITT Pi the Mega is `/dev/ttyACM0`. Flashing resets
the Mega and replaces whatever it runs now. Stop `mega_feed` first, because it holds the port. Upload with track
power off and no lap running.

```bash
arduino-cli compile --fqbn arduino:avr:mega:cpu=atmega2560 firmware/arduino/kitt_mega
arduino-cli upload -p /dev/ttyACM0 --fqbn arduino:avr:mega:cpu=atmega2560 firmware/arduino/kitt_mega
```

## Bench check

1. After the upload the lamp flashes red. Start the feed: `python3 -m services.pi_services.mega_feed`.
   KITT LINK's RFID pane shows `Mega started/restarted (kitt_mega 2 ...)` and `OCC B1 ...` once a second.
2. **Lamp:** stop the feed, then open the port by hand:
   `arduino-cli monitor -p /dev/ttyACM0 -c baudrate=115200`. Type `G`, `B`, `R`, `F`, `Y`, `O`, `?`, each
   followed by Enter. Check each LED and the reply. After `G`, wait 3 s with nothing sent:
   `WATCHDOG flash`, and the lamp flashes red.
3. **Detector:** put a loco (or a resistor wheelset) on B1: `OCC B1 OCCUPIED`. Lift it off: `OCC B1 CLEAR`.
4. **RFID** (only once the reader is connected; as of 2026-12-11 it is not): first check whether the yellow wire is
   on pin 17 or 19 (see above). Hold a tag at the reader: one `TAG <10 hex digits>` line. Hold it there: no second
   line. With no reader plugged in there should be no `TAG` or `ERR` lines at all.
5. **Temperature bar** (version 2, once its board is wired). First, with the Mega unplugged, measure the bar
   board's OE: it must read above 3.5 V (the pull-up wins), and the bar must be dark. Then plug the Mega in:
   before the feed starts, LED 1 blinks slowly (unknown). Unplug the board's I2C cable: `FAULT bar i2c 0x43
   no_answer`, and the bar goes dark. Plug it back in: `OK bar i2c 0x43`.
   With the port open by hand, type `a` (all off), `k` (10 lit), `w` (10 lit, the top one blinking), `z` (unknown),
   each followed by Enter. Check the LEDs and the replies (`OK bar 0`, `OK bar 10`, `OK bar 10 blink`,
   `OK bar unknown`). After a level, wait 5 s with nothing sent: `WATCHDOG bar`, and LED 1 blinks slowly. With
   `mega_feed` running, the bar follows `python3 -m services.pi_services.pi_temp_bar`.
6. **Through the Pi:** with `mega_feed` running, run a supervised lap from KITT LINK (Test & routes). The
   lamp follows the CSB1's power reports, and the sensors keep reporting during the lap.

Tests: `tests/unit/test_kitt_mega_sketch.py` (reads the sketch as text), `tests/unit/test_mega_feed.py`,
`tests/unit/test_power_lamp.py`.
