# EPICAC: lights that blink while KITT's devices talk

Owner's request (2026-12-11): "EPICAC. THIS IS a bunch of lights that will blink randomly when
communication is happening between any of the pi / csb1, Arduino, minim maestro, fridge, lift,
elevator, etc. what is the maximum amount of lights we could have if running off the arduino? what if
we got a second Arduino dedicated just to this?"

Status: the Pi side (activity source, terminal preview) is built. The board, driver chip, number of
lights and colours are **the owner's choice and not decided**. Nothing is wired or flashed.

## 1. Where the activity comes from

The CSB1 and the Mega links have the Pi at one end and are USB. The others are not settled yet:

| Group | Link | USB device |
|---|---|---|
| `csb1` | Pi - EX-CSB1 (supervised lap and drive, prog_reader, DecoderPro) | CH340 `1a86:7523` (the CSB1 that failed on 2026-12-15; confirm on the replacement, which is not chosen yet) |
| `mega` | Pi - Arduino Mega (`mega_feed`: sensors, RFID, lamp letters) | Mega 2560 `2341:0042` |
| `huts` | Pi - block huts over a hut bus (RS-485 was the Mom-era design, M-04; CAN turnout nodes were approved in D-207; which bus is open, Q-044) (docs/full-layout-block-control.md, branch feature/block-hut) | the bus adapter, not chosen yet. **Proposed use of this row; the owner picks (1.1).** |
| `fridge`, `lift`, `elevator` | not built; how they talk to the Pi is not decided | none yet |

EPICAC reads the kernel's USB monitor, `/dev/usbmon0` (all buses), **read only**, through
`link_usbmon._open_readonly`, the same capture KITT LINK already uses. Each reader gets its own copy
of the traffic, so EPICAC disturbs nothing. It:

- never opens `/dev/ttyUSB0`, `/dev/ttyACM0` or any other port (each port keeps its one owner);
- never writes to any device and adds no traffic to the CSB1 or the Mega;
- sees traffic from *any* program, including DecoderPro, which the link tap cannot.

The link tap socket (`kitt-link.sock`) was not used: KITT LINK binds it, and only one program can.

Counting: bytes coming in are counted when the transfer completes, bytes going out when they are
submitted, and a control request as its 8-byte setup packet
plus data. Devices not in a group (the mouse receiver, hubs) are ignored. EPICAC's own board, if it
gets one, is listed under `[board]` in `kitt/epicac.toml` and never counted, so the panel does not
light itself.

### 1.1 The third row: what it shows now

On 2026-12-12 the owner dropped the Mini Maestro from the design (M-03, Mom era). On 2026-12-19 the
owner allowed the Pololu Maestro again as one controller type for turnouts (D-218, which supersedes
M-03; D-204 lets any controller type work). So the Maestro is no longer excluded, and the third row
could show it again if it is used. The row also needs a link that exists on the full layout. EPICAC can
only light a row for traffic the Pi actually sees, so:

| Option | Can the Pi see it? | Notes |
|---|---|---|
| **A. Pi - block huts, hut bus (RS-485 proposed, M-04; CAN approved for turnout nodes, D-207; open, Q-044)** (proposed) | Yes, once the hut bus adapter (type open while Q-044 is open) is plugged in (usbmon, by its USB id) | The full layout's main link: the Pi polls every hut. Many cheap adapters use the CH340 chip, the CSB1's USB id: choose one with its own id and serial number, and set `usb_serial`. On hut 0 (the test table) the Mega may move onto this bus too, and then the `mega` row and this row share it. |
| B. Turnout commands (DCC accessory, `<a ...>` / `<T ...>`) to the CSB1 | Yes, today: they are part of the CSB1's USB stream | Needs EPICAC to read the CSB1's lines (as `link_usbmon` already does) and split them off the `csb1` row. Turnout throws reach the huts this way (Mom-reported M-02, not an owner decision on record; D-228 says turnout commands start in EX-RAIL on the CSB1, which is consistent). |
| C. The Mega's I2C bus (PCA9685 servo and light boards) | **No.** It runs between the Mega and its boards; no copy reaches the Pi | Would need the Mega to report its I2C writes: a firmware change and more bytes on the Mega link. Not advised. |

The owner picks this along with whether the two spare rows stay dark.

A fridge, lift or elevator board that talks over USB joins by adding its USB id to its group. If one
uses Wi-Fi/MQTT instead, it needs a second source (later).

## 2. How the lights behave

Per group, a smoothed rate in bytes per second becomes a level:

- **0**: no traffic for 1.5 s: the group is dark.
- **1** up to 8 B/s, then one level per doubling (16 B/s = 2, 64 = 4, 1 KB/s = 8), **9** at 2 KB/s+.

Every 0.1 s each light in a group flips with a chance that grows with the level (level 1: a lazy
twinkle, 10 %; level 9: a busy flicker, 58 %). Measured on 2026-12-11: the Mega's once-a-second
report gives level 2, so the Mega group twinkles gently all the time. `min_bytes_per_s` in the data
file can hide that if the owner wants the Mega group dark between real events.

Try it (reads usbmon only):

```bash
python3 -m services.pi_services.epicac --status
```

```bash
python3 -m services.pi_services.epicac --preview
```

```bash
python3 -m services.pi_services.epicac --preview --simulate
```

## 3. How many lights: corrected numbers

### 3.1 On the shared Mega (keeps the owner's one-Mega rule)

Pins (from `kitt_inventory --pins` on main, plus open PRs):

| | free pins |
|---|---|
| free today | 34 |
| Pi temperature bar: its own PCA9685 at 0x43 on I2C, so only its OE pin D5 (`docs/pi-temp-bar.md:88-90`, Q-035) | 33 |
| lift, elevator, fridge actuators still to place (6 digital + 1 PWM) | 26 |
| 1 analog sensor still to place | 25 |
| full-size layout detectors | not counted yet |

(Mom's first figure took the bar's 12 pins off D2-D13. On `main` the bar is on the PCA9685 at 0x43, so it uses one pin, D5. The free-today figure of 34 is from `kitt_inventory --pins` and was not re-run for this update.)

Current: the ATmega2560 allows about 200 mA in total through its VCC/GND pins. The bar (~56 mA) and
the lamp (~13 mA) use about 70 mA.

| Method | Mega pins | Lights | Notes |
|---|---|---|---|
| Direct, one pin per light | up to 14 | ~14 | Uses every spare pin; nothing left for the full layout. Not advised. |
| **PCA9685** boards on the I2C bus already planned for signals (D20/D21) | **0 new** | 16 per board; 4 boards = 64 | Smooth fades (a soft bulb-like glow). LED power from a separate 5 V. Addresses 0x58-0x5B (up to 4 boards; the blue row uses spare channels). Not 0x42-0x47: 0x42 is the turnout servo board, 0x43 is the Pi temperature bar's PCA9685 (`docs/pi-temp-bar.md:88`), and SHT3x/SHT4x temperature sensors (a fridge option) sit at 0x44/0x45 (0x46 is planned for the block lights, `docs/block-lights.md`); 0x40/0x41 are the signal boards; 0x48-0x4B are planned for turnout signal lights in the held PRs #121 and #129 (not on `main`, so the plan is open); 0x4C-0x4F, 0x50-0x57, 0x5C and 0x60+ are common sensor, EEPROM and DAC addresses. |
| **MAX7219** on the SPI pins D51/D52/D53 | 3 | 64 per chip; 8 chips = 512 | Hard on/off blink. LED power from a separate 5 V. |
| 74HC595 shift registers | 3 | 8 per chip, chain as long as wanted | Cheapest chips, most soldering (one resistor per light). |
| WS2812B addressable LEDs | 1 | — | **Not on the shared Mega**: sending to them switches interrupts off, which loses RFID bytes and letters from the Pi. |

Costs of sharing: every EPICAC change means reflashing the sensor Mega (firmware may only move forward
once, and must still work with KITT-LINK Stable); mega_feed has to send EPICAC levels to the Mega
(new letters, a kitt_mega 3); more bytes flowing to the Mega is more exposure to the reset /
stuck-bootloader gap (PR 83 recovers from it).

### 3.2 A second board just for EPICAC (separate microcontrollers are approved, D-203; which board is open)

| Board | Direct lights | With MAX7219 | With WS2812B |
|---|---|---|---|
| Arduino Nano Every | ~18 (D2-D13, A0-A5) | 64 per chip, 512 with 8 | ~1000 by memory (6 KB), ~30 updates/s |
| Arduino Mega 2560 | ~68 (D2-D53, A0-A15) with ULN2803 drivers or ~2 mA per light (200 mA chip limit) | 64 per chip; 512 per chain of 8; more chains on more pins | ~1000-1500 (8 KB memory, ~30 µs per light per update) |
| Arduino Nano (classic) | ~18 | 512 | ~400 (2 KB memory) |

Mom's dedicated-board figures check out. Two things to know before buying one:

1. **USB identity.** Cheap Nano and Mega clones use the CH340 chip, the same USB id as the CSB1's
   adapter, and also appear as `/dev/ttyUSB*`. After a reboot the numbering can swap, and the lap
   could open the panel instead of the CSB1. A second genuine Mega has the same id as the sensor Mega
   and can swap with `/dev/ttyACM0`. So: buy a board with its own USB id (a genuine **Nano Every** is
   `2341:0058`), and the EPICAC program opens it only by its `/dev/serial/by-id/...` name and only after
   it says `READY epicac`.
2. **No bootloader gap on the Nano Every.** Its ATmega4809 is programmed through the USB chip (UPDI),
   so it has no serial bootloader that bytes can get stuck in, unlike the Mega.

### 3.2a Later: a controller on the hut RS-485 bus

Six block huts are coming, and the Mega later moves off the test table (owner via Mom, 2026-12-12).
The enclosure keeps a 70 x 45 x 15 mm space in the tower corner for a small controller on the RS-485
chain that could drive EPICAC, the temperature bar and the lamp. The owner decides. If EPICAC's
frames travel on that bus, the Pi's RS-485 adapter carries them, so EPICAC would see its own frames
as hut traffic. Then EPICAC must count only hut replies and leave out its own frames (by bus address)
before the `huts` row means anything. The `[board]` exclusion can't do this: it works per USB device,
and the bus shares one adapter.

### 3.3 Pi GPIO pins

Also against the rule (lights live on the Mega). 3.3 V pins. On the Pi 5 they come from the RP1 chip,
whose drive strength is set per pin (2, 4, 8 or 12 mA); Raspberry Pi does not publish a total for all
pins together (the older ~50 mA figure is for earlier Pis), so plan on a few mA per light and ~10-15
lights directly. Through SPI (`dtparam=spi=on` in config.txt and a reboot)
to 74HC595 chips: hundreds (MAX7219 needs a 3.3 V to 5 V level shifter). Stdlib-only GPIO on the Pi 5
means writing the kernel GPIO calls by hand. No new board and no USB traffic, but if the Pi program
stops, the lights freeze where they are.

## 4. Rough parts and cost (CAD, Dec 2026, check before buying)

| Option | Parts | ~Cost |
|---|---|---|
| A. Shared Mega + MAX7219, 64 lights | 1 MAX7219 module or chip, 64 LEDs + 1 resistor (ISET), perfboard, 5 V 2 A supply | $30-45 |
| B. Shared Mega + PCA9685, 64 lights | 4 PCA9685 boards, 64 LEDs + 64 resistors, 5 V 2 A supply | $45-60 (clones) / $100 (Adafruit) |
| C. Nano Every + MAX7219, 64 lights | genuine Nano Every, MAX7219, 64 LEDs, 5 V 2 A supply | $70-85 |
| D. Dedicated Mega, ~68 direct lights | genuine Mega, 68 LEDs + resistors, 9 ULN2803, 5 V supply | $100-120 |
| E. WS2812B through-hole lamps (dedicated board only) | 5 mm addressable LEDs (~$0.40 each), 5 V supply sized at ~20 mA per light | $0.40/light + board |

## 5. Proposed Pi-to-board messages

Dedicated board: the Pi sends `E` and one level digit per group in the data file's order (with today's
six groups, `E520000` = CSB1 5, Mega 2, rest quiet) when a level changes and at least once a second.
The board answers `READY epicac 1 groups <n>` at start and on `?`; the Pi refuses to send if `<n>`
differs from the data file's group count. With no message for 3 s the board goes dark except one slow blink ("the Pi is not
talking"), the same convention as the Pi temperature bar. The Pi sends nothing until it has seen
`READY epicac`.

Shared Mega: mega_feed would send the levels to kitt_mega; the letters (proposed: one byte 0x80-0xFF
per change, group in the high bits, so they never clash with the lamp or bar letters) are for the
Mega Firmware session to agree.

## 6. Decisions for the owner

1. Board: shared Mega (rule kept for now, D-007), a dedicated Nano Every or Mega (separate microcontrollers are approved, D-203; the original Mega becomes EPICAC's central command and control eventually), or Pi GPIO.
2. Driver: MAX7219 (hard blink, cheapest per light), PCA9685 (soft glow), 74HC595, direct, WS2812B.
3. How many lights per group, and whether to keep two spare groups for later links (8 x 8 = 64 fits
   one MAX7219 exactly).
4. Colours. A photo of a panel the owner likes settles this best.
5. Whether the Mega's once-a-second report should keep its group twinkling, or be hidden.
6. What the third row shows (section 1.1; proposed: the hut bus, RS-485 or CAN, Q-044; the Maestro is allowed again, D-218),
   and whether the two spare rows stay dark.

## 7. The blue "beer being ordered" row (owner, 2026-12-12)

Owner: "for EPICAC, also have a row of blue lights that should do something special when a beer is
begin ordered (breath, or something). someone should start looking at how to also do this for the
fridge and lift and elevator."

### 7.1 One signal, worked out on the Pi

`services/pi_services/beer_signal.py` reads `services/data/beer_queue.json` through
`beer_orders.BeerQueue.load()` (read only; it never writes the queue or places an order) and gives one
state. The first that applies wins:

| State | When | Blue row | Letter |
|---|---|---|---|
| unknown | queue file unreadable or damaged | off (never a guess) | `u` |
| attention | an open order was released mid-order and needs a look | two quick pulses every 2 s | `a` |
| delivering | a beer train is on an order (in progress, dispensing, cancel pending) | fast breathing, 2 s per breath | `d` |
| queued | orders are open, no train on one yet | slow breathing, 5 s per breath | `q` |
| idle | no open orders | off | `i` |
| + new order | an order id not seen before, for 3 s | a sweep along the row (or 3 quick pulses if the row dims as one) | `n` |

Starting the watcher announces nothing; only orders that appear after it starts count as new.
A receiver that hears nothing for 5 s shows unknown (off), so a stopped Pi never leaves an order looking
active.

Today (2026-12-12) delivery isn't built, so an order stays "queued" until someone cancels it, and the
row keeps breathing slowly while any order is open. That is correct: an order is open.

The preview shows the row: `python3 -m services.pi_services.epicac --preview --data-dir ~/KITT/services/data`.

### 7.2 Hardware: breathing needs dimming

| Way | Lights | Pins | Notes |
|---|---|---|---|
| Whole row on one PWM pin + a logic-level MOSFET (e.g. 2N7000 up to ~200 mA) or one ULN2003 channel | any number, all together | 1 PWM | Cheapest. A new order shows as 3 pulses, not a sweep. `whole_row = true`. |
| PCA9685 (12-bit PWM per light) | 16 per board | 0 new (I2C) | Smoothest breath, and the sweep works. One board covers 8 blue lights plus spares. |
| MAX7219 | — | — | Can't breathe single lights (only the whole chip's brightness, in 16 steps). If MAX7219 drives the activity lights, the blue row needs one of the two ways above. |

Blue LEDs drop about 3.0-3.3 V. From 5 V, about 390 Ω gives ~5 mA. **The exact resistor depends on the
owner's LED kit (Amazon B073QMYKDM, details pending).** An 8-bit Arduino PWM breath needs a gamma table
so the dim end doesn't step visibly; the PCA9685's 12 bits are smooth.

### 7.3 The same effect on the fridge, track lift and beer elevator

Each structure gets its own blue row and shows the **same signal with the same curves**
(`beer_signal.row_brightness`), so the whole layout breathes together. How the letter reaches each
controller depends on the controller, which isn't decided for any of the three:

| Controller | How it gets the signal (proposal) |
|---|---|
| EPICAC's own board | `B<letter>` at the end of its `E...` frame (built: `epicac.encode_frame`) |
| a USB-serial board on the Pi | the same `B<letter>` line, sent by that board's one port owner |
| lights on the shared Mega | mega_feed passes it on. **The letters u/a/d/q/i/n clash with the Pi temperature bar's a..z**, so the Mega needs a different byte (e.g. one of 0x80-0xFF). For the Mega Firmware session to agree. |
| ESP32 nodes over MQTT (firmware/README.md) | a retained topic, proposed `kitt/order/signal`, payload the letter, refreshed every second, next to the existing `kitt/order/...` topics (docs/MQTT_TOPICS.md) |

Each structure may add its own touch from its own state later (e.g. the fridge brightest while
dispensing). The shared states come first. The Fridge and Track Lift sessions, and the elevator work
when its handover lands, own their structures' rows; this section is the common part.

### 7.4 Mounting on the central control enclosure

Owner (2026-12-12), after seeing a separate EPICAC panel: "ERPICAC LAYOUT better the first iteration,
the thermostat looking thing is not wanted. all lights are the same size and should occupy one square
with 3D printed littled divisions separating the power/temp/blue/and EPICAC/WOPR lights".

So all the enclosure's lights share **one square panel**: the track-power lamp, the Pi temperature
lights, the blue order row and EPICAC/WOPR. They are all the same size and type (the owner's kit), and
3D-printed dividers separate the groups. The Central Control Enclosure session draws the panel and how
each light is installed (`hardware/3d/control-enclosure/`, commit 79f29bb, approved by the owner): a
114 x 114 mm panel on the front wall's west half. The Pi temperature lights run down the left column,
with the LIVE TEST light in the cell above them (top-left). The track-power lamp (G R Y) has its own
divided cell in the top-right corner, above grid columns 6-8. EPICAC's 8 x 8 grid is in the middle,
with the blue row along the bottom under a divider. There is no separate label strip
and no window per light. EPICAC's part, as in the first layout:

```
   col 1 ............................ col 8
   o  o  o  o  o  o  o  o    row 1  csb1      Pi - EX-CSB1
   o  o  o  o  o  o  o  o    row 2  mega      Pi - Arduino Mega
   o  o  o  o  o  o  o  o    row 3  huts      Pi - block huts (bus open, Q-044), owner to confirm (1.1)
   o  o  o  o  o  o  o  o    row 4  fridge
   o  o  o  o  o  o  o  o    row 5  lift
   o  o  o  o  o  o  o  o    row 6  elevator
   o  o  o  o  o  o  o  o    row 7  spare (wired, dark until a link is given to it)
   o  o  o  o  o  o  o  o    row 8  spare (wired, dark until a link is given to it)
   ------------------------  printed divider
   B  B  B  B  B  B  B  B    blue beer-order row (its own group)
```

- 8 x 8 = 64 activity lights, one row per link, 8 lights each, in `kitt/epicac.toml`'s group order;
  then 8 blue lights in line with the columns, behind a divider. 72 lights.
- At a 10 mm pitch: 70 mm between the outer light centres across; 90 mm from row 1 to the blue row
  (one pitch for the divider).
- 64 activity lights fit one MAX7219 exactly, or 4 PCA9685 boards. The blue row breathes, so it needs
  PWM: a PCA9685's spare channels, or one PWM pin and a MOSFET (section 7.2).
- EPICAC's wiring: its own keyed 2x5 IDC (10-pin) ribbon plug, carrying 5 V x2, GND x2, data (SPI
  DIN/CLK/CS for a MAX7219, or SDA/SCL for a PCA9685), the blue row's PWM line, and one spare. LED
  5 V comes from a supply in the enclosure's power storey (~0.5 A for EPICAC), never from Mega pins.
- Driver room behind the panel (the board is not chosen yet):

  | Option | Boards | Room needed |
  |---|---|---|
  | MAX7219 on the enclosure Mega | MAX7219 (DIP-24) on a ~50 x 40 perfboard, the blue row's MOSFET, the 2x5 IDC | 60 x 40 x 15 mm |
  | PCA9685 (soft glow) | 5 boards at ~62 x 25 mm (4 for the grid, 1 for the blue row), 72 resistors | ~65 x 55 x 35 mm, two layers |

  Reserving 70 x 55 x 35 mm, plus ~10 mm behind the plate for the light leads, covers both.
- When the huts come, the 2026-12-12 plan (M-07, U-07) kept EPICAC on a small Mega on USB in the enclosure.
  D-203 supersedes it: separate microcontrollers are approved, and the original Mega eventually becomes
  EPICAC's central command and control. If EPICAC is on a Mega, it has the same USB id as the sensor Mega, so both are told apart by serial number
  (`usb_serial`, `[board]` in `kitt/epicac.toml`), and each program opens its board only by its
  `/dev/serial/by-id` name, after the board's READY line names its sketch.
- **Still open:** LED size (the owner's kit), the counts (changeable in `kitt/epicac.toml`), the third
  row, and whether the spare rows stay dark.
