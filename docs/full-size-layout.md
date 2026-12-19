# Full-size layout: scaling plan

Started 2026-12-12. Owner: "have someone begin thinking about designing everything we're doing but for
the new full size layout in parallel. we will give it a floor plan and wall power outlet locations with
power specs."

**Updated 2026-12-19 for later decisions.** Length: the full layout is about 100 ft now, with room left for
about 170 ft later (D-224); this plan designs for 100 ft and leaves room for 170 ft. Detectors, gaps,
turnouts, the hut link, microcontrollers and power are brought in line with D-203, D-204, D-206, D-207,
D-213, D-214, D-215, D-218 and D-228 where marked below.

This is a **plan, not a layout**. No floor plan, track plan or outlet list has arrived yet, so this file
draws no blocks, picks no positions and sizes nothing that depends on the room. It goes through each
thing KITT does on the 4' x 8' test table and says what changes at full size (about 100 ft of track now,
room for about 170 ft later (D-224); one Arduino per block, with a turnout's main and siding sharing one:
the board count is open, see section 6). Each point ends as either:

- **OWNER:** a decision for the owner, or
- **ASK <session>:** a question for the session that owns that part of KITT.

Nothing here changes the test table. The test table keeps its rules (one Mega, one person, no e-stop
needed) while this plan runs in parallel.

## 0. Waiting on the owner

Nothing in sections 1-12 gets sized or placed until these arrive. Sketches, photos with a tape measure
in them, or CAD/track-planning files are all fine.

1. **Room floor plan:** inside wall lengths, ceiling height, and where the doors, windows, posts and
   stairs are.
2. **Benchwork:** table or shelf outlines, their heights and depths, and how people reach the middle
   (aisles, duck-unders, lift-outs).
3. **Track plan,** if one exists: the drawing or file, with the turnout sizes (#4, #5, #6...), sidings,
   reversing loops or wyes, and grades. If none exists yet, say so. KITT will not invent one.
4. **Fixed stations:** where the fridge/dispense point, the beer elevator and the lift, the ordering
   station, the control enclosure and the beer trains' parking siding should go.
5. **Wall outlets:** for each outlet, its position (wall, distance from a corner, height), which
   circuit it is on, the breaker size (15 A or 20 A), whether it is GFCI, what else shares that circuit
   (fridge, heater, lights), and whether it is switched.
6. **Track and trains:** rail code and brand, the most locos running at once, and which of them have
   sound.

Once these arrive, section 13 lists what gets built from them.

## 1. DCC power: districts and boosters

**Test table:** one EX-CSB1. Output A (MAIN, 5 A) feeds the whole oval and output B is the programming
track. The CSB1 trips at about 5 A (the 4,998 mA limit seen in the lap logs). A short anywhere stops
everything.

**Full size:** about 100 ft of track now (about 170 ft later, D-224) will not run from one 5 A output.
Size the districts and boosters for 100 ft and leave room to add districts for the extra 70 ft.

- **Districts.** Split the track into power districts, each with its own short-circuit protection, so
  a derailment stops one district instead of the whole layout. Size each district by the most locos
  that can be in it at once, using **measured** draw. KITT can measure each roster loco's running and
  stall current from the CSB1's current reading during a lap. Sound locos and lit passenger cars draw
  more than plain locos.
- **Where the extra current comes from (OWNER):**
  - (a) the CSB1 as command station, plus separate boosters, one per district or one per few
    districts, fed the DCC signal from the CSB1; or
  - (b) one larger booster, with electronic circuit breakers splitting it into districts; or
  - (c) a mix of the two.

  Before choosing a model, check that it works with DCC-EX: how the CSB1 hands its DCC signal to a
  booster, and whether a second CSB1 can run as a booster. This isn't verified here.
- **Boundaries.** Gap **both rails** wherever two boosters meet. A loco crossing between boosters
  needs them in phase and on a common reference, following the booster maker's instructions. Inside a
  district, every block boundary gets a double (both-rail) gap (D-214), so the per-block detector gaps
  (section 2) are double gaps, not single-rail as on the first test table.
- **Reversing loops and wyes,** if the track plan has any, each need an auto-reverser (or a booster
  output set up for reversing). `occupancy.toml` already supports `reversing_sections`.
- **Bus and feeders.** Run a heavy twisted bus along each district, with short feeders to every
  piece of rail. Cirkitt's checks already flag 22 AWG feeders as marginal at 4 ft and failing at 6 ft
  (docs/cirkitt-designer.md). Every block gets Cirkitt's predicted "quarter test", and then the real
  one: a coin across the rails must trip that district's protection.
- **Programming track:** stays on the CSB1's output B, at a spot the owner chooses near the enclosure.
- **Cirkitt Designer (answered 2026-12-12):** the wiring model can already describe a district: the
  booster as a place whose part drives DCC, the bus as a chain of wires between terminal strips (each
  segment with its gauge and length), feeders from each terminal strip to its rail section, and each
  block's trains as a load. The per-wire checks and the solver then give gauge, voltage drop and
  current out to the far end of a run. Three gaps are on Cirkitt's list:
  - rail resistance per metre, measured on the layout or taken from a cited source, never guessed;
  - a "coin across the rails at X" short test over the whole path, compared with the booster's
    trip current (at least twice the trip);
  - generic terminal-strip and bus-bar parts.

  None of these are needed until the layout model exists.
- **ASK Central Control Enclosure:** whether boosters live in the enclosure (long bus runs out to each
  district) or out at the districts (the DCC signal and a supply run out instead).

## 2. Block detection

**Test table:** one NCE BD20 on B1's feeder, read by the Mega on pin 24. It is uncommissioned right
now (2026-12-12). The other five blocks have no detector.

**Full size:** the owner's rule is "full layout gets detectors on every block". Occupancy is never
guessed. Unknown counts as occupied, and the full-system commissioning test must prove every sensor
sits at its assigned block.

- **One detector per block:** one BD20 per block, on the red feeder (D-213, which supersedes the earlier
  rule that only the black wire wraps through the BD20), read by that block's Arduino (section 6).
  Double rail gaps at every block boundary (D-214). The BD20 is rated for boosters up to 12 A. Long blocks can false-trigger and need a
  desensitising resistor. Cirkitt already checks BD20 turns against booster size.
- **Block length (OWNER, once the track plan arrives):** each block needs to hold the longest train
  that must stop in it, plus stopping distance. That includes the beer trains with their momentum and
  the longest freight with 645 and 688.
- **Turnout blocks:** a turnout's main and siding are separate blocks with separate detectors. They
  share one Arduino, as the owner decided.
- **Commissioning:** every detector goes in the layout's `occupancy.toml` with
  `commissioned = false` until the two-person loco on/off test passes (docs/commissioning.md).
- **ASK Train Detection:** whether the BD20 stays the detector at full size, or whether something
  that reports on its own (for example over the block bus) is better at 20-plus blocks.
- **ASK Block Controller Hut:** BD20 input pins and pull-ups on the per-block board. Also: a block
  board that is unplugged or silent must read UNKNOWN, never CLEAR. On the test table the BD20 is
  unplugged and the Mega's pull-up reads CLEAR.

## 3. RFID readers

**Test table:** one Grove 125 kHz reader on the Mega's Serial2 (pin 17). The plan is 6-8 readers. A
Mega has only three spare hardware serial ports, so readers 4-8 don't fit on one Mega
(rfid-reader-options memory; device inventory note).

**Full size:** with one Arduino per block, the reader limit goes away. Each block that has a reader
reads it on its own board.

- **Where (OWNER, once the track plan arrives):** which blocks get readers. The occupancy design wants
  at least one **direction pair** (two readers in one block, more than one tag's read range apart, not
  on a reversing section), plus readers where trains must be identified: at the fridge and dispense
  spot, at the parking siding, and at the entries to the main sidings.
- **Reader and tag model (OWNER, still open):** keep the Grove reader, or move to the suggested
  SparkFun ID-12LA with 16 mm 125 kHz button tags under the cars.
- **ASK Block Controller Hut:** a block with a direction pair needs two reader inputs on one board.
  Which board model allows that (spare UARTs, or a software serial port for a 9600-baud reader)?
- **ASK Equipment Tags:** a tag number for every loco and car, held in KITT's roster rather than in
  the sketches.

## 4. Turnouts and servos

**Recorded earlier, 2026-12-12** (M-02 and M-03, Mom-era records): "Drop the Mini Maestro from the
design entirely", and the test table works like a full-size hut ("hut 0"). Status now:

- **Authority (decided, D-001, D-228):** the CSB1 stays the only authority. Turnout commands start in
  EX-RAIL on the CSB1 and reach the nodes (DCC accessory packets or a CSB1-side bridge); no node and no
  Pi service commands a turnout on its own. CAN carries feedback (point position, IR foul state, node
  health): D-207, D-228.
- **Command path (design, M-02):** the CSB1 throws turnouts with **DCC accessory commands**. Each hut
  decodes them off the track signal through an optocoupler, checks its own IR foul sensor, then moves
  the servo. This keeps the EX-CSB1 as the only authority and works with the Pi offline. It matches
  D-228 and stays the recorded design until the default controller type is picked.
- **Controller type (open, Q-033, D-204):** the turnout interface is built so any controller type can
  work: hut Mega + PCA9685, Pololu Maestro, DCC accessory decoder, others. The default is picked after
  Phase 1 compares PR #121 with `BD-FLOW`'s node proposals. The Maestro is allowed again (D-218,
  superseding M-03); it is not the default. Every type keeps D-001, the IR foul check, a point-position
  sensor per turnout, and nothing moves at power-up.
- **Servos (design, M-03 as refined by D-204):** in the hut-Mega option, driven through a PCA9685 at 50
  Hz (ServoEasing for slow motion). The Mini Maestro 12 is one allowed controller type (D-218), not
  excluded and not the default.
- **Test table = hut 0:** the oval's T1-T4 (still `VIRTUAL_TURNOUT` placeholders in the candidate
  sketch) are thrown exactly as a full-size hut's would be, on the test table's one Mega. So
  everything proved on the oval transfers.
- **IR foul check (required):** one IR foul sensor per turnout, read by that hut's Mega. **No throw,
  and no route through a turnout, unless its sensor reports clear. Unknown counts as fouled.** The hut
  refuses a fouled throw itself.
- **Refused throw (answered in PR 121, `docs/dcc-accessory-turnouts.md`):** KITT trusts only the
  hut's report (the throwbar switch), never the command or the CSB1's own turnout state. With the Pi
  offline, EX-RAIL can't see a refusal. **OWNER (Block Hut's Q3):**
  - (A, recommended) routes wait on a per-turnout "lined" sensor that only the Pi confirms, so trains
    hold while the Pi is off;
  - (B) a direct hut-to-CSB1 input where they are close (hut 0);
  - (C) no turnout routes without the Pi.
- **Position feedback:** the Block Hut proposes throwbar switches on every turnout. KITT should trust
  the reported position, not the command ("the orchestrator never assumes success without
  confirmation").
- **Servo power:** each hut needs a local servo supply sized for all its servos starting at once,
  plus frog-polarity switching for powered frogs. Which PCA9685 breakout is used is not recorded yet.
- **ASK Block Controller Hut / Hardware Architecture & Pin Map:** the per-hut pin plan (DCC input,
  PCA9685 on I2C D20/D21, IR foul sensors, throwbar switches, frog relays). DCC on D2 and RS-485 on
  Serial1 are proposed and pending with Pin Map.

## 5. Signals and occupancy lights

**Test table:** the owner's rule is "for lights, for now include only the future lights for track power
status and not the block status". Only the track-power lamp is built (Mega pins 33/32/31). The oval's
12 block-entrance lamps are drawn in `track-plan.svg` and `block_signals.toml`, with PCA9685 drivers as
placeholders.

**Full size:**

- **Signal heads at every block entrance,** driven by the block board at that entrance, or by a
  driver board in its hut. The aspect logic stays in `block_signals` and reads the layout's
  `block_signals.toml` connections, so the screen and the real lamps keep one track description.
- **Track-power lamps per district (OWNER):** one green/red/yellow lamp per booster district, with the
  same meanings as the test table's lamp. Or keep one lamp at the enclosure.
- **ASK Block Occupancy Lights and Turnout Stop Lights:** whether their test-table designs assume one
  Mega. At full size each block's lights come from that block's board.
- **LED drivers (decided 2026-12-12):** lights go on their own PCA9685 boards on the hut's Mega,
  separate from the servo PCA9685. **ASK Block Controller Hut:** the lamp supply, once the LED specs
  are known.

## 6. Pi to many Arduinos

**Test table:** one Mega over USB (`/dev/ttyACM0`), owned by `mega_feed`, which is the only program
allowed to open it. A second Mega or CH340 clone can swap `/dev/tty*` names (EPICAC note), so boards
are opened by `/dev/serial/by-id`.

**Full size:** one Arduino per block means 20-plus boards. That figure is a guess at block count for
planning only, not a layout. The boards are spread across about 100 ft now, with room for about 170 ft (D-224). Plain USB to each one doesn't
work: USB cables are limited to about 5 m, the Pi lacks the ports, the device names swap, and every
port open can reset a board.

- **The link (OWNER, Q-044, after ASK Block Controller Hut):** the hut link was recorded as RS-485 on
  Cat5e (M-04); D-207 approves a CAN bus of turnout nodes. Whether CAN replaces RS-485 for the hut link
  or runs alongside it is open (Q-044). The options:
  - **RS-485 multidrop.** One twisted pair runs past every board, the Pi polls each board by address
    through one USB adapter, and one bus-owner program holds that adapter. This is the same idea as
    the classic model-railroad CMRI bus. It is cheap, long-range and simple.
  - **CAN bus.** One pair, and boards talk without being polled. This is the basis of the NMRA's LCC.
    Each board needs a CAN transceiver.
  - **Wi-Fi or Ethernet** to each board. Not recommended for safety signals, because dropouts are
    normal.
- **One owner, as now:** the bus adapter gets exactly one owner program (the full-size successor to
  `mega_feed`), and everything else goes through it. That keeps CLAUDE.md's one-owner rule.
- **Silence is a fault:** every board reports on a fixed period, as the Mega already does once a
  second (`repeats = true`). A board that goes silent makes all its blocks, turnouts and sensors
  UNKNOWN, and therefore occupied or fouled, and KITT stops and alerts.
- **Board identity:** each board's address (and serial number) goes in the inventory and the wiring
  model. Commissioning proves board N sits at block N.
- **Bootloader gap:** the Mega reset gap found on 2026-12-11 (a reset while letters flow leaves the
  board stuck in its bootloader) needs a full-size answer, because a bus with 20-plus boards must not
  hang on one board.
- **Block Controller Hut's proposal (2026-12-12, not decided by the owner):** full text in
  `docs/full-layout-block-control.md` on its branch. The Mega per hut below is superseded as a settled
  choice by D-203: one Mega runs everything now, separate microcontrollers are approved, the original
  Mega goes to EPICAC eventually, and the owner said to proceed with `BD-FLOW`'s proposals. The board
  type per hut is open until Phase 1 compares the proposals.
  - **Board and bus:** a Mega 2560 per hut (as proposed; see above), on an RS-485 daisy chain over Cat5e (the bus is Q-044). The Pi is the only
    master and polls each hut through an isolated USB–RS-485 adapter, about 4 ms per hut.
  - **Addressing:** a 5-bit DIP switch, plus the hut's serial number, so a duplicate address shows up
    at start-up.
  - **Never a false CLEAR:** a hut that misses three polls marks its blocks UNKNOWN and its turnouts
    FOULED. A presence wire in each detector and IR plug makes an unplugged sensor read UNKNOWN.
    After a reset, a hut stays UNKNOWN until it has read every detector twice.
  - **Bootloader gap:** the bus runs on Serial1, so its traffic can't wedge the bootloader (which
    listens only on USB).
  - **Turnouts:** DCC accessory decode in each hut (the M-02 design, section 4; the controller type is
    Q-033). Throwbar switches give each turnout's position.
  - **Runner-up bus:** CAN.
- **ASK Block Controller Hut:** the report message format, once the owner picks the bus. 
- **Ground between districts (answered in PR 121):** no hut ground touches a booster output. The DCC
  input is opto-isolated and the BD20s are transformers. Huts share only the accessory-bus ground and
  the RS-485 signal ground, through 100 Ω at each hut, so the Cat5e carries no return current.
  Isolated transceivers are the fallback, with an isolated USB-RS-485 adapter at the Pi.
- **ASK Hardware Architecture & Pin Map:** how `inventory.toml` scales from one Mega to many boards
  (board id per row), and a per-hut pin template.

## 7. Power distribution from the wall outlets

**Test table:** not recorded yet. The repo shows the mains outlet, the Pi supply, the CSB1 supply and
the accessory supply as placeholders (`hardware/wiring/kitt-system.toml`).

**Safety status (2026-12-19).** On 2026-12-15 a 120 V fault destroyed the command station (EX-CSB1)
and the Raspberry Pi (D-206). No power returns to the layout, the test oval or any replacement command
station until both conditions of D-215 are recorded as met: the H6 checks of everything connected during
the fault have passed, and the owner has decided Q-011 (GFCI and USB isolation, after the protection
study). Q-012 (power the enclosure only through certified plug-in products) is also open. This plan does
not choose any protection. Whatever Q-011 and Q-012 decide will be designed into the supplies below.
The replacement CSB1's trip current must be read again; the 5 A figure above comes from the destroyed
unit's lap logs.

**Full size:** waits on the outlet list (section 0, item 5). Here is how the budget will be built:

- **Every load gets a measured or rated draw:** the Pi (5.1 V 5 A supply), the CSB1 and each booster
  supply, the servo and lamp supplies per hut, the block boards, the fridge (including its compressor
  start surge), the lift and elevator motors, the ordering station screen, EPICAC, and any room
  lighting on the same circuits.
- **Continuous load stays at or under 80% of the breaker** (a 15 A circuit gives 12 A continuous, a
  20 A circuit gives 16 A). Electrical codes use this rule for continuous loads. The exact limits for
  the room are the electrician's call, not KITT's. KITT only plans within them.
- **Fridge (OWNER):** preferably on a circuit away from the track and electronics supplies, so its
  compressor start doesn't dip them.
- **Central or local supplies (OWNER, once the outlet positions are known):** either supplies at each
  hut plugged into nearby outlets (short low-voltage runs, more outlets used), or a central supply
  with a distributed DC bus and local converters (fewer outlets, heavier wire). Cirkitt's gauge and
  voltage-drop checks settle the wire sizes for either.
- **Pi shutdown (OWNER):** a small UPS for the Pi, so a power cut doesn't corrupt its SD card or
  storage. EX-RAIL stays safe with the Pi offline either way.
- **Isolation:** SAFETY.md requires "track power and lift power circuits are independently
  isolatable". Track (booster) supplies and lift and elevator supplies each get their own switch.

## 8. Lift, elevator, fridge and ordering station

These aren't built on the test table. At full size their positions come from the floor plan.

- **Lift and elevator:** these are motion devices, so each gets its own controller with hardwired limit
  switches, its own isolatable supply, and a place on the e-stop loop. Software confirms each move from
  sensors (DEPLOYMENT_READINESS.md: safe travel limits). **ASK Track Lift:** whether its design
  depends on the test table's single Mega, and how it joins the block bus or the CSB1.
- **Fridge:** the inventory sensors and the dispense mechanism (orders check fridge stock, as decided
  2026-12-11). **ASK Fridge:** its controller, its power draw and surge, and how it talks to the Pi.
- **Ordering station:** the KITT webapp on a screen, at a spot the owner chooses. It needs a network
  link to the Pi and one outlet. **OWNER:** where it goes, and whether it is wired or Wi-Fi.
- **Parking siding** for the beer trains (still undefined): **OWNER**, from the track plan.

## 9. EPICAC

EPICAC (PR 87) reads the Pi's USB traffic, read only, and blinks lights per link: CSB1, Mega, fridge,
lift, elevator. The Maestro was dropped on 2026-12-12 and is allowed again as a turnout controller type (D-218).

**Full size:** with a block bus, all block-board traffic crosses one USB adapter, so USB monitoring sees
it as one group. To show traffic per board or per hut, EPICAC would read activity from the bus owner
program instead, never by opening the adapter itself.

- **ASK EPICAC:** whether it wants per-board activity at full size, and whether its lights live at the
  enclosure.
- **OWNER (still open from the test table):** EPICAC's board, driver, light count and colours.

## 10. Central control enclosure

At full size this holds the Pi, the CSB1, the bus adapter(s), probably the boosters, the e-stop relay
or contactor, the supplies and the UPS.

- **Placement (OWNER, from the floor plan):** near the electrical middle of the track, so the
  longest bus and booster runs are as short as possible, near an outlet on a suitable circuit, and
  reachable for the programming track and the screen.
- **ASK Central Control Enclosure:** what it holds at full size versus on the test table, its heat
  and ventilation, and where the e-stop loop enters it.

## 11. KITT's software and data at full size

Most of KITT already reads its layout from a folder, so the full-size layout gets its own folder next
to `kitt/layouts/oval-4x8/`, with the same files. Name it when the floor plan arrives
(`kitt/layouts/<name>/`).

| File | What changes |
|---|---|
| `map.toml` | One `[blocks.*]` per block, with its EX-RAIL ID and detector. `live_signoff` stays empty (dry run) until the two-person sign-off |
| `myAutomation.ino` | Candidate EX-RAIL: blocks, real turnout definitions (section 4), routes. A plan, not flashed, as on the oval |
| `block_signals.toml` | The full connection list, the signal heads and the drivers per hut |
| `occupancy.toml` | Every detector (uncommissioned), RFID readers and direction pairs, reversing sections, an IR foul sensor per turnout, siding IR, parking siding |
| `diagram.toml` / track map | The KITT LINK track map has to show 20-plus blocks in its quadrant. **ASK KITT LINK app:** zoom or pan, or a per-district view |
| Cirkitt wiring | A full-layout pin-level file included from `kitt-system.toml`, next to `test-track.toml`, plus district and hut groupings |
| `inventory.toml` | Rows per board and per hut (section 6) |

- **Which layout is live (OWNER):** KITT needs one clear setting naming the active layout folder, so
  nothing ever runs the oval's data against the full layout or the other way round. Switching it
  should be developer mode and logged.

## 12. Full-layout safety rules (carried over, unchanged)

From CLAUDE.md, docs/SAFETY.md, docs/commissioning.md and the permission-modes decisions:

- **Two people and e-stop access** for every live test on the full layout (track or lift energized),
  for commissioning, and for live sign-off. One person makes the sensor read or the train move; the
  other watches KITT LINK and keeps the e-stop in reach. Announce live test start and end.
- **A hardware e-stop is required** at full size, tested before live runs. **OWNER:** how many e-stop
  buttons and where, so one is in reach from anywhere along the 100 ft (and the 170 ft later, D-224). They should be wired as one
  loop that drops every booster's track power, and the lift and elevator.
- **The EX-CSB1 stays the only authority** for track power and motion. EX-RAIL stays safe with the Pi
  offline.
- **Never enter an occupied block.** Occupancy is never guessed, and unknown counts as occupied. A
  silent board counts as unknown.
- **IR foul check** before any turnout throw or route through one. Unknown counts as fouled.
- **Dry run by default:** the dispatcher, Throttle window and right-of-way planner send nothing until
  armed.
- **Developer motion switches** are allowed on the full layout, but only by hand and only with the
  two-person and e-stop checklist, and never for anything automatic. They are X13 and X14; what they
  do and their rules are in `docs/permission-modes.md` on `main`, not restated here (M-10).
- **Commissioning before automation:** scheduled runs, right-of-way diverts and beer runs need every
  block they use proved clear by commissioned detectors. Until then, only driving by hand is allowed.
- The supervised-drive limits approved for the test track (6313 only, forward, cap 24) **do not carry
  over**. The full layout needs its own approved limits.

## 13. After the floor plan arrives

1. The layout model in KITT's existing formats (section 11): blocks, turnouts, districts, connections
   and occupancy placeholders, checked with the existing validators (`dispatch_map`,
   `block_signals validate`, Cirkitt's ERC).
2. A power budget against the actual outlets and breakers (section 7), as a table: load, supply, outlet,
   circuit, amps, and percentage of the 80% limit.
3. A placement plan for the control enclosure and the block controller huts, with bus and booster run
   lengths for Cirkitt's checks.

Each goes to the owner for decision. Nothing here is wired, flashed or powered.

## Decision list for the owner

| # | Decision | Section |
|---|---|---|
| 1 | Booster scheme: separate boosters, one booster with breakers, or a mix | 1 |
| 2 | Block lengths, from the longest train that must stop in a block | 2 |
| 3 | Which blocks get RFID readers and direction pairs, and the reader and tag model | 3 |
| 4 | Turnout controller type (Q-033, D-204; Maestro allowed again, D-218). Authority is decided: CSB1 only, commands start in EX-RAIL (D-228) | 4 |
| 5 | Turnout position feedback switches (Block Hut proposes throwbar switches) | 4 |
| 6 | Track-power lamps per district or one at the enclosure | 5 |
| 7 | Board bus: RS-485 or CAN for the hut link (Q-044; D-207 approves CAN for turnout nodes) | 6 |
| 8 | Supplies per hut or central DC distribution; fridge circuit; UPS for the Pi | 7 |
| 9 | Ordering station position and network; parking siding | 8 |
| 10 | Control enclosure position | 10 |
| 11 | Active-layout setting, and who may switch it | 11 |
| 12 | Number and positions of e-stop buttons | 12 |
| 13 | How EX-RAIL routes handle a hut refusing a throw while the Pi is offline (A/B/C; PR 121 Q3) | 4 |

## Questions for other sessions

| Session | Question | Section |
|---|---|---|
| Block Controller Hut | Bus, addressing, report format; silent or unplugged = UNKNOWN; two RFID inputs; lamp supply | 2-6 |
| Hardware Architecture & Pin Map | `inventory.toml` with many boards; per-hut pin template | 6 |
| Cirkitt Designer | District-level model; full-layout wiring file next to `test-track.toml` | 1, 11 |
| Train Detection | BD20 or a self-reporting detector at 20-plus blocks | 2 |
| Equipment Tags | Tag numbers held in the roster | 3 |
| Block Controller Hut, Pin Map | Per-hut turnout pin plan | 4 |
| Block Occupancy Lights, Turnout Stop Lights | One-Mega assumptions in their designs | 5 |
| Track Lift, Fridge | Controllers, power and surge, link to the Pi | 8 |
| EPICAC | Per-board activity at full size | 9 |
| Central Control Enclosure | Contents at full size, heat, e-stop entry | 10 |
| KITT LINK app | Track map for 20-plus blocks | 11 |
| Testing & Automation | Full-layout lap and commissioning test plan (two people) | 12 |
