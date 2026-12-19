# Track Lift: design

Status: **draft for the owner's review, 2026-12-12.** Nothing is built, bought or wired. No code in
this document may run on hardware until its own design is approved and the owner says yes (section 12).

## 1. What the lift does

From the owner (2026-12-11):

- It **lowers the train carrying the beer** from the layout to human level, and raises it back.
- On the full-size layout the **programming track is on the lift too**, so it can also bring a loco
  down for programming with DecoderPro.

The Track Lift is part of Beer Delivery. It is **not** the Beer Elevator: the elevator is a separate
machine, designed elsewhere (its handover goes to Mom). This design only keeps its interfaces
compatible with a separate elevator (section 10).

What the owner has not given yet, and this document does not guess:

| Needed | Why | Ask |
|---|---|---|
| Layout rail height above the floor, at the lift | sets the travel | measure, mm |
| "Human level": the lower stop height | sets the travel | the height you want the train at, mm |
| Where the lift goes on the test table | joint position, which block it splits, frame space | photo of the spot, plus which block/track |
| Space under and beside that spot | frame, motor, guides, enclosure | photo looking under the table, and the clear width/depth |
| Longest train the lift must carry | deck length | which loco + which cars, or the length over couplers |
| Weight of that train with a full can | load sizing | weigh it (kitchen scale), g |
| Which can (355 mL or 473 mL)? | load and car height | one word |
| Full layout: where the lift and its programming track will be | second lift design pass | later, when the full layout is drawn |

Rule for every number in this file: it comes from the owner's measurement or photo
(`use-owner-references`). Where a value is still missing it is written as a symbol (H_top, H_low,
L_deck, m_train) and the sizing is shown as a formula.

## 2. Requirements

R1. Carry one train (loco + cars + one full can) between two stops: **TOP** (aligned with the layout
rails) and **LOW** (human level). No intermediate stops are used by KITT.

R2. At TOP the lift's rails line up with the layout rails closely enough for wheels to cross
without a bump or derailment, every time, held by mechanical locks, not by the motor.

R3. **No move unless** the lift section and the approach track are unpowered (confirmed by a sense
input, not assumed from the relay command) and the locks are confirmed released.

R4. **No track power on the lift unless** the lift is confirmed locked at a level and not moving.
Power at TOP comes from the main bus. Power at LOW is off, except the programming feed when the
owner selects programming (section 9).

R5. Nothing can fall off the open edge: while the lift is not locked at TOP, the approach track
on the layout side is unpowered and a physical stop blocks the gap (section 5.4).

R6. Every unknown or conflicting reading stops the lift and reports a fault. The lift never moves
on a guess about where it is (section 8).

R7. A hardware e-stop removes motor power without software (section 7).

R8. Pinch points at human level are guarded, the lift moves slowly, and raising from LOW needs a
person to confirm hands clear (section 7.3, owner decision Q6).

R9. The Pi only **requests** moves, through one gate (`lift_feed`) over one polled RS-485 bus
(section 6). The lift's own
controller decides whether a move is safe and runs it. With the Pi offline, the lift holds still
and safe.

R10. Its controller, port owner and message format do not depend on the elevator, and the elevator
can be added later with the same pattern (section 10).

## 3. Mechanism options

Load and travel are unknown until section 1 is answered, so each option is judged on how it
behaves, and sized by formula:

- Travel `T = H_top − H_low` (mm).
- Moving mass `m = m_train + m_deck` (the deck includes its rails, locks' moving halves, sensor
  targets). Design for **2 × m** to cover friction, a misaligned guide and the deck being heavier
  than drawn.
- Speed: a target of **about 10–20 mm/s** is proposed (owner decision Q4). Slow enough that a hand
  in the way is felt before it is pinched, and the move still takes well under a minute for any
  table-height travel: move time = T ÷ speed. The owner chooses the final number.

| Option | How it holds on power loss | Alignment at TOP | Noise / speed | Complexity | Notes |
|---|---|---|---|---|---|
| **A. Lead screw + stepper** (recommended) | A self-locking screw (small lead, e.g. 2 mm per turn) does not back-drive: the deck stays put | screw + locks; repeatable | quiet, slow by nature | low: motor, coupler, screw, nut, 2 guide rails, 1 bearing block | Speed = lead × rev/s. A 2 mm lead at 5–10 rev/s gives 10–20 mm/s. Long decks: two screws turned by one motor through a closed belt, so they can't drift apart |
| B. Belt + stepper | Back-drives: needs a brake or a counterweight to hold | belt stretch; locks do the work | fast, quiet | medium: idlers, tensioner, brake | Speed is easy, holding is not. Fails unsafe if the belt slips |
| C. Rack and pinion | Back-drives unless a worm gear drives it | good with a stiff rack | medium | medium–high: printed racks wear | A worm drive fixes holding but adds parts |
| D. Counterweight + cable winch | Balanced, so little holds it, but a snapped cable drops one side | cable stretch | quiet | high: pulleys, cable, weight, a guard round the weight | Adds a falling mass at human level; not recommended |
| E. Linear actuator (motor + screw in one) | Usually self-locking | good | slow, can be noisy | lowest build effort | Limited stroke lengths; built-in limit switches can't be read by our controller unless they're wired out. Possible if a stroke fits T |
| F. Scissor lift | Depends on the drive | sways at full height | — | high | Not recommended: pinch points everywhere |

**Recommendation: A, lead screw and stepper**, because:

1. It holds the deck with the power off, so a power cut, an e-stop or a crashed controller leaves
   the deck where it is (fail-safe), not dropping.
2. Position can be checked two ways: the step count **and** the switches, so a slip shows up as a
   disagreement (section 8).
3. A stepper driver with a current limit (e.g. a TMC2209 class driver) limits the force on a
   trapped hand, and can report a stall.
4. Every part is common, cheap and prints or bolts to the Central Control Enclosure's style of
   printed parts plus small machine screws.

Not decided here: one screw or two (depends on L_deck and how stiff the deck is), guide type
(round rods and linear bearings, or MGN rails), and the screw's lead. These follow the owner's
measurements.

## 4. Sequence of a move

The lift controller runs this sequence by itself. The Pi asks for "go to LOW" or "go to TOP" and
reads the result.

```
LOCKED_TOP --request LOW--> CHECKS --> POWER_OFF --> UNLOCK --> MOVING_DOWN --> AT_LOW --> LOCK --> LOCKED_LOW
LOCKED_LOW --request TOP + hands-clear--> CHECKS --> UNLOCK --> MOVING_UP --> AT_TOP --> LOCK --> POWER_ON --> LOCKED_TOP
any state --fault / e-stop / STOP--> HALTED (motor off, power to the lift and approach stays off)
```

Step by step (going down; going up is the mirror):

1. **Checks** (all must be true, or the request is refused with the reason):
   - locked at TOP: TOP limit made, LOW limit open, both lock pins confirmed engaged;
   - nothing straddles the joint: the joint beam is unbroken (section 5.3);
   - the train on the lift is fully on the deck: the deck's own occupancy sensor and the joint beam
     agree; a train half on and half off is refused;
   - the Pi has said the loco is stopped. This is a Pi-side check (speed 0 acknowledged by the
     CSB1), sent with the request. The controller can't see DCC speed, so it also relies on step 2;
   - no fault latched, e-stop not pressed.
2. **Power off**: open the lift-section relay and the approach relay. Then wait until the DCC sense
   inputs on the lift rails and on the approach rails both read **no DCC** for a set time (e.g.
   0.5 s). If they don't, stop and fault: power off is never assumed from the relay command.
3. **Unlock**: drive the lock pins out. Wait until **both** lock switches read released. Timeout →
   fault.
4. **Move**: enable the driver, ramp up, run toward LOW with two limits: a step budget (the
   measured travel plus a small margin, set in commissioning) and a time budget. Stop at the LOW
   limit switch. Any of these ends the move as a fault: budget used up without the switch; the TOP
   switch still made after the first few mm; a stall report; the over-travel switch.
5. **Lock**: drive the lock pins in. Wait until both lock switches read engaged. Timeout → fault.
6. **Locked at LOW**. Power stays off at LOW (the train doesn't need it there). The programming
   feed is a separate, explicit request (section 9).

Going up, step 6 becomes: **power on** only at TOP, only after the locks are confirmed, and only if
the Pi asks for it (so a lap or run decides when the train may move again). Power-on is confirmed by
the DCC sense input reading DCC; no DCC after power-on → fault.

## 5. Locks, interlocks and sensing

### 5.1 Mechanical locks

The motor is not trusted to hold alignment. At each level two lock pins (one per end of the deck)
go into hardened holes or slots on the frame. Each pin has its own **engaged** switch. The pin is
driven by a small servo or a push-pull solenoid (owner decision Q3):

- **Servo pin**: holds its position unpowered only if the linkage is over-centre; slower; easy to
  print.
- **Solenoid, spring to engage**: the spring pushes the pin in, power pulls it out. On power loss
  the pins **engage** (fail-safe): the deck is held wherever it is, and a pin hitting the deck side
  mid-travel just rides on it until the next hole. Recommended.

The pin and hole also do the final alignment, so the hole is tapered (a cone on the pin).

### 5.2 Limit switches

Per level, one **limit** switch (where the controller stops) and one **over-travel** switch a little
beyond it, so four in all.

- All are **normally closed** and wired so that a broken wire reads the same as "switch hit" (open
  circuit = stop). The controller sees a broken wire as a fault, not as a position.
- Over-travel switches sit in the **motor driver's enable chain** in hardware, together with the
  e-stop (section 7). They stop the motor even if the firmware is wrong.
- The limit switches are read by the controller and also count as "at level" only together with the
  lock switches.

### 5.3 Joint beam (nothing across the gap)

An IR break-beam across the joint between the layout and the deck, at wheel/frame height, read by
the lift controller. Broken beam = something is across the joint = no move. This is the lift's
equivalent of the turnout IR foul check. Unknown (sensor not answering, both emitter and receiver
not confirmed at start-up) counts as blocked.

### 5.4 Approach protection

When the deck is not locked at TOP, the end of the layout track at the joint is an open edge.
Two protections, both needed:

1. **Approach section**: a short electrically isolated section of layout track before the joint,
   fed through its own relay on the lift controller. It is powered only while the deck is locked at
   TOP. A train that runs onto it while the lift is away stops dead (it sees no DCC).
2. **A physical stop** at the edge (a hinged or sprung bumper that the deck pushes out of the way
   as it locks at TOP, and that springs back up as the deck leaves). This catches a loco coasting
   on momentum or keep-alive capacitors, which the dead section alone won't stop. Shape and
   mechanism depend on the photos (section 1).

The approach section is also a block for the occupancy logic (section 8.3).

Where the deck sits is not known yet (section 1). If it is a stub at the end of a spur, there is one
joint. If it sits in a through track (a main or a siding), **both ends** are joints: each gets its own
joint beam, approach section, edge stop and DCC sense, and both must pass every check in section 5.6.

**Signals** (CROR signals at the delivery spot, Turnout Stop Lights session, draft PR 129): a signal
that lets a train onto or off the deck reads the lift's state from `lift_feed`. It may show anything
other than Stop only when the latest `STATE` is `LOCKED_TOP` with `dcc` on for the lift and the
approach, the joint beam clear, no fault or e-stop, and the line is fresher than 2 s. Anything else,
including no answer, a stale line, any move, `LOCKED_LOW` or `UNKNOWN`, means Stop.

### 5.5 Track power to the lift

- The lift's rails get DCC only through the **lift-section relay** on the lift controller.
- Relay contacts are **normally open**: unpowered controller = lift rails dead.
- The relay coil is energised only in `LOCKED_TOP` with power requested by the Pi, or in
  `LOCKED_LOW` with programming selected (section 9).
- A **DCC sense input** (a bridge rectifier and opto-isolator across the lift rails, and another
  across the approach rails) tells the controller whether DCC is actually there. A welded relay
  shows up as "DCC present while the relay is open" → fault, no move.
- Power for the lift rails is cut **by the lift, not by the CSB1**. The CSB1 stays the authority for
  the whole layout's power and can kill everything. The lift can only take its own section away.
  This is one more cut in series, never a path that powers anything the CSB1 has turned off.

### 5.6 Interlock summary

| Action | Allowed only when |
|---|---|
| Move (either way) | DCC sense says lift **and** approach dead; both locks released (confirmed); joint beam clear; no fault; e-stop chain closed; Pi request with "loco stopped" |
| Energise lift rails (main) | Locked at TOP (limit + both lock switches); not moving; Pi asked; no fault |
| Energise approach | Locked at TOP; not moving; no fault |
| Energise lift rails (programming) | Locked at LOW; main feed relay open and confirmed; owner selected programming; no fault (section 9) |
| Release locks | Lift and approach confirmed dead; a move has been accepted |

## 6. How the Pi commands it

### 6.1 Controller board: decided, its own board

The lift gets **its own controller board**, close to the lift, which runs the sequence and the
interlocks of sections 4–5 by itself. The Pi never drives the motor, the locks or the relays directly
(CLAUDE.md: Pi services authorize, they don't actuate).

**Owner, 2026-12-12 (Control Room, relayed by Mom): "Yes, the lift gets its own board".** This ends
the "ONLY ONE MEGA FOR NOW" rule for the lift. The question put to the owner was: the lift needs
22–26 signals and the shared Mega has only about 16 free, so give the lift its own board, so its
interlock also works if the Pi or the Mega is down. Pin space, from the Hardware Architecture & Pin
Map session (2026-12-12): free pins on the shared Mega, counting everything proposed, are 34 of 70
on main, then about 22 after the temp bar (PR 85), about 17 after EPICAC's holds (PR 108), about 16
after the turnout OE pin, and about 4–6 if the block lights went on direct pins.

The board follows the **approved hut-0 pattern** where it fits (memory `no-maestro-pca9685-hut0`,
owner approved the hut-0 pin map 2026-12-12; `docs/full-layout-block-control.md` on the Block
Controller Hut branch):

- **Arduino Mega 2560**, the same board as every hut, so one spare fits anywhere. The lift needs
  22–26 signals (section 11.3); a Mega has room to spare. C++ like `kitt_mega`, flashed with
  `arduino-cli`. Not the MicroPython ESP32 sketched in `firmware/lift_controller/` (section 13).
- **RS-485 to the Pi on Serial1 (D18/D19)**, with the driver enable (DE/RE) on D22, as in the hut
  map. **Never Serial0**: D0/D1 and USB are for flashing and service only. Because bus traffic never
  reaches Serial0, a reset can't leave the board stuck in its bootloader (the 2026-12-11 bench gap).
- **Polled by id**: the lift is a node with its own address, set by DIP switch like a hut, so a spare
  Mega needs no reflash. The Pi is the only bus master (section 6.2).
- **Its own supply** (section 11.2), not USB. Motor, solenoids, relays and LEDs have supplies sized
  for them, never through the board's regulator; grounds are common.
- Isolated inputs: DCC sense through optocouplers; nothing on the board is ever tied to a rail
  (the hut grounding rules).

What the hut pattern doesn't cover, the lift does its own way: no DCC accessory decoding for moves (a
lift move needs the Pi-side checks of section 4 and a person, so EX-RAIL can't start one), no
PCA9685 for the motor or locks (they're driven directly by the board's pins through drivers).

The shared Mega keeps only display, if wanted later: it may show lift state from what the Pi reports.
The two lift rows in `hardware/wiring/inventory.toml` (`lift_limit_up` on Mega A8, `lift_limit_down`
on A9, and `lift_drive`) move to the lift board. The Hardware Architecture & Pin Map session adds the
lift board as a planned board, and every pin is agreed with that session.

### 6.2 Talking to the Pi: polled RS-485, one gate

- **One bus owner.** The Pi's USB–RS-485 adapter has exactly one owner program: `hut_bus`
  (`services/pi_services/hut_bus.py`, proposed by the Block Controller Hut session, PR 122; not built). It holds the port with
  `flock`, polls every node in turn, and is the only thing that writes to the bus. On the test table,
  before any hut is on RS-485, the lift may be the bus's only node; the software is the same.
- **The adapter's USB identity** (from EPICAC, `docs/epicac.md` 3.2): it is opened only by its
  `/dev/serial/by-id/...` name, never `/dev/ttyUSB1`. No CH340-based adapter, because the CSB1 is
  `1a86:7523` and the two could swap after a reboot, so a lap could open the bus or the bus owner the
  CSB1. An isolated, FTDI-class adapter (the hut wiring rule) with its own serial number. Its id goes to EPICAC
  so the panel shows bus traffic, read only.
- **One gate for lift commands: `lift_feed`.** It doesn't open any port. It is the only client the
  bus owner accepts lift commands from, and it holds the lift's allowlist. Other programs talk to
  `lift_feed` on a Unix socket (`$XDG_RUNTIME_DIR/kitt-lift.sock`), **one commanding client at a
  time**; any number of read-only listeners (KITT LINK through `link_tap`). Anything not on the
  allowlist is dropped and logged.
- **Frames** follow the hut bus (proposal, PR 122, pending the owner's OK): start byte `0x7E`,
  address (bit 7 set in a reply), command, sequence, length (0–64), payload, CRC-16/CCITT-FALSE over address
  to payload, big-endian. Bytes `0x7E`/`0x7D` from the address through the CRC are byte-stuffed
  HDLC style (`0x7D`, then the byte XOR `0x20`); length and CRC cover the unstuffed bytes. A reply's
  address byte is the node address OR `0x80`. A bad CRC is dropped and counts as a missed poll. The lift answers only its
  own poll, within 5 ms, and never sends on its own. **Lift bus address: 48** (Block Controller Hut's
  plan: 0 = hut 0, 1–47 block huts, 48 lift, 49 Beer Elevator if it gets a board, 63 never used).
- **Command sequence number** (in the hut bus frame, PR 122): sequence 0 is a plain status poll;
  commands use 1–255 per node, wrapping 255 → 1. Every reply echoes the last sequence the lift
  accepted or refused, with the result. `hut_bus` resends with the **same** sequence when a reply is
  lost, and the lift then re-sends the result without acting again, so a retried `LOW` or `MAIN ON`
  never runs twice. After a lift reset its first command counts as new, and the reply's boot flag
  tells the Pi, which treats the lift as UNKNOWN until it has a full state (section 8.1). Logical
  messages:

| Pi → lift (in a poll) | Meaning |
|---|---|
| status poll | every cycle; the reply is the lift's state |
| `LOW <token>` | request a move to LOW. `<token>` = the Pi's "loco stopped" confirmation id, logged |
| `TOP <token>` | request a move to TOP (still needs the hands-clear button, Q6) |
| `MAIN ON` / `MAIN OFF` | lift rails on the main feed (accepted only in LOCKED_TOP) |
| `PROG ON` / `PROG OFF` | programming feed (accepted only in LOCKED_LOW, section 9) |
| `STOP` | stop now; any client of `lift_feed` may send it, always accepted |
| `B<letter>` | beer-order light row (section 6.3); display only |

| Lift → Pi (in the reply) | Meaning |
|---|---|
| identity | firmware name `lift`, version, DIP address, board serial number; a reply that doesn't name the lift firmware means the wrong node: no command is sent to it |
| boot flag, reset counter | set after any reset (brown-out, watchdog); the Pi treats the lift as UNKNOWN until the next full state |
| state | `<name> pos=<steps> locks=<a><b> lim=<top><low> beam=<0/1> dcc=<lift><appr>` |
| `REFUSED <request> <reason>` | a request failed a check (section 4 step 1) |
| `FAULT <code> <text>` | latched fault; the lift is halted |
| `ESTOP` | the e-stop chain is open |

- **Lost link, Pi side**: 3 missed polls in a row and the lift is **lost**: its state is UNKNOWN,
  every signal at the lift shows Stop, and any route across the joint is refused.
- **Lost link, lift side (deadman)**: during a move, if no poll addressed to the lift arrives for
  1 s, the board stops the move and latches a fault. A lift halted mid-travel is safe (screw holds,
  locks spring in, power stays off), and needs a person to look before it moves again. A
  locked-and-still lift just stays as it is.
- **Faults are latched** on the board. Clearing one needs a local reset button on the lift (owner
  decision Q7), so nobody clears a lift fault remotely without seeing it.
- Dry run by default: `lift_feed --simulate` talks to a simulated lift; it sends to the real bus
  only with `--arm-live`, like `prog_reader`, and only once step 6 of section 12 is approved.

KITT LINK stays view only: it shows the lift's state from the tap and never sends anything.

### 6.3 Beer-order light row (proposed, pending the owner)

The owner wants a blue "beer being ordered" light row on the lift too, matching EPICAC's
(EPICAC proposal, `docs/epicac.md` section 7.3, PR 102; Mom is putting it to the owner). If approved:

- `lift_feed` works out the state with `services/pi_services/beer_signal.py` (it reads
  `beer_queue.json` only) and sends `B<letter>` (`u a d q i n`) to the lift board in its polls, as
  part of its allowlist.
- The lift board draws it with the same `row_brightness()` curves, so it looks like EPICAC's row,
  and shows off after 5 s with no `B` letter.
- It is display only: it shares no pins, timers or decisions with the motion and interlock code, and
  a broken light row never stops or allows a move.
- LED count and placement on the lift wait for the photos (section 1). Parts: row 24 in 11.1.

## 7. E-stop and human safety

### 7.1 Hardware e-stop

A latching, normally closed, mushroom e-stop at the lift (and on the full layout, the layout's own
e-stop chain in series). Opening it:

- cuts the **stepper driver's motor supply** through a contactor/relay (not just its enable pin),
  in series with both over-travel switches;
- drops the lift-section and approach relays (their coil supply runs through the same chain);
- is read by the controller as a sense input, so the Pi is told `ESTOP`.

Releasing the e-stop does **not** restart anything: the board stays halted until the local reset
(Q7). This matches "power-off on a fault, no power-on after one without a fresh start".

Owner decision Q5: CLAUDE.md allows no e-stop for live tests on the test track. The lift is a
moving machine at hand height, so this design asks for an e-stop on the lift **even on the test
track**.

### 7.2 Force and speed

- Stepper driver current set as low as reliably lifts 2 × m; stall detection on as an extra (not
  relied on).
- Speed capped in firmware (Q4) with gentle ramps.

### 7.3 Pinch points and hands

- The open sides of the travel at human level get a printed or acrylic guard; the moving deck's
  edges are kept away from the frame by a set gap (to be set from the photos).
- Going down is the "delivery" direction and may be automatic when a beer run asks for it, if the
  owner agrees (Q6).
- **Going up from LOW needs a person to press a "raise" button on the lift** (hands clear, can
  taken). The Pi's `TOP` request only arms it; the button starts it, within a time window. This
  stops the lift from rising into someone reaching for their beer.

## 8. Never guess, stop on doubt

### 8.1 Where is the lift?

The board's position is the combination of switches, never the step count alone:

| TOP limit | LOW limit | Locks | State |
|---|---|---|---|
| made | open | both engaged | LOCKED_TOP |
| open | made | both engaged | LOCKED_LOW |
| open | open | any | between levels: UNKNOWN unless a move is in progress |
| made | made | any | impossible: wiring fault → FAULT |
| made or open | — | one engaged, one not | FAULT (lock jammed or racked deck) |

At power-up the board starts in **UNKNOWN** unless the switches say LOCKED_TOP or LOCKED_LOW
exactly. From UNKNOWN it never moves by itself. Recovery is a **slow homing move** that a person
starts with the local button (with the Pi's request), in a direction the person chooses, to a
limit switch; then it locks and checks as usual. It doesn't keep a "last position" from before the
reset.

### 8.2 Cross-checks during a move

- Step count vs switch: the limit switch must arrive within the commissioned step count ± margin,
  and the start switch must open within the first few mm. Either wrong → FAULT (slipped coupler,
  jammed nut, broken switch wire).
- Time budget per phase (power-off confirm, unlock, move, lock).
- DCC sense must stay "dead" through the whole move.
- Joint beam must stay clear through the whole move (something poking into the gap stops it).

### 8.3 Fit with the supervised-run rules and occupancy

- The deck is its own block (call it `LIFT`), and the approach section is a block too. Occupancy
  comes from sensors plus logic and is labelled like every other block (sensor / logic /
  sensor+logic / unknown). Unknown counts as occupied.
- A route or run that crosses the joint is refused unless `lift_feed` reports `LOCKED_TOP` with
  main power on, fresh (within 2 s). Stale or missing = refused. This is checked like a turnout's
  IR foul check.
- A lap or drive never requests a lift move. The lift is moved only by a beer-run step or by a
  person (admin mode in KITT LINK later, or the local buttons), each with its own approval when it
  is built.
- A detector reporting a train on the deck while the lift is at LOW and nothing is accounted for
  there halts the system, as for any block.
- The supervised drive's checklist (test track) gets one more item once a lift exists on it: "lift
  locked at TOP, joint clear".

## 9. Programming track on the lift (full-size layout)

On the full layout the programming track is on the lift (owner, 2026-12-11). The CSB1's second
output (track B) is its programming track today (`prog_reader` reads `TRACK B` there).

Two ways to wire it (owner decision Q8):

- **9a. Same rails, switched feed.** The lift rails have a changeover: main feed (track A, via the
  lift relay) **or** programming feed (track B), never both. A break-before-make relay pair, with
  the programming side allowed only in LOCKED_LOW and only after the main side is confirmed open
  by DCC sense. The beer loco can be programmed in place. Recommended.
- **9b. A separate programming spur** on the deck, permanently on track B, plus the main rails.
  Simpler wiring, but a loco has to be moved between them by hand.

With either, at LOW:

1. A person asks for programming (KITT LINK admin, later; or a local switch on the lift).
2. The lift board connects the programming feed (`PROG ON`), confirmed by DCC sense.
3. The person runs **DecoderPro** as today. DecoderPro owns the CSB1 port while it runs; KITT laps,
   the dispatcher and `prog_reader` leave the port alone then (CLAUDE.md port rules, unchanged).
   KITT sends nothing to the CSB1 for programming; the lift only switches its own rails.
4. `PROG OFF` before any move; the board refuses a move while programming is connected.

Nothing here uses JMRI beyond DecoderPro (jmri-role-kitt).

On the test track there is no programming track on the lift unless the owner wants one (Q8).

## 10. Keeping the elevator separate

The elevator is designed elsewhere. To stay compatible without designing it:

- The lift owns only its own board, bus address, gate (`lift_feed`, `kitt-lift.sock`) and pins. It
  shares no pins, relays or motor supply with the elevator.
- The message shape (identity, boot flag, state, `REFUSED`, `FAULT`, `ESTOP`, `STOP`) is generic, so
  an elevator controller can be another node on the same RS-485 bus with its own address and gate.
- The e-stop chain can run through both machines in series (one press stops both) without either
  depending on the other's controller.
- Hand-off between the lift and the elevator (if the can goes from the train at LOW into the
  elevator, or the other way round) is a **beer-run step on the Pi** that reads both machines'
  states. Neither controller waits for or commands the other. That step is designed with the Beer
  Delivery Runs and Beer Elevator sessions once the elevator handover is in.

## 11. Parts list and signals (draft)

Every part below is a **type, not a choice**. Sizes follow the owner's measurements (section 1).
Pin numbers are agreed with the Hardware Architecture & Pin Map session; wiring is drawn in the
Cirkitt Designer; frame and enclosure follow the Central Control Enclosure session's printed-parts
style (printed parts plus small machine screws, heat-set inserts).

### 11.1 Parts

| # | Part (type) | Qty | Purpose | To decide |
|---|---|---|---|---|
| 1 | Lift controller: Arduino Mega 2560 (hut standard; owner Q1 yes) | 1 | runs the sequence and interlocks | genuine board; exact listing confirmed by the owner |
| 1b | RS-485 transceiver module on Serial1 (hut standard) | 1 | bus to the Pi | same module as the huts; terminator only if the lift is a bus end |
| 1c | Address DIP switch (hut standard) | 1 | the lift's bus id | — |
| 1d | Isolated USB–RS-485 adapter at the Pi (not CH340) | 0–1 | bus master's port | shared with the huts; only if the lift comes first |
| 2 | NEMA 17 stepper motor | 1 | drive | torque from 2 × m and the screw lead |
| 3 | Stepper driver, current-limited, stall detect (TMC2209 class) | 1 | drive | — |
| 4 | Trapezoidal lead screw + anti-backlash nut | 1–2 | lift | length = T + nut + bearings; lead (2 mm proposed for self-locking) |
| 5 | Flexible coupler, end bearing block (KFL/KP type) | 1–2 each | screw mounting | screw diameter |
| 6 | Closed GT2 belt + pulleys (only with 2 screws) | 1 set | keep two screws in step | only if 2 screws |
| 7 | Linear guides: rods + bearings, or MGN rails + carriages | 2 | keep the deck square | type and length |
| 8 | Lock actuators: spring-engage push-pull solenoids (or servos) | 2 | lock pins | Q3 |
| 9 | Lock-engaged microswitches | 2 | confirm locks | — |
| 10 | Limit switches, NC microswitches | 2 | TOP / LOW stop | — |
| 11 | Over-travel switches, NC microswitches | 2 | hardware stop in the enable chain | — |
| 12 | E-stop, latching mushroom, NC contacts | 1 | hardware stop | where on the frame (Q5) |
| 13 | Relay/contactor for the motor supply in the e-stop chain | 1 | cuts motor power | coil voltage |
| 14 | Track relays (rated for the CSB1's track current) | 2–3 | lift main feed, approach feed, (programming changeover, Q8) | contact rating ≥ the CSB1 track current limit |
| 15 | DCC sense circuits (bridge rectifier + opto-isolator + resistor) | 2–3 | is DCC really on/off | — |
| 16 | IR break-beam pair | 1 | joint beam | — |
| 17 | Deck occupancy sensor (IR or current sense like the BD20) | 1 | train fully on the deck | type, with Train Detection |
| 18 | Buttons: "raise" (hands clear), "reset" (local fault reset), optional "programming" | 2–3 | people at the lift | Q6, Q7, Q8 |
| 19 | Status LEDs (state, fault) | 2 | at the lift | — |
| 20 | Motor PSU (12 or 24 V DC), fused | 1 | stepper + solenoids | rating from motor + solenoids |
| 20b | Lift board supply (its own; owner 2026-12-12) | 1 | powers the lift controller board | input, rating and model: section 11.2 |
| 21 | Approach-section rail gaps / insulated joiners | 2 | isolate the approach section | where (photos) |
| 22 | Edge stop (sprung/hinged bumper) | 1 | open-edge protection | shape from photos |
| 23 | Printed frame, deck, guards; M3/M4 machine screws, heat-set inserts | set | structure | with Central Control Enclosure |
| 24 | Blue LEDs + resistors (or one PWM row) for the beer-order light row | ? | section 6.3, if the owner approves | count and placement from the photos |

### 11.2 Power for the lift board

The owner's yes to Q1 (2026-12-12) gives the lift board **its own supply**, as in the hut pattern.
It is not powered from the Pi's USB; USB is plugged in only for flashing and service. (The shared
Mega stays on USB power until the owner says otherwise; that is a separate decision.) The motor, lock
solenoids, relays and LEDs are powered from supplies sized for them, never through the board's
regulator, and grounds are common. The inventory gets a `psu_lift` item next to the lift board item
(kind "power", board "none", like `psu_mega`), added by the Hardware Architecture & Pin Map session.
Nothing is marked to buy until the owner confirms the exact part.

The hut design feeds a Mega with **9 V on VIN/the barrel jack**, not 5 V on the 5 V pin: with
nothing on VIN, the Mega joins USB VBUS to its 5 V rail, so a supply on the 5 V pin would run in
parallel with whatever USB is plugged in for service (`docs/full-layout-block-control.md`, from the
Mega Rev3e schematic via the Component Datasheets session). The lift follows that.

Questions for the owner:

1. The hut pattern feeds 9 V into the barrel jack/VIN. Is that right for the lift board too?
2. Should the lift board's supply be its own plug-in adapter, or a converter fed from the lift's motor
   PSU (row 20)?
3. Which exact supply (make and model) do you want to use? Please send a photo of its label if you
   already have one.
4. Should the lift board's supply also run through the e-stop chain, or stay on so the board can still
   report the e-stop to the Pi? (Recommended: it stays on; only the motor supply and the track relays
   are cut.)

### 11.3 Signals on the lift controller

| Signal | Dir | Count | Notes |
|---|---|---|---|
| STEP, DIR, EN | out | 3 | to the stepper driver |
| Driver UART / DIAG (stall) | in/out | 1–2 | optional |
| Lock actuators | out | 2 | via MOSFET drivers |
| Lock-engaged switches | in | 2 | NC, pull-up |
| Limit TOP, LOW | in | 2 | NC, pull-up |
| Over-travel / e-stop chain sense | in | 1 | reads the hardware chain; the chain itself is not on a pin |
| Track relays: lift main, approach, (prog) | out | 2–3 | via transistor drivers |
| DCC sense: lift, approach, (prog) | in | 2–3 | opto outputs |
| Joint beam | in | 1 | receiver output |
| Deck occupancy | in | 1 | |
| Buttons: raise, reset, (prog) | in | 2–3 | |
| Status LEDs | out | 2 | |
| Beer-order light row | out (PWM) | 1+ | section 6.3, if approved |
| RS-485 on Serial1 (D18/D19) + DE/RE (D22) | — | 3 | hut standard; to the Pi's bus master |
| Address DIP switch | in | 6 | hut standard (6 bits; the lift is 48) |
| USB (Serial0) | — | — | flashing and service only, never the Pi link |
| **Total** | | **31–35** | fits the Mega 2560 easily |

The two lift rows already in `hardware/wiring/inventory.toml` (`lift_limit_up` on Mega A8,
`lift_limit_down` on A9, `lift_drive` with 3 digital pins) predate this design. With Q1 answered,
they move to the lift board, which frees A8/A9 on the shared Mega. The Hardware Architecture & Pin
Map session makes that change and assigns the lift board's pins.

### 11.4 Pin plan (lift board, Mega 2560)

Recorded by the Hardware Architecture & Pin Map session in `hardware/wiring/inventory.toml` on board
`lift` (PR 132, no conflicts; see `python3 -m services.pi_services.kitt_inventory --pins --board lift`). Hut-standard pins are kept where they apply. **Reset rule:** an AVR's pins are
inputs (floating) at reset and while the bootloader runs, so every output that moves or powers
something has an external resistor that holds it OFF: motor disabled, solenoids unpowered (pins
spring in), track relays open. A board that is reset, unflashed or dead therefore leaves the lift
still, locked and unpowered.

| Pin | Signal | Dir | Held at reset by |
|---|---|---|---|
| D0/D1 | USB, flashing and service only | — | — |
| D18/D19 | RS-485, Serial1 (hut standard) | — | — |
| D22 | RS-485 DE/RE (hut standard) | out | pull-down (receive) |
| D3 | stepper STEP | out | pull-down |
| D4 | stepper DIR | out | pull-down |
| D5 | stepper EN (active low on TMC2209-class drivers) | out | **pull-up = driver disabled** |
| D6 | driver DIAG (stall) | in | — |
| D16/D17 | driver UART, Serial2 (optional) | — | — |
| D7, D8 | lock solenoid A, B (MOSFET gate) | out | pull-down = unpowered = engaged |
| D9 | lift main-feed relay | out | pull-down = open |
| D10 | approach relay | out | pull-down = open |
| D11 | programming changeover relay (Q8) | out | pull-down = main side, programming disconnected |
| D12 | second approach relay (through-track deck only) | out | pull-down = open |
| D24, D25 | lock A, B engaged switch | in | pull-up |
| D26, D27 | limit TOP, LOW (NC) | in | pull-up |
| D28 | e-stop / over-travel chain sense (via opto) | in | pull-up |
| D29, D30, D31 | DCC sense: lift, approach, programming | in | pull-up |
| D32 | joint beam | in | pull-up |
| D33 | second joint beam (through-track deck only) | in | pull-up |
| D34 | DCC sense, second approach (through-track deck only) | in | pull-up |
| D36 | deck occupancy | in | pull-up |
| D37, D38, D39 | buttons: raise (hands clear), local reset, programming | in | pull-up |
| D40, D41 | status LEDs: state, fault | out | — |
| D44 | beer-order light row (PWM; same pin as EPICAC's row on hut 0) | out | pull-down = dark |
| A0–A5 | bus address DIP, 6 bits (the hut standard); lift = 48 | in | pull-up |

That is 41 pins counting the optional ones, of 70. Untouched: D2 (the huts' DCC input), D20/D21
(I2C, if a PCA9685 is ever wanted), SPI D50–D53.

## 12. Build order and approvals

Small PRs. Nothing touches hardware without the owner's yes in the session that does it.

1. **This design** (docs only). Owner review; answers to section 1 and section 14.
2. **Lift state machine + simulator** (Python, stdlib): the sequence of section 4 and the
   interlocks of section 5 as a pure state machine, with a simulated lift (switches, DCC sense,
   beam, motor, faults). Exhaustive unit tests: every interlock row, every fault, power-up in every
   switch combination, lost polls, e-stop at every step. No hardware.
3. **`lift_feed` with `--simulate`**: the lift gate (socket, allowlist, one commanding client), the
   lift's frames on the RS-485 bus (with the Block Controller Hut session's bus master), lost-link
   and boot-flag handling; tests with a fake bus. Off by default, `--arm-live` refused until step 6
   is approved.
4. **Inventory and wiring**: lift items and pins (Pin Map session), lift wiring in Cirkitt (Cirkitt
   session), frame and enclosure parts (Central Control Enclosure session).
5. **Lift firmware** (Arduino C++), generated to match the state machine in step 2, with the same
   test vectors run against a host build. Not flashed.
6. **Bench commissioning**, motor disconnected, then connected without a deck, then with an empty
   deck, then with a train, each step its own owner yes: switch checks, DCC sense checks with the
   CSB1, lock checks, step-count commissioning, fault injection (pull a switch wire, block the beam,
   press the e-stop mid-move).
7. **KITT integration**: occupancy blocks `LIFT` and approach, the route check of section 8.3, the
   beer-run step, a KITT LINK view. Any KITT LINK control button is admin mode and a new design.

Approval rule: code that **moves the lift or switches track power** (steps 5–7) needs its own design
approval before it is written to run on hardware, and the owner's yes before it runs.

## 13. The old `firmware/lift_controller` draft

`firmware/lift_controller/lift_controller.ino` (MicroPython for an ESP32) is a placeholder and should
not be used. Problems found, for the record:

- it turns lift track power **on at boot** without knowing where the lift is;
- it releases the locks **before** cutting track power, and never confirms either;
- it never checks that the locks or the starting limit switch are in the expected state before moving;
- it restores track power at TOP without confirming the locks engaged;
- a timeout fault can be left by any new `LOWER`/`RAISE` command (no latch), and there is no e-stop
  input or approach protection.

Step 5 replaces it; removing the draft is part of that PR.

## 14. Owner decisions

| # | Question | Recommendation |
|---|---|---|
| Q1 | Lift safety inputs on the lift's own board, an exception to "all sensors on the Mega"? | **Decided 2026-12-12: "Yes, the lift gets its own board"**, hut-0 pattern (section 6.1) |
| Q2 | Mechanism | Lead screw + stepper, self-locking lead (section 3) |
| Q3 | Lock actuator | Spring-engage solenoid pins with switches (section 5.1) |
| Q4 | Speed | about 10–20 mm/s, owner picks (section 3) |
| Q5 | E-stop on the lift even on the test track | Yes (section 7.1) |
| Q6 | Lowering automatic for a beer run; raising needs the local "raise" button | Yes (section 7.3) |
| Q7 | Lift faults cleared only by a local reset button | Yes (section 6.2) |
| Q8 | Full layout programming: switched feed on the lift rails (9a) or separate spur (9b); any programming on the test-track lift? | 9a; none on the test track unless wanted |

| Q9 | Blue beer-order light row on the lift, like EPICAC's (Mom is asking) | Yes if approved there; display only (section 6.3) |

And the measurements and photos in section 1.
