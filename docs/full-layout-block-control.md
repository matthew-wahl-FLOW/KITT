# Full-size layout: per-block control

Study for the full-size layout (about 170 ft of track). It covers what each block's Arduino does,
how turnouts are driven, the bus back to the Pi, power and grounding.
The trackside hut that holds each block's electronics is in `hardware/3d/block-hut/`.

Started 2026-12-12 from the owner's request:

> for the full size layout, we will have a arduino for each block with the blocks that are part of a
> turnout (main and siding) sharing on arduino. this will power all the lights. can it manage the
> turnouts? do we need multiple minimaestros? (full layout is 170 ft in track distance)

Status: **partly decided** (see "Owner's decisions" at the end). Nothing is bought or wired. The
block and turnout counts are not known yet (Full-Size Layout Design session); every count below is a
worked example, and the tables say how to recompute.

**The test table is hut 0** (owner, 2026-12-12): it works exactly like a full-size hut, so whatever is
proved there carries over. It still has ONE Mega for all sensors and lights (owner rule); that Mega is
hut 0's Mega.

**No Maestro anywhere** (owner, 2026-12-12). The comparison that led there is kept below as history.

## Short answers

| Owner's question | Answer |
|---|---|
| Can the block Arduino manage the turnouts? | **Yes — decided.** The hut's Mega drives its turnout servos through a **PCA9685** 16-channel PWM board at 50 Hz on I2C, with ServoEasing for slow motion, and runs the IR foul check itself. The PCA9685 times the pulses in hardware, so the Mega being busy can't make servos jitter. |
| Do we need multiple Mini Maestros? | **No Maestros at all — decided.** The one the owner has is a spare/bench tool. Each turnout hut has its own PCA9685 servo board (16 channels covers any hut). One central servo controller can't work over 170 ft anyway: servo leads that long pick up DCC noise and lose voltage. |
| Which Arduino per block? | **Arduino Mega 2560 — decided**, the same as the test table (hut 0). Its 4 hardware serial ports cover the bus and two RFID readers, it has an I2C port for the PCA9685s, and it has pins to spare. The `kitt_mega` firmware, the pin inventory checks and the Cirkitt parts all carry over. |
| How do the Arduinos talk to the Pi? | **One RS-485 bus**, daisy-chained hut to hut on Cat5e, with the Pi as the only master polling each hut in turn through an isolated USB–RS-485 adapter. CAN is the runner-up. USB hubs and I2C extenders are not suitable over this distance. |
| How do turnout commands reach a hut? | **From the CSB1 as DCC accessory commands — decided.** Each hut reads the track's DCC signal through an optocoupler, decodes its own accessory addresses, checks its own IR foul sensor, then moves the servo. It reports the real position, or a refusal, to the Pi. This keeps the EX-CSB1 the only authority over motion (CLAUDE.md), and EX-RAIL routes still work if the Pi is offline (memory: `dcc-accessory-turnouts`). |

## What one hut does

Every block, or each main + siding pair, gets one hut. Two kinds share one printed shell:

| | Plain-block hut | Turnout hut (main + siding) |
|---|---|---|
| Arduino | Mega 2560 | Mega 2560 |
| Servo driver | none | 1 × PCA9685 at 50 Hz (I2C) |
| Light drivers | 1 × PCA9685 (I2C) if more lamps than spare pins | 2 × PCA9685 (I2C), see "Lights per hut" |
| Block detectors (BD20 or similar) | 1 | 2 |
| Turnout IR foul sensors | 0 | 1 per turnout (2) |
| Turnout position feedback | 0 | 1 per turnout (2), a switch on the throwbar (a PCA9685 can't read back) |
| RFID reader | 0 or 1 (6–8 on the whole layout, see `rfid-reader-options` in memory) | 0 or 1 |
| Lights | block occupancy lights | block occupancy lights + turnout stop lights |
| DCC input (optocoupler) | optional (fitted on every board, so any hut can take a turnout later) | yes |
| Temperature sensor + 3 fans | yes | yes |
| Bus | RS-485 in and out | RS-485 in and out |

The lights per block are designed by the Block Occupancy Lights and Turnout Stop Lights sessions
(memory: `kitt-structures-decisions`).

### Standard hut pin map (proposal, same on hut 0)

Because the test table is hut 0, this map must also fit the test-table Mega. Hardware Architecture &
Pin Map agreed it and wrote it up as the hut-0 proposal (shared notes `hut0-pin-map-proposal.md`).
It's flagged to Mom as a major change, and the owner decides. Inventory PR 119 keeps DCC on D19 until
then.

| Use | Pins | Mega pins (proposal) |
|---|---|---|
| USB serial, service only (flashing, bench) | 2 | D0, D1 |
| DCC input via optocoupler (6N137 proposed, not chosen) | 1 | **D2** (INT4, NmraDcc) |
| RS-485 bus | 3 | **Serial1**: TX1 D18, RX1 D19, driver enable D22 |
| RFID reader 1 | 1 | Serial2: RX2 D17 (as on the test table today) |
| RFID reader 2 (direction-pair block) | 1 | Serial3: RX3 D15 |
| PCA9685 boards | 2 | I2C: SDA D20, SCL D21. Servo board 0x42 (OE on D46, pulled up), turnout light boards 0x48–0x4B (OE on A13); on hut 0 the Pi temperature bar's board is 0x43 |
| Servo board OE | 1 | D46 |
| Block detectors | 2 | digital inputs |
| Detector and IR presence wires | 4 | digital inputs with pull-ups |
| IR foul sensors, receivers + pulsed emitters | 3 | one digital input per receiver; all emitters pulsed together from D23 |
| Turnout position switches | 2 | digital inputs |
| Temperature (thermistor, TMP36 or DS18B20) | 1 | an analog pin (or one digital pin for DS18B20) |
| Fans, three in parallel via a logic-level MOSFET | 1 | a PWM pin |
| Hut address (DIP switch, 5 bits = 32 huts) | 5 | digital inputs with pull-ups |
| **Total** | **≈ 30** | **of 70; lights are on the PCA9685s, so ≈ 40 spare** |

**What moves on the test table.** The Pi temperature bar (PR 86) used D2–D11. It moves onto its own
PCA9685 at 0x43, and Pi Temperature Lights agrees (its code doesn't change). That frees D2 for DCC and
D3 as a spare interrupt. Still open for the owner and the Mega Firmware session: hut 0 talking
RS-485, rather than USB to `mega_feed`.

### Why not a Nano Every

The Nano Every (ATmega4809) has 22 I/O pins and one free hardware serial port, Serial1 on D0/D1.
USB uses its own port. In a turnout hut:

- RS-485 takes Serial1, leaving no hardware port for an RFID reader. SoftwareSerial would carry it,
  but it blocks interrupts for every byte (about 1 ms per byte at 9600 baud), which corrupts incoming
  RS-485 bytes and DCC decoding.
- With CAN instead of RS-485, the MCP2515 module takes SPI (D10–D13) plus an interrupt pin. That
  leaves 22 − 2 (Serial1) − 5 (SPI + INT) − 2 (I2C) = **13 pins** for detectors, IR sensors,
  presence wires, temperature, fans and address: too few.
- It is 43.18 × 17.78 mm against the Mega's 101.6 × 53.3 mm, but the hut's size is set by the
  three fans side by side, not by the board (see the hut section).

A Nano Every makes sense only if the light count per hut turns out small and the owner wants the
cheapest node. Using one board type everywhere also means one spare fits any hut.

## Turnouts: servo driver

### Decided: PCA9685 on the Mega

Owner, 2026-12-12: "Turnout servos run from the Mega via a PCA9685 at 50 Hz (ServoEasing for slow
motion), with the IR foul check on the Mega."

From the NXP PCA9685 datasheet:
- 16 PWM outputs, 12 bits each. At 50 Hz one step is 20 ms / 4096 = 4.9 µs, about 0.4° on a servo
  with a 1000–2000 µs range over 90°.
- I2C, six address pins (up to 62 boards on one bus). The hut uses 0x40 for servos and 0x41 and up
  for lights, the same addresses on every hut.
- The pulses come from the chip's own oscillator, so the Mega's interrupts (DCC decoding, RS-485,
  RFID, temperature) can't make servos jitter. The oscillator isn't trimmed, so the firmware
  calibrates each board's frequency (the Adafruit library's `setOscillatorFrequency`).
- After power-up every output is off until the Mega writes it: no pulses, so the servos don't move.
  The firmware stores each turnout's last confirmed position and starts from that, not from the
  middle.
- An output-enable (OE) pin turns every output off at once. The Mega can hold OE high whenever a
  throw is not allowed.

**Throw sequence in the hut:**
1. The DCC accessory packet arrives (NmraDcc).
2. The Mega checks the IR foul sensor; unknown counts as fouled, so it refuses.
3. ServoEasing moves the servo slowly.
4. The pulses stop when the move is done (no buzzing).
5. The throwbar switch confirms the position.
6. The hut reports the result, or the refusal, on RS-485.

**Power:** the servos take their own 5 V supply on the PCA9685 board's V+ terminal (memory:
`arduino-own-power`), never the Mega's 5 V pin. Grounds are common.

**Servo board vs light boards:** the servo board must run at 50 Hz. On/off lamps can share it,
since a fully on or fully off output doesn't pulse. Dimmed lamps at 50 Hz would flicker, so lights go
on their own PCA9685s at a higher frequency (the chip reaches 1526 Hz).

### History: what was compared before the decision

#### What the Arduino can do

From the Arduino Servo library source (`arduino-libraries/Servo`):

| Board | Timers used | Servos | Cost |
|---|---|---|---|
| Mega 2560 | Timer5, then 1, 3, 4 (12 servos each) | up to 48 | 1–12 servos take Timer5 only: no `analogWrite` on D44, D45, D46 |
| Nano Every | one TCB (TCB2 by default) | up to 12 | no PWM on D11 |

Pulses are 20 ms apart and set in microseconds. A plain Mega can drive both servos in a turnout hut
with no extra board.

#### Servo library vs Maestro (superseded)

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

The study recommended a Maestro per turnout hut. The owner chose a PCA9685 instead. It gives the same
hardware-timed pulses, it isn't tied to a USB tool, it drives lights too, and it puts every hut and
the test table on one design.

### Who commands a throw (decided: A)

CLAUDE.md: "The EX-CSB1 is the only authority for track power and motion. Pi services authorize
actions and never actuate motors or servos directly. EX-RAIL must stay safe with the Pi offline."

| Option | Path | Pi offline | Notes |
|---|---|---|---|
| **A. DCC accessory (decided)** | Pi or EX-RAIL → CSB1 → DCC accessory packet on the track → hut's optocoupler → Mega (NmraDcc) → IR foul check → PCA9685 servo | EX-RAIL routes still throw | Standard model-railway practice. No extra command wire: every hut already has a DCC track feeder nearby. CSB1 turnouts defined as DCC accessories (`<T id DCC addr subaddr>`). With track power off, no packets go out, so no throws (a safe default). DCC is one-way: the hut reports the real position and any refusal over RS-485 |
| B. Pi over RS-485 | Pi → RS-485 → Mega → IR foul check → servo | no throws | Simpler firmware, but the Pi then actuates servos. That breaks the CLAUDE.md rule and needs the owner's explicit OK |
| C. CSB1 I2C to servo boards (PCA9685 / EX-IOExpander) | CSB1 I2C → … | yes | I2C is meant for a circuit board, not 170 ft. Differential I2C extenders exist, but a stuck bus stops every turnout. Not recommended. (In the decided design the PCA9685 sits on the hut Mega's own short I2C bus.) |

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
| Node side | USB cable | Wire library | MAX485-type module on a hardware serial port + 1 enable pin | MCP2515 + TJA1050 module on SPI + 1 interrupt pin |
| Verdict | **No**: length, resets, ground loops | **No**: length, no error detection | **Yes** | Good too; see below |

**Why RS-485 over CAN.** Both would work. RS-485 has the Pi as the single master polling one hut at a
time. That makes node loss obvious (no reply → unknown), keeps the Pi side a plain serial port as
`mega_feed` is today, and uses one of the Mega's hardware serial ports. CAN's advantage is that huts report changes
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
| Lights | 22 × 10 mA = 0.22 A at 5 V (worst case, all lit) | LED specs not known yet (memory: `owner-led-stock`) |
| IR sensors, detectors, RFID | measure from datasheets when chosen | — |
| Servos (PCA9685 V+ supply) | one moving at a time; stall current from the servo datasheet | — |

Worked example at 12 V: fans 0.36 A, plus about 0.3 A of 5 V load through a buck converter (about
0.15 A at 12 V). That is about **0.5 A per hut**, more while a servo moves.

### Where each hut's Mega gets its own supply (owner question Q10)

The owner, 2026-12-12: every Arduino gets its own supply, USB is data only, and the Arduino supplies
go on the same power bar as the CSB1. For the full-size huts Mom relayed it as "a local supply, or a
distributed low-voltage bus with a regulator per hut", so both are open:

| | Plug-in supply per hut | Low-voltage bus + regulator per hut (drawn below) |
|---|---|---|
| Matches "same power bar as the CSB1" | literally only for huts near the CSB1; the rest need outlets or power bars along the layout | in spirit: one bus supply on the CSB1's power bar, a dedicated regulator per Mega |
| Mains along the layout | yes, at every hut | no, 12 V only |
| A shared fault | no | a bus short takes out the huts on that branch (fused per branch) |

Either way the Mega takes 9 V on VIN/jack (or the 5 V pin only with USB VBUS broken). The owner picks.

### Recommended scheme (if the bus is chosen)

- **One 12 V accessory bus**, separate from DCC. It feeds every hut and is never connected to a
  rail.
- In each hut, a **12 → 9 V buck feeding the Mega's VIN/jack** for the Mega and its sensors. Don't
  feed the 5 V pin while USB is plugged in. Arduino's MEGA2560_Rev3e schematic shows a comparator
  (VIN/2 against 3.3 V) that, with nothing on VIN, turns on a MOSFET joining USB VBUS to the board's
  +5 V. A buck on the 5 V pin would then run in parallel with the Pi's USB 5 V, which breaks the
  owner's "USB is data only" rule. With 9 V on VIN, that MOSFET is off (above about 6.6 V, derived),
  and 9 V suits the Mega's LD1117 better than 12 V. Source: Component Datasheets, PR 123,
  `hardware/parts/arduino-mega-2560.toml`. The 5 V-pin route would need USB VBUS broken (a data-only
  cable), chosen at the bench. Then a **separate 12 → 5 V buck for the
  PCA9685 boards' servos and lights** (owner: "LED driver boards and servos on their own 5 V supply").
  Fans run on 12 V through the MOSFET.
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
| Hut stuck in its bootloader | silent, so UNKNOWN | RS-485 is on a hardware port other than Serial0, so bus traffic never reaches the bootloader (it listens on Serial0/USB only). The 2026-12-11 stuck-bootloader case (memory: `mega-reset-bootloader-gap`) needed data arriving on the USB port during a reset, which can't happen here. The AVR watchdog restarts hung firmware |
| Two huts set to the same address | garbled replies fail the CRC | the Pi reports a duplicate address at start-up (each hut also reports its serial number) |

### Two RFID readers on one hut (a direction-pair block)

RFID readers only send, so each needs just one RX pin: reader 1 on RX2 (D17), reader 2 on RX3 (D15).
That works if Serial1 is free for RS-485 (way out 1 above).

### Lights per hut

From the owner's decisions (memory: `kitt-structures-decisions`):
- 3 occupancy lights per block. Light 1 is wired to the BD20 itself, so 2 per block come from the
  hut.
- Each turnout has 3 signal heads × 3 lamps = 9.

| Hut | Lamps driven by the hut | PCA9685 light boards (16 each) |
|---|---|---|
| plain block | 2 | 0 (Mega pins) or 1 |
| turnout hut, 2 blocks + 2 turnouts | 2 × 2 + 2 × 9 = 22 | 2 |

PCA9685 outputs sink 25 mA each (NXP datasheet), so LEDs wire from the light supply through a
resistor into the output. The LED values are not known yet (memory: `owner-led-stock`). The Mega's own
pins stay within 20 mA per pin and 200 mA in total (Arduino Mega 2560 datasheet, ATmega2560
absolute maximum) for any lamps left on them.

## Open questions for the owner

| # | Question | Who |
|---|---|---|
| Q1 | How many blocks, and how many turnouts, and which blocks pair as main + siding? | owner / Full-Size Layout Design |
| Q5 | RS-485 (recommended) or CAN? | owner |
| Q7 | Hut style (reference photos in `hardware/3d/block-hut/README.md`) | owner |
| Q8 | Which PCA9685 board (its exact outline and holes are needed for the hut) | owner / Datasheets session |
| Q10 | Each hut Mega's own supply: a plug-in supply per hut, or the 12 V bus with a 9 V regulator per hut? | owner |
| Q9 | Approve the standard hut pin map (Pin Map's hut-0 proposal), and hut 0 on RS-485 instead of USB? | owner / Pin Map / Mega Firmware |

## Owner's decisions

All on 2026-12-12, given in this session (memory: `no-maestro-pca9685-hut0`, `dcc-accessory-turnouts`):

| # | Decision |
|---|---|
| Q2 | Arduino Mega 2560 in every hut. |
| Q3 | "Drop the Mini Maestro from the design entirely — test table and full-size layout. We want everything as transferable as possible: the test table should work exactly like a full-size hut ("hut 0"). Turnout servos run from the Mega via a PCA9685 at 50 Hz (ServoEasing for slow motion), with the IR foul check on the Mega. Keep the Maestro we own as a spare/bench tool only; nothing designed around it. Lift the PCA9685 "not for now" hold for servo and light boards." |
| Q4 | Turnouts are thrown by CSB1 DCC accessory commands, decoded in the hut. |
| Q6 | Fan: CJY 12 V 0.12 A, 40 × 40 × 10 mm. |

## Not covered here

- Track power districts and boosters for 170 ft. The CSB1's current limit, and whether the full
  layout needs more boosters, belong with the Full-Size Layout Design session.
- What each light shows (Block Occupancy Lights and Turnout Stop Lights sessions).
- The RS-485 message format. It will be written with the firmware, after the owner picks the bus.
- Whether the CSB1 should see block occupancy directly when the Pi is offline. Today occupancy
  reaches only the Pi.

## Sources

- NXP PCA9685 datasheet (16-channel, 12-bit PWM Fm+ I2C-bus LED controller).
- Pololu Mini Maestro 12 dimension drawing (usc03a, 2017-07-10), pololu.com/file/0J1173; Maestro
  comparison table and features, pololu.com/product/1352 (history section only).
- Arduino Nano Every datasheet (ABX00028), section 7.1.
- Arduino Mega 2560 Rev3 board file `MEGA2560_Rev3e.brd` (content.arduino.cc/assets/MEGA2560_Rev3e.zip)
  for the outline and mounting holes; datasheet A000067.
- Arduino Servo library, `src/avr/ServoTimers.h`, `src/megaavr/ServoTimers.h`, `src/Servo.h`.
- Wire resistance: standard AWG copper values at 20 °C.
