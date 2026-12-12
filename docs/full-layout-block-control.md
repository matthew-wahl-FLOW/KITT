# Full-size layout: per-block control

Study for the full-size layout (about 170 ft of track). It covers what each block's Arduino does,
how turnouts are driven, how many Maestros are needed, the bus back to the Pi, power and grounding.
The trackside hut that holds each block's electronics is in `hardware/3d/block-hut/`.

Started 2026-12-12 from the owner's request:

> for the full size layout, we will have a arduino for each block with the blocks that are part of a
> turnout (main and siding) sharing on arduino. this will power all the lights. can it manage the
> turnouts? do we need multiple minimaestros? (full layout is 170 ft in track distance)

Status: **proposal**. Nothing here is bought, wired or decided until the owner says so. The block
and turnout counts are not known yet (Full-Size Layout Design session); every count below is a
worked example, and the tables say how to recompute.

The test table is not affected: it stays on ONE Mega for all sensors and lights (owner rule).

## Short answers

| Owner's question | Answer |
|---|---|
| Can the block Arduino manage the turnouts? | **Yes, it can.** The Servo library drives up to 12 servos per timer, and 48 on a Mega. We still recommend a Maestro in each turnout hut, because its pulses are timed in hardware and don't jitter when the Arduino is busy with lights, the bus or a temperature sensor. It also stores each servo's limits, speed and start-up position, and it is the board the owner already has. Driving servos straight from the Arduino is a workable cheaper option for a hut with one or two servos (details below). |
| Do we need multiple Mini Maestros? | **One per hut that has turnouts, none in plain-block huts.** One central Maestro can't reach turnouts spread over 170 ft, because servo leads that long pick up DCC noise and lose voltage. A main + siding pair has 2 turnouts, so a **Micro Maestro 6** is enough there. Use a **Mini Maestro 12** only where a hut has more than 6 servos (a yard ladder). The 18 and 24 are only worth it for a central controller, which we don't recommend. |
| Which Arduino per block? | **Arduino Mega 2560**, the same as the test table. Its 4 hardware serial ports cover the bus, the Maestro and an RFID reader, and it has 54 I/O pins for lights. The `kitt_mega` firmware, the pin inventory checks and the Cirkitt parts all carry over. A Nano Every is smaller and cheaper, but it has only one spare serial port (details below). |
| How do the Arduinos talk to the Pi? | **One RS-485 bus**, daisy-chained hut to hut on Cat5e, with the Pi as the only master polling each hut in turn through an isolated USB–RS-485 adapter. CAN is the runner-up. USB hubs and I2C extenders are not suitable over this distance. |
| How do turnout commands reach a hut? | **Recommended: from the CSB1 as DCC accessory commands.** Each hut reads the track's DCC signal through an optocoupler, decodes its own accessory addresses, checks its own IR foul sensor, then tells its Maestro to move. This keeps the EX-CSB1 the only authority over motion (CLAUDE.md), and EX-RAIL routes still work if the Pi is offline. **The owner needs to decide this (Q4).** |

## What one hut does

Every block, or each main + siding pair, gets one hut. Two kinds share one printed shell:

| | Plain-block hut | Turnout hut (main + siding) |
|---|---|---|
| Arduino | Mega 2560 | Mega 2560 |
| Servo controller | none | Micro Maestro 6 (Mini Maestro 12 if over 6 servos) |
| Block detectors (BD20 or similar) | 1 | 2 |
| Turnout IR foul sensors | 0 | 1 per turnout (2) |
| Turnout position feedback | 0 | 1 per turnout (2), from Maestro read-back or a switch on the throwbar |
| RFID reader | 0 or 1 (6–8 on the whole layout, see `rfid-reader-options` in memory) | 0 or 1 |
| Lights | block occupancy lights | block occupancy lights + turnout stop lights |
| DCC input (optocoupler) | optional (fitted on every board, so any hut can take a turnout later) | yes |
| Temperature sensor + 3 fans | yes | yes |
| Bus | RS-485 in and out | RS-485 in and out |

The lights per block are designed by the Block Occupancy Lights and Turnout Stop Lights sessions.
The count below assumes up to 16 LED outputs per hut; it is easy to recompute.

### Mega 2560 pin budget (turnout hut)

| Use | Pins | Mega pins (proposal) |
|---|---|---|
| USB serial, service only (flashing, bench) | 2 | D0, D1 |
| RS-485 bus | 3 | Serial1: TX1 D18, RX1 D19, driver enable D22 |
| Maestro, TTL serial (Pololu: TTL, 5 V) | 1–2 | Serial2: TX2 D16 → Maestro RX; RX2 D17 ← Maestro TX (position read-back) unless a second RFID reader needs it |
| RFID reader (if this block has one) | 1–2 | Serial3: RX3 D15 (TX3 D14 spare) |
| DCC input via 6N137 optocoupler | 1 | D2 (external interrupt, NmraDcc library) |
| Block detectors | 2 | digital inputs |
| IR foul sensors | 2 | digital or analog inputs, depending on sensor |
| Turnout position switches (optional) | 2 | digital inputs |
| Temperature (thermistor, TMP36 or DS18B20) | 1 | A0 (or one digital pin for DS18B20) |
| Fans, three in parallel via a logic-level MOSFET | 1 | a PWM pin, e.g. D9 |
| Hut address (DIP switch or jumpers, 5 bits = 32 huts) | 5 | digital inputs with pull-ups |
| Lights | up to 16 | digital outputs, 2 mA–20 mA each through resistors |
| **Total** | **≈ 40** | **of 70 (54 digital + 16 analog); ≈ 30 spare** |

### Why not a Nano Every

The Nano Every (ATmega4809) has 22 I/O pins and one free hardware serial port, Serial1 on D0/D1.
USB uses its own port. In a turnout hut:

- RS-485 takes Serial1, leaving no hardware port for the Maestro or an RFID reader. SoftwareSerial
  would carry it, but it blocks interrupts for each byte it sends (about 1 ms per byte at 9600 baud).
  That corrupts incoming RS-485 bytes and stretches servo pulses.
- With CAN instead of RS-485, the MCP2515 module takes SPI (D10–D13) plus an interrupt pin, which
  frees Serial1 for the Maestro. That leaves 22 − 2 (Serial1) − 5 (SPI + INT) = **15 pins** for
  2 detectors, 2 IR sensors, temperature, fans, address and lights. 16 lights don't fit without
  shift registers or an LED driver board.
- It is 43.18 × 17.78 mm against the Mega's 101.6 × 53.3 mm, but the hut's size is set by the
  three fans side by side, not by the board (see the hut section).

A Nano Every makes sense only if the light count per hut turns out small and the owner wants the
cheapest node. Using one board type everywhere also means one spare fits any hut.

## Turnouts: servos on the Arduino or on a Maestro

### What the Arduino can do

From the Arduino Servo library source (`arduino-libraries/Servo`):

| Board | Timers used | Servos | Cost |
|---|---|---|---|
| Mega 2560 | Timer5, then 1, 3, 4 (12 servos each) | up to 48 | 1–12 servos take Timer5 only: no `analogWrite` on D44, D45, D46 |
| Nano Every | one TCB (TCB2 by default) | up to 12 | no PWM on D11 |

Pulses are 20 ms apart and set in microseconds. A plain Mega can drive both servos in a turnout hut
with no extra board.

### Why we still recommend a Maestro

| | Arduino Servo library | Pololu Maestro |
|---|---|---|
| Pulse timing | Interrupt-driven. Anything that blocks interrupts (SoftwareSerial, OneWire/DS18B20, addressable-LED libraries) stretches pulses → visible twitch. Serial interrupts add a few µs of jitter | Hardware timed, 0.25 µs resolution (Pololu: about 0.025° for a typical servo). Unaffected by the Arduino's other work |
| Slow, realistic throw | Has to be written in firmware (step the angle in a loop) | Per-channel speed and acceleration settings |
| Limits and start-up position | In firmware or EEPROM; set by editing code | Saved in the Maestro with Pololu's Control Center; set per channel on the bench |
| Stop buzzing after a throw | `detach()` in firmware | Channel set to "off" (no pulses) by command |
| Power-up | Pins float while the bootloader runs, then `attach()` can jump the servo | Channel can start "off" or at a saved position |
| Extra cost per hut | none | Micro Maestro 6: US$27.95; Mini Maestro 12: US$37.95 (pololu.com, 2026-12-12) |
| Size | none | Micro 6: 21.6 × 30.5 mm; Mini 12: 27.9 × 36.1 mm |

Servo power is the same either way: the servos need their own 5–6 V supply, never the Arduino's
5 V pin. The Mega's regulator is fed from 12 V and is far too small for servo stall currents (check
the chosen servo's datasheet for stall current). On the Maestro, servo power goes in on its corner
header (memory: `mini-maestro-servo-power`).

**Recommendation:** a Maestro in every turnout hut. The Micro Maestro 6 covers a main + siding pair.
Keep the Mini Maestro 12 the owner already has for the test table, or for the busiest hut. If the
owner wants to save the Maestro cost, a hut with 1–2 servos can drive them straight from the Mega,
as long as the firmware uses no interrupt-blocking libraries: an analog temperature sensor rather
than a DS18B20, and plain pins rather than addressable LEDs.

### How many Maestros

| Huts with turnouts | Servos each | Maestros |
|---|---|---|
| each main + siding pair | 2 | 1 × Micro Maestro 6 each |
| a yard ladder or crossover cluster | 3–6 | 1 × Micro Maestro 6 |
| | 7–12 | 1 × Mini Maestro 12 |
| plain block | 0 | none |

Total Maestros = number of huts with turnouts. Example: a layout with 6 passing sidings and one
5-turnout yard needs 7 Maestros, six Micro 6 and one Micro 6 for the yard.

### Who commands a throw (owner decision Q4)

CLAUDE.md: "The EX-CSB1 is the only authority for track power and motion. Pi services authorize
actions and never actuate motors or servos directly. EX-RAIL must stay safe with the Pi offline."

| Option | Path | Pi offline | Notes |
|---|---|---|---|
| **A. DCC accessory (recommended)** | Pi or EX-RAIL → CSB1 → DCC accessory packet on the track → hut's optocoupler → Mega (NmraDcc) → IR foul check → Maestro | EX-RAIL routes still throw | Standard model-railway practice. No extra command wire: every hut already has a DCC track feeder nearby. CSB1 turnouts defined as DCC accessories (`<T id DCC addr subaddr>`). With track power off, no packets go out, so no throws (a safe default). DCC is one-way: the hut reports the real position and any refusal over RS-485 |
| B. Pi over RS-485 | Pi → RS-485 → Mega → IR foul check → Maestro | no throws | Simpler firmware, but the Pi then actuates servos. That breaks the CLAUDE.md rule and needs the owner's explicit OK |
| C. CSB1 I2C to servo boards (PCA9685 / EX-IOExpander) | CSB1 I2C → … | yes | I2C is meant for a circuit board, not 170 ft. Differential I2C extenders exist, but a stuck bus stops every turnout. Not recommended |

In every option the hut itself refuses a throw unless its IR foul sensor reads clear. Unknown counts
as fouled (memory: `turnout-ir-foul-check`). The refusal goes back on the bus, and the Pi stops and
alerts.

## Bus between the Pi and the huts

### Distances

170 ft of track is 51.8 m. A bus that follows the track in one daisy chain, with drops to each hut
and detours around doors or aisles, is likely 60–90 m. The Full-Size Layout Design session will
measure it from the floor plan.

### Options

| | USB hubs | I2C + extenders | **RS-485 (recommended)** | CAN |
|---|---|---|---|---|
| Reach | 5 m per cable, 5 hub tiers → about 30 m from the Pi | PCA9615/P82B715 extenders: metres, slow | 1200 m at 100 kbit/s (TIA-485) | about 500 m at 125 kbit/s |
| Nodes | 127 per controller, but each Mega is its own `/dev/ttyACM*`, and opening a port resets the board (memory: `mega-reset-bootloader-gap`) | 112 addresses, no error detection | 32 unit loads. 1/8-load transceivers (e.g. MAX3088, SN65HVD3082E) allow 256 | about 110 per TJA1050 bus |
| Errors | USB re-enumeration under DCC noise drops a node and resets it | a stuck slave hangs the whole bus | CRC in our protocol; the Pi retries | CRC, retransmit and fault confinement in hardware |
| Ground | every node's ground tied to the Pi through USB → ground loops with DCC | shared ground | differential; common-mode −7 V to +12 V; one signal-ground pair | differential; same |
| Pi side | many USB ports | Pi I2C pins | one USB–RS-485 adapter (plain serial, stdlib `termios`, as `mega_feed` already does) | USB CAN adapter (`gs_usb`) or SPI MCP2515 HAT; stdlib `socket.AF_CAN` |
| Node side | USB cable | Wire library | MAX485-type module on Serial1 + 1 enable pin | MCP2515 + TJA1050 module on SPI + 1 interrupt pin |
| Verdict | **No**: length, resets, ground loops | **No**: length, no error detection | **Yes** | Good too; see below |

**Why RS-485 over CAN.** Both would work. RS-485 has the Pi as the single master polling one hut at a
time. That makes node loss obvious (no reply → unknown), keeps the Pi side a plain serial port as
`mega_feed` is today, and uses the Mega's spare Serial1. CAN's advantage is that huts report changes
the instant they happen, with error handling in hardware. The polling numbers below show the delay
RS-485 adds is small. If the owner prefers CAN, only the bus module and one driver change; the hut
holds either module.

### Polling time

At 115 200 baud, one byte takes 10 bits = 86.8 µs. A poll of 6 bytes (address, command, length,
CRC-16) and a reply of 20 bytes is 26 bytes = 2.3 ms. Allow about 1.5 ms for USB latency (set the
adapter's `latency_timer` to 1 ms) and the transceiver turnaround: **about 4 ms per hut**.

| Huts | Full cycle | A train at scale 60 mph (HO: 0.31 m/s) moves |
|---|---|---|
| 10 | 40 ms | 12 mm |
| 20 | 80 ms | 25 mm |
| 30 | 120 ms | 37 mm |
| 40 | 160 ms | 50 mm |

Rule: a hut that misses 3 polls in a row (≈ 3 cycles) is marked lost. All its blocks become
**unknown (treated as occupied)** and its turnouts **unknown (treated as fouled)**, so the Pi stops
and alerts, per CLAUDE.md. A cut cable loses every hut past the cut, which fails safe.

### Wiring rules

- **Daisy chain only**: in and out at every hut, no star, no long stubs. Each hut has two 8P8C jacks
  (Cat5e in/out), and the stub from jack to transceiver stays on the hut's own board.
- **Cat5e**: pair 1 = A/B, pair 2 = signal ground (both wires), pairs 3–4 spare.
- **Terminate both ends only**: 120 Ω at the Pi adapter and at the last hut. The cheap blue MAX485
  modules have a 120 Ω resistor (and bias resistors) fitted on every board. Remove them on all but
  the end huts, or buy modules without them. Bias (fail-safe) resistors go at the Pi end only.
- **Isolated USB–RS-485 adapter at the Pi**, so the Pi's ground (which is the CSB1's ground through
  USB) is not tied to the hut bus ground a second time.
- Hut addresses set by DIP switch, so swapping a spare Mega needs no reflash. Labels from the
  Equipment Tags session.

## Power distribution

### Loads per hut (estimate, to be measured)

| Load | Current | Source |
|---|---|---|
| 3 × CJY fans, 12 V | 3 × 0.12 A = 0.36 A at full speed | owner's fan label |
| Mega 2560 + RS-485 + DCC optocoupler | about 0.1 A at 5 V (measure) | estimate |
| Lights | 16 × 10 mA = 0.16 A at 5 V (worst case, all lit) | LED specs not known yet (memory: `owner-led-stock`) |
| IR sensors, detectors, RFID | measure from datasheets when chosen | — |
| Servos (Maestro servo supply) | one moving at a time; stall current from the servo datasheet | — |

Worked example at 12 V: fans 0.36 A, plus about 0.3 A of 5 V load through a buck converter (about
0.15 A at 12 V). That is about **0.5 A per hut**, more while a servo moves.

### Recommended scheme

- **One 12 V accessory bus**, separate from DCC. It feeds every hut and is never connected to a
  rail.
- In each hut, a **12 → 5 V buck** for the Mega, lights and sensors, and a **12 → 6 V (or 5 V) buck**
  for the Maestro's servo supply. Fans run on 12 V through the MOSFET.
- Feed the bus from the middle of the layout, half going each way, or split it into sections with
  one supply each. Sections join grounds at one point only and never parallel their 12 V outputs.

Voltage drop with distributed loads ≈ I_total × R_loop / 2:

| Wire | Ω per m (one conductor) | 10 huts × 0.5 A over 26 m (half the layout) |
|---|---|---|
| 16 AWG | 0.0132 | 5 A × (2 × 26 × 0.0132) / 2 = **1.7 V** |
| 14 AWG | 0.00828 | **1.1 V** |
| 12 AWG | 0.00521 | **0.68 V** |

The bucks hold 5 V and 6 V regardless; the fans just spin a little slower at the far end. **12 or
14 AWG fed from the middle** is enough for about 20 huts. Fuse each bus branch at the supply.

## Grounding with DCC present

- DCC rails are an H-bridge output: both rails swing relative to the CSB1's ground. **Never tie any
  hut ground to a rail.**
- Block detectors (BD20) sense current with a transformer, so they are isolated from the track.
- The hut reads DCC through an **optocoupler (6N137 type)**, also isolated.
- The hut bus ground (12 V negative, RS-485 signal ground) is one net. It meets the Pi/CSB1 ground at
  most once, and with an isolated RS-485 adapter it doesn't meet it at all.
- Keep DCC feeders and the 12 V/RS-485 bundle apart where possible, and cross them at right angles.
  Twist the DCC bus.

## Failing safe: unknown never reads as clear

The Full-Size Layout Design session (docs/full-size-layout.md, PR 101) asked for these. They
follow CLAUDE.md: "Occupancy is never guessed ... unknown counts as occupied."

| Failure | What the Pi sees | How |
|---|---|---|
| Hut silent (power lost, cable cut, firmware hung) | every block and turnout of that hut UNKNOWN after 3 missed polls | polling, above |
| Detector unplugged | that block UNKNOWN, never CLEAR | **Each detector plug carries a presence wire.** One pin in the plug is tied to ground. The Mega reads it on a pulled-up input: high means unplugged, so the block is reported UNKNOWN. On the test table a pull-up alone reads an unplugged BD20 as CLEAR; this closes that gap |
| IR foul sensor unplugged | that turnout FOULED | same presence wire |
| Hut reset (brown-out, watchdog) | a "boot" flag and a reset counter in the next reply; blocks UNKNOWN until the hut has read every detector twice | the reply format |
| Hut stuck in its bootloader | silent, so UNKNOWN | RS-485 is on Serial1, so bus traffic never reaches the bootloader (it listens on Serial0/USB only). The 2026-12-11 stuck-bootloader case (memory: `mega-reset-bootloader-gap`) needed data arriving on the USB port during a reset, which can't happen here. The AVR watchdog restarts hung firmware |
| Two huts set to the same address | garbled replies fail the CRC | the Pi reports a duplicate address at start-up (each hut also reports its serial number) |

### Two RFID readers on one hut (a direction-pair block)

RFID readers only send. On the Mega, the Maestro only needs to receive. So:

- reader 1 → RX3 (D15),
- reader 2 → RX2 (D17), with TX2 (D16) still driving the Maestro.

The Maestro's position read-back then isn't available, so turnout position comes from a switch on
each throwbar (2 digital inputs, already in the pin budget).

### Lights per hut

The limits are 20 mA per pin (Arduino Mega 2560 datasheet; the ATmega2560's absolute maximum is
40 mA) and 200 mA through the chip's VCC and GND pins in total (ATmega2560 absolute maximum). 16 LEDs at 10 mA = 160 mA is within that. Past about 16 LEDs, or for brighter ones,
drive them through a ULN2803 (8 sinks, 500 mA each) or an I2C LED driver. The LED values are not
known yet (memory: `owner-led-stock`).

## Open questions for the owner

| # | Question | Who |
|---|---|---|
| Q1 | How many blocks, and how many turnouts, and which blocks pair as main + siding? | owner / Full-Size Layout Design |
| Q2 | Mega 2560 per hut (recommended), or Nano Every? | owner |
| Q3 | A Maestro in every turnout hut (Micro 6, recommended), or servos straight from the Mega in 1–2-servo huts? | owner |
| Q4 | Turnout commands from the CSB1 as DCC accessories (recommended), or from the Pi over RS-485 (needs an exception to the CLAUDE.md rule)? | owner |
| Q5 | RS-485 (recommended) or CAN? | owner |
| Q6 | The CJY fan's frame size and thickness (a photo or a ruler measurement) | owner |
| Q7 | Hut style (reference photos in `hardware/3d/block-hut/README.md`) | owner |

## Owner's decisions

None recorded yet.

## Not covered here

- Track power districts and boosters for 170 ft. The CSB1's current limit, and whether the full
  layout needs more boosters, belong with the Full-Size Layout Design session.
- What each light shows (Block Occupancy Lights and Turnout Stop Lights sessions).
- The RS-485 message format. It will be written with the firmware, after the owner picks the bus.
- Whether the CSB1 should see block occupancy directly when the Pi is offline. Today occupancy
  reaches only the Pi.

## Sources

- Pololu Mini Maestro 12 dimension drawing (usc03a, 2017-07-10), pololu.com/file/0J1173; Maestro
  comparison table and features, pololu.com/product/1352.
- Arduino Nano Every datasheet (ABX00028), section 7.1.
- Arduino Mega 2560 Rev3 board file `MEGA2560_Rev3e.brd` (content.arduino.cc/assets/MEGA2560_Rev3e.zip)
  for the outline and mounting holes; datasheet A000067.
- Arduino Servo library, `src/avr/ServoTimers.h`, `src/megaavr/ServoTimers.h`, `src/Servo.h`.
- Wire resistance: standard AWG copper values at 20 °C.
