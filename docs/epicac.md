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
| `csb1` | Pi - EX-CSB1 (supervised lap and drive, prog_reader, DecoderPro) | CH340 `1a86:7523` |
| `mega` | Pi - Arduino Mega (`mega_feed`: sensors, RFID, lamp letters) | Mega 2560 `2341:0042` |
| `maestro` | Pololu Mini Maestro 12 (servos) | Pololu `1ffb:008a` if the Pi drives it over USB. **Unknown until the owner confirms**: the inventory also lists TTL serial from the Mega (D18), which usbmon would see only as Pi - Mega traffic. |
| `fridge`, `lift`, `elevator` | not built; how they talk to the Pi is not decided | none yet |

EPICAC reads the kernel's USB monitor, `/dev/usbmon0` (all buses), **read only**, through
`link_usbmon._open_readonly`, the same capture KITT LINK already uses. Each reader gets its own copy
of the traffic, so EPICAC disturbs nothing. It:

- never opens `/dev/ttyUSB0`, `/dev/ttyACM0` or any other port (each port keeps its one owner);
- never writes to any device and adds no traffic to the CSB1 or the Mega;
- sees traffic from *any* program, including DecoderPro, which the link tap cannot.

The link tap socket (`kitt-link.sock`) was not used: KITT LINK binds it, and only one program can.

Counting: bytes coming in are counted when the transfer completes, bytes going out when they are
submitted, and a control request (how the Maestro takes servo commands) as its 8-byte setup packet
plus data. Devices not in a group (the mouse receiver, hubs) are ignored. EPICAC's own board, if it
gets one, is listed under `[board]` in `kitt/epicac.toml` and never counted, so the panel does not
light itself.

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
| Pi temperature bar (feature/inventory-pi-temp-bar) takes D2-D13 | 22 |
| lift, elevator, fridge actuators still to place (6 digital + 1 PWM) | 15 |
| 1 analog sensor still to place | 14 |
| full-size layout detectors | not counted yet |

(Mom's first figure took 7 off 34 for the actuators; it missed the bar's 12 pins.)

Current: the ATmega2560 allows about 200 mA in total through its VCC/GND pins. The bar (~56 mA) and
the lamp (~13 mA) use about 70 mA.

| Method | Mega pins | Lights | Notes |
|---|---|---|---|
| Direct, one pin per light | up to 14 | ~14 | Uses every spare pin; nothing left for the full layout. Not advised. |
| **PCA9685** boards on the I2C bus already planned for signals (D20/D21) | **0 new** | 16 per board; 4 boards = 64 | Smooth fades (a soft bulb-like glow). LED power from a separate 5 V. Addresses 0x58-0x5B (up to 4 boards; the blue row uses spare channels). Not 0x42-0x47: SHT3x/SHT4x temperature sensors (a fridge option) sit at 0x44/0x45; 0x40/0x41 are the signal boards; 0x48-0x4F, 0x50-0x57, 0x5C and 0x60+ are common sensor, EEPROM and DAC addresses. |
| **MAX7219** on the SPI pins D51/D52/D53 | 3 | 64 per chip; 8 chips = 512 | Hard on/off blink. LED power from a separate 5 V. |
| 74HC595 shift registers | 3 | 8 per chip, chain as long as wanted | Cheapest chips, most soldering (one resistor per light). |
| WS2812B addressable LEDs | 1 | — | **Not on the shared Mega**: sending to them switches interrupts off, which loses RFID bytes and letters from the Pi. |

Costs of sharing: every EPICAC change means reflashing the sensor Mega (firmware may only move forward
once, and must still work with KITT-LINK Stable); mega_feed has to send EPICAC levels to the Mega
(new letters, a kitt_mega 3); more bytes flowing to the Mega is more exposure to the reset /
stuck-bootloader gap (PR 83 recovers from it).

### 3.2 A second board just for EPICAC (changes the one-Mega rule: owner's decision)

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

1. Board: shared Mega (rule kept), a dedicated Nano Every or Mega (rule changed), or Pi GPIO.
2. Driver: MAX7219 (hard blink, cheapest per light), PCA9685 (soft glow), 74HC595, direct, WS2812B.
3. How many lights per group, and whether to keep two spare groups for later links (8 x 8 = 64 fits
   one MAX7219 exactly).
4. Colours. A photo of a panel the owner likes settles this best.
5. Whether the Mega's once-a-second report should keep its group twinkling, or be hidden.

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

The owner wants EPICAC's lights on the outside of the central control enclosure. Agreed with the
Central Control Enclosure session (2026-12-12). The panel's size and positions are set by that
session's parameters (`led_d`, `led_pitch`, `epicac_cols/rows/blue` in its `params.scad`):

- **The status face:** one removable panel, 98 x 166 mm, on the front of the tower, facing the table.
  EPICAC shares it with the Pi temperature bar (a vertical strip on the left edge) and the track-power
  lamp (3 large lights across the top).
- **EPICAC's layout:** an 8 x 8 activity grid in the middle (10 mm pitch, 70 mm between the outer
  light centres), with the 8 blue order lights in a row under it. Each row is one link group, and the
  columns are its 8 lights. Today's 6 groups use 6 rows, leaving 2 spare rows for later links.
- **Width limit: at most 8 columns at 10 mm pitch.** The face width is set by the tower (115 mm, less
  the corner pilaster). More than 8 lights per group means a smaller pitch or a talk with the
  enclosure session first.
- **Connector:** EPICAC has its own keyed 2x5 IDC (10-pin) ribbon plug, separate from the 2x8 plug
  for the bar and lamp. It carries 5 V x2, GND x2, data (SPI DIN/CLK/CS for a MAX7219, or SDA/SCL for
  a PCA9685), the blue row's PWM line, and one spare.
- **Behind the face:** about 109 mm deep and open to the electronics storey, so a driver board, or a
  Nano Every if the owner picks a dedicated board, fits on the panel's back. The tower is fixed, so
  lifting the roof lids doesn't strain the ribbon.
- **Power:** LED 5 V comes from a supply in the enclosure's power storey (about 0.5 A, part of the
  owner's power supply question), never from the Mega's pins.
- **LED size:** still open; it depends on the owner's kit. Only the face changes when it is known.
