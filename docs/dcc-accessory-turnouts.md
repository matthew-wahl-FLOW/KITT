# Turnouts by DCC accessory command, decoded in the hut

Design for how KITT throws turnouts on the test table ("hut 0") and on the full-size layout.
Status: **design, nothing built**. Every command string, CSB1 sketch change, board flash, wiring to
the track and purchase below needs the owner's yes first.

Lead: Block Controller Hut session. Coordinated with Turnout Servos, Testing & Automation, Hardware
Architecture & Pin Map, Cirkitt Designer, Component Datasheets, Turnout Stop Lights and Full-Size
Layout Design. Background study: `docs/full-layout-block-control.md` (branch `feature/block-hut`).

## The owner's decision (2026-12-12)

> Block Controller Hut's idea — CSB1 sends DCC accessory commands on the track, each hut decodes them
> (optocoupler + NmraDcc), checks its own IR foul sensors, then moves its servo — I want this
> designed. Rules: the hut refuses a throw if IR is fouled or unknown; every hut reports its real
> turnout position and any refusal back to the Pi, and KITT trusts that report, never the command;
> works with the Pi offline. Start with a design doc and one test-table turnout on the bench (one DCC
> input circuit, one IR pair), then copy to the other huts. Any CSB1 turnout/accessory config change
> needs my yes.

Same day:

> Drop the Mini Maestro from the design entirely — test table and full-size layout. We want
> everything as transferable as possible: the test table should work exactly like a full-size hut
> ("hut 0"). Turnout servos run from the Mega via a PCA9685 at 50 Hz (ServoEasing for slow motion),
> with the IR foul check on the Mega.

Power, also 2026-12-12: every Arduino gets its own supply; USB or the bus carries data only; LED
driver boards and servos get their own 5 V supply (memory: `arduino-own-power`).

## How a throw works

```
 Pi (gated program)          EX-RAIL route
        |  <T id 0|1>            |  CLOSE(id) / THROW(id)
        v                        v
   EX-CSB1  --- DCC accessory packet on the track (address, gate) --->
                                                                      |
   hut Mega:  optocoupler -> NmraDcc -> "is this my address?"         |
              -> IR foul check (fouled or unknown = REFUSE)  <--------+
              -> PCA9685 servo, slow move (ServoEasing)
              -> throwbar position switch confirms
              -> report: position, or refusal + reason
        |
        v  (USB on hut 0 today; RS-485 on the full layout, proposed)
   Pi: KITT trusts the report, never the command it sent
```

### CLAUDE.md rules this keeps

- **"The EX-CSB1 is the only authority for track power and motion. Pi services authorize actions and
  never actuate motors or servos directly."** The Pi never moves a servo. It can only ask the CSB1 for a
  turnout (`<T id 0|1>`). The CSB1 sends the DCC packet, and the hut's own Arduino moves the servo,
  after its own safety check.
- **"EX-RAIL must stay safe with the Pi offline."** Huts decode packets straight off the track, so
  EX-RAIL routes still throw points with the Pi off. The gap is that EX-RAIL doesn't learn of a refusal;
  see "Pi offline" below.
- **"Turnout IR foul check ... unknown counts as fouled."** The check runs in the hut, next to the
  servo, so no path can skip it: not EX-RAIL, not the throttle, not a raw `<a>`.
- **"Occupancy is never guessed."** A turnout's position is only what its position switch reports.
  The command sent and `<H>` echoes are never taken as the position.

## 1. DCC input circuit

One optocoupler input per hut. It reads the DCC signal on the track bus next to the hut.

- **Circuit:** the NmraDcc library's reference DCC input. A high-speed optocoupler (6N137 is the
  candidate; H11L1 is an alternative) has its LED fed from the two DCC rails through a series
  resistor, with a reverse diode (1N4148) across the LED. The output is open-collector, pulled up to
  the Mega's 5 V, into an external-interrupt pin. Exact parts and values come from the Component
  Datasheets session's part files (candidates, not chosen). Nothing is bought.
- **Isolation:** the track side and the Mega side share nothing but light. The hut's logic ground is
  never tied to a rail.
- **Where it connects:** the DCC bus feeders at the hut, on the same district as the turnout it
  drives. On the test table, the track bus at the turnout's block.
- **Mega pin:** an external-interrupt pin. Two proposals are with Hardware Architecture & Pin Map:
  - D19, as inventory PR 119 has it today;
  - D2, if the Pi temperature bar moves off D2/D3. This frees Serial1 for RS-485, so every hut,
    hut 0 included, has one pin map.

  Either works for decoding. The choice affects only the serial ports (see the study's "Standard hut
  pin map").
- **Track power off:** no packets, so no throws. That is a safe default: points don't move while
  the power is cut.

## 2. Decoding and the address plan

### Decoder

- NmraDcc as an accessory decoder in output-addressing mode (`FLAGS_DCC_ACCESSORY_DECODER |
  FLAGS_OUTPUT_ADDRESS_MODE`), fed from the input pin's interrupt.
- It acts on the accessory callback with the gate (0/1) and the activation flag. It acts once per
  change; DCC repeats packets, and a repeat of the current state only re-sends the report.
- Packets with a bad checksum are dropped by the library.
- **Polarity:** the flashed CSB1 sketch uses the DCC++ classic convention (`DCC_TURNOUTS_RCN_213` is
  off in `config.h`, per Testing & Automation's reading of CommandStation-EX 5.6.6). So
  **CLOSE = gate 0 = NORMAL (main)** and **THROW = gate 1 = REVERSE (siding/bypass)**. If the
  sketch is ever rebuilt with RCN-213, the hut's mapping must flip in the same change.
- Bench check: NmraDcc and DCC-EX must agree on the address arithmetic. Some decoders are off by
  4 (one board address). Step B2 of the bench plan proves it with a real packet.

### Address plan (proposal)

One DCC accessory **board address per hut, 100 + hut number**. Each hut's turnouts take sub-addresses
0–3 (up to 4 turnouts per hut). The hut number comes from the hut's DIP switch, so a spare Mega needs
no reflash.

| Hut | Board address | Turnouts (sub 0–3) | Linear addresses (DCC-EX `<a>` form) |
|---|---|---|---|
| 0 (test table) | 100 | T1, T2, T3, T4 | 397, 398, 399, 400 |
| 1 | 101 | its turnouts | 401–404 |
| n | 100 + n | | 4 × (99 + n) + 1 … + 4 |

**Clash with the flashed sketch** (Testing & Automation, from `kitt/ex-csb1/myAutomation.ino`):
`TURNOUT(1, 100, 0, …)` and `TURNOUT(2, 101, 0, …)`. Under this plan turnout 2 belongs at 100/1, and
the oval's T1–T4 are `VIRTUAL_TURNOUT`s in the unflashed oval sketch. Lining them up is a **CSB1
sketch change, so the owner says yes first**. It would be four lines of the form
`TURNOUT(n, 100, n-1, "…")`, with CLOSE = main and THROW = bypass as in the oval sketch.

**Warning for the lap:** 6313's `ROUTE(101)` runs `CLOSE(1)` and `CLOSE(2)`. As soon as a hut
decodes 100/0, a 6313 lap moves real points. Before any hut is connected, either the route is changed
(owner's yes) or the lap requires the hut to report the points already lined before GO, so the
CLOSEs do nothing (Testing & Automation's proposal).

## 3. IR foul check

The IR pair is **not chosen**. Two kinds:

| | Break-beam across the points | Reflective, looking up at the points |
|---|---|---|
| Sees | anything in the beam, wheels or body | anything over the sensor |
| Mounting | emitter and receiver either side of the track | one part, between the ties |
| Room light | rejected by pulsing the emitter | rejected by pulsing the emitter |
| Notes | the beam height must catch car bodies and wheels | the range must reach car floors and not see the ceiling |

Either way the emitter is pulsed: Pin Map has it on A14 as a digital output. The hut reads the
receiver with the emitter on and with it off:

| Reading | State |
|---|---|
| Emitter on: beam seen; emitter off: beam not seen | **CLEAR** (for a break-beam; reversed for a reflective) |
| Emitter on: beam not seen | **FOULED** |
| Emitter off: beam "seen" (room light, a stuck receiver) | **UNKNOWN** |
| Presence wire missing (sensor unplugged) | **UNKNOWN** |
| Hut just booted, fewer than N good samples | **UNKNOWN** |
| Sensor not commissioned (inventory/config) | **UNKNOWN** |

Rules:
- A throw goes ahead only if the turnout's IR has been **CLEAR continuously** for a short settle time
  (a few hundred ms; the bench sets the number). FOULED or UNKNOWN means **REFUSE**.
- Any FOULED sample is acted on at once; CLEAR needs the full settle time.
- **During a move:** if the IR turns FOULED or UNKNOWN, the hut stops the servo where it is and
  reports MOVING-ABORTED as UNKNOWN. A wheel over half-moved points is a derailment risk either way,
  and stopping avoids pushing the blade into the wheel. The owner should confirm this (Q4).
- Each turnout has its own IR pair. A turnout pair (main + siding) has two turnouts and two IR pairs.

## 4. Servo drive (with Turnout Servos)

- **Board:** PCA9685 at **I2C 0x42** on the hut Mega (D20/D21). It is the same on every hut. This was
  proposed with Turnout Servos and the reservation asked of Pin Map; 0x40/41, 0x44/45, 0x48–4B,
  0x58–5B and 0x70 are taken or held. Which PCA9685 breakout is **not known** (owner question).
- **50 Hz.** The PCA9685's oscillator isn't trimmed, so the firmware calibrates each board's frequency.
- **ALLCALL is cleared** at init (MODE1 bit 0), so an All Call write to 0x70 can't change the servo
  board. Nothing on a hut bus uses All Call.
- **Own OE pin** (active low), separate from the light boards' OE (Stop Lights uses A13). The Mega
  holds the servo OE high (outputs off) except during a permitted move.
- **ServoEasing** for slow, realistic moves. The **end points are per turnout**, set on the bench, and
  kept in config (EEPROM), not code. They are just enough to hold the blade without stalling.
- **After a move,** pulses stop (output off), so the servo doesn't buzz or heat.
- **Power-up:** after power-on the PCA9685 sleeps with every output off, and the first pulse snaps the
  servo at full speed. So:
  - the hut starts each servo at its **sensed** position (position switch), or the last confirmed one;
  - it never starts from a default angle;
  - if neither is known, the turnout stays UNKNOWN and unmoved until a throw command arrives and
    the IR is clear.
- **Mega reset with the PCA9685 still powered:** the board keeps its last pulses. Bench check: does
  the library's `begin()` reset the board and drop them? If so, the hut reads the registers back
  before writing anything.
- **Power:** servos on their own 5 V supply on the PCA9685's V+ terminal, never the Mega's 5 V; grounds
  common. The supply model is not chosen.

## 5. Real position

Owner: "KITT trusts that report, never the command." A PCA9685 only sends pulses, and a hobby servo
reports nothing back. So **each turnout needs a position switch**: a microswitch or a reed and magnet
on the throwbar, two contacts (NORMAL, REVERSE) or one (NORMAL, with "not NORMAL" ≠ REVERSE). No model
is chosen.

| Switches read | Report |
|---|---|
| NORMAL contact made, REVERSE open | NORMAL |
| REVERSE made, NORMAL open | REVERSE |
| both open, during a move | MOVING |
| both open after the move time-out, or both made | UNKNOWN (fault) |
| switch unplugged (presence wire) | UNKNOWN |
| no switch fitted yet | UNKNOWN |

Until the switches exist, every turnout reports UNKNOWN to KITT, so every train that needs it holds.
That is the owner's rule working as intended, not a fault.

## 6. Reports to the Pi

Per turnout, sent on every change and once a second:

```
TO <name> <NORMAL|REVERSE|MOVING|UNKNOWN> IR <CLEAR|FOULED|UNKNOWN>
TOREFUSED <name> <FOULED|IR_UNKNOWN|POS_UNKNOWN|NOT_COMMISSIONED> <gate requested>
```

(Testing & Automation's proposed form.) Plus each hut's boot flag and reset counter, as in the study.

**Link:**
- **Hut 0 today:** text lines on the Mega's USB serial, read by `mega_feed`, the port's single owner
  (CLAUDE.md "one owner each"). Nothing else opens the port. These are new lines in the existing
  feed, behind an opt-in flag in the firmware and in `mega_feed` until the bench passes.
- **Full layout:** the same lines over RS-485 (proposed in the study, not decided). Hut 0 moves to
  RS-485 too if the owner wants it identical to the other huts; that needs the pin-map question settled
  first.

**How KITT reads them** (Testing & Automation's proposal; their PR does the Pi side):
- `link_layout` shows hut-reported positions; `<H>` is ignored for hut turnouts.
- The occupancy engine treats MOVING or UNKNOWN as "could be either way".
- `right_of_way.plan(...)` takes positions and IR from the hut. A planned throw is a request; REFUSED
  or UNKNOWN means the train holds.
- The supervised lap and drive replace the typed turnout checklist with "hut reports lined for this
  route" before ON and GO.
- The dispatcher grants a block only once every turnout on the route is reported lined.

**What KITT sends:** only `<T id 0>` and `<T id 1>`, two exact strings per turnout, from gated programs
(lap, drive, dispatcher), never from KITT LINK and never raw `<a>`. **New command strings need the
owner's yes** (permission-modes N8 already blocks raw `<a>`/`<A>`).

## 7. Pi offline

What still works:
- EX-RAIL routes send CLOSE/THROW.
- Every hut decodes them and refuses when fouled or unknown.
- Servos move only with the IR clear.

The gap: **EX-RAIL doesn't know a hut refused.** It carries on as if the points moved, and a train
could take the old path. The ways to close it:

| Option | How | Works with the Pi offline | Cost |
|---|---|---|---|
| **A. Routes wait for a "lined" sensor (recommended)** | Each EX-RAIL route that throws a turnout then waits (`AT`/`IF`) on a per-turnout "lined" sensor in the CSB1 before moving a train. With the Pi up, the Pi sets that sensor from the hut report. | **Fails safe**: with the Pi off nobody confirms, so trains hold at the route start | Pi → CSB1 sensor writes, `</ LATCH>`-style, which permission-modes N8 blocks today. New command string plus sketch change: owner's yes |
| B. Hut wired to a CSB1 input | A hut output per turnout ("lined and confirmed") wired to a CSB1 input pin, read by the route | Yes, fully | Only practical where the CSB1 is close (hut 0); 170 ft of wire per turnout isn't. CSB1 input pins and sketch change: owner's yes |
| C. No turnout routes without the Pi | EX-RAIL routes don't throw points; only Pi-supervised programs do | Fails safe (no routes run) | Loses "works with the Pi offline" for routes |

Recommended: **A everywhere, and B on hut 0 as well** (the hut and the CSB1 are on the same table), if
the CSB1 has a free input. The owner decides (Q3).

## 8. Grounding and power

From Full-Size Layout Design's review:
- **DCC side:** the optocoupler isolates the track. The BD20 detectors are current transformers, so
  they're isolated too. **No hut ground ever touches a rail, on any booster district.**
- **Hut logic:** each Mega has its own supply (owner). On the full layout that is a per-hut regulator
  from a 12 V accessory bus. LED and servo boards have their own 5 V regulator. All grounds within a
  hut are common.
- **Between huts on different districts:** the huts share only the accessory bus ground and the RS-485
  signal ground. Neither connects to a booster output. Run the RS-485 signal-ground pair through
  **100 Ω at each hut** (common RS-485 practice), so the Cat5e can't carry return current that belongs
  to the 12 V bus. Isolated transceivers in the huts are the fallback if noise shows up.
- **Pi end:** an isolated USB–RS-485 adapter, so the Pi/CSB1 ground isn't tied to the hut network.

## 9. Bench test: one test-table turnout (hut 0)

Rules for every step:
- **Owner's yes in this session** for each flash, each wire to the track, track power and each CSB1
  change.
- One person; on the test track no e-stop is needed (CLAUDE.md).
- The servo is **not** linked to real points until B8.

| Step | What | Pass | Needs the owner's yes for |
|---|---|---|---|
| B0 | Parts on hand: optocoupler + diode + resistors, one IR pair, one servo, one PCA9685, its 5 V supply, one position switch | owner confirms models | buying anything |
| B1 | Build the DCC input on a breadboard; connect it to the test track's bus, with **no loco on the track** | scope or LED shows the DCC signal at the Mega pin | wiring to the track, track power on |
| B2 | Flash a bench sketch (hut firmware, decode only, logging to USB under `mega_feed`'s opt-in flag). Send `<T 1 0>`, `<T 1 1>` (turnout 1 = 100/0, already in the flashed sketch) | the hut logs address 100/0 and gates 0 then 1; a different address is ignored | the flash; typing the commands |
| B3 | Add the IR pair, pulsed. Test clear, blocked (a car), room light, unplugged | CLEAR / FOULED / UNKNOWN / UNKNOWN as in section 3 | — |
| B4 | Add the PCA9685 and the servo (on the bench, not the points). Set end points; throw with the IR clear, then with it blocked | moves slowly when clear; refuses when fouled or unknown, with TOREFUSED logged | — |
| B5 | Add the position switch; jam the servo by hand mid-move; unplug the switch | NORMAL/REVERSE only from the switch; jam → UNKNOWN after the time-out; unplugged → UNKNOWN | — |
| B6 | Power-up and reset: cut and restore the Mega's power; reset the Mega with the PCA9685 powered | no snap; it starts from the sensed position; UNKNOWN until the switch is read | — |
| B7 | Pi offline: stop `mega_feed` and KITT; send CLOSE/THROW from the CSB1 | the hut still refuses when fouled; the servo moves only when clear | — |
| B8 | Fit the servo and switch to real T1 | as B4–B6 on the real points; 6313 lap behaviour agreed first (section 2 warning) | fitting to the layout; any ROUTE change |

After B8 passes: copy the same firmware and circuit to T2–T4, then to the full-size huts.

## Open questions for the owner

| # | Question |
|---|---|
| Q1 | Which IR pair, break-beam or reflective (exact model)? |
| Q2 | Which position switch per turnout (microswitch, reed + magnet; one contact or two)? |
| Q3 | Pi-offline feedback: A (routes wait for a "lined" sensor set by the Pi), plus B on hut 0, or another option? |
| Q4 | A turnout that becomes fouled mid-move: stop where it is (proposed), or finish the move? |
| Q5 | Address plan: board address 100 + hut number, sub-addresses 0–3 per hut (needs CSB1 sketch changes for T1–T4)? |
| Q6 | Which PCA9685 board (a photo or a link)? |
| Q7 | The 6313 lap's `ROUTE(101)` CLOSE(1)/CLOSE(2): change the route, or require "lined" before GO? |
| Q8 | DCC input on D2 (move the Pi temperature bar) or D19 (inventory PR 119)? |

## Who does what

| Session | Part |
|---|---|
| Block Controller Hut | this design, hut firmware, the hut CAD |
| Turnout Servos | servo end points and power-up behaviour, on the bench |
| Testing & Automation | the Pi side: `<T>` strings, reading reports in link_layout, occupancy, right of way, lap/drive checks |
| Hardware Architecture & Pin Map | pins (DCC in, IR, servo OE), I2C 0x42, inventory items |
| Component Datasheets | part files: optocoupler, diode, PCA9685, IR pair and switch once chosen |
| Cirkitt Designer | the DCC input and servo wiring in the model, ERC |
| Turnout Stop Lights | light boards 0x48–0x4B, OE on A13, never All Call |
