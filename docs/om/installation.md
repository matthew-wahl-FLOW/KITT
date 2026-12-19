# Installation: test oval

How the 4' x 8' test oval is wired. Block and turnout numbers are from
[`kitt/layouts/oval-4x8/README.md`](../../kitt/layouts/oval-4x8/README.md). Equipment is listed in
[products.md](products.md).

## Wiring diagram

![Track wiring: blocks B1 to B6, turnouts T1 to T4, cut gaps, red and black bus, BD20 detectors and turnout servos and relays](img/track-wiring.svg)

Printable version: [KITT track wiring page](https://claude.ai/artifact/J1H5SLEVdKi2FB1kKJCU5Z).

Key:

- Black line: outer rail, bus (thick) and feeders (thin). Red line: inner rail, bus and feeders.
- Blue rectangle across the track: cut gap in both rails.
- Dot: solder point or bus tee.
- BD20 box: detector on the block's red feeder, with its Mega pin beside it.
- Solid blue line: I2C from the command station to the servo driver and the MCP23017.
- Dashed blue line: servo control from the servo driver. Dash-dot blue line: relay output from the
  MCP23017.
- Thick green line: 5 V accessory rail. Dotted black line: 0 V (GND) return to the common ground
  point (TO CONFIRM).
- Orange line: frog feed and relay contacts; the orange dot is the frog or the tap.
- Dotted grey line: servo linkage to the throw bar.

## Blocks and turnouts

| Block | Track | BD20 LOGIC pin |
|---|---|---|
| B1 | West curve, with turnouts T1 and T4 | D24 (wired) |
| B2 | East curve, with turnouts T2 and T3 | D25 (proposed) |
| B3 | North main | D26 (proposed) |
| B4 | North bypass | D27 (proposed) |
| B5 | South main | D28 (proposed) |
| B6 | South bypass | D29 (proposed) |

T1 and T4 belong to B1 (west curve). T2 and T3 belong to B2 (east curve).

## Gaps

- Both rails are cut at every block boundary: 8 gap locations, at each end of the north main, north
  bypass, south main and south bypass, just past each turnout frog.
- No rail joiner bridges a block boundary, and the cut rail ends must not touch.
- The turnout toe ends join the curves with metal joiners in both rails. Each turnout is fed from its
  curve through these joiners.

## Bus and feeders

- One red and one black bus, from the command station track output, run under the table.
- Each block has one red and one black feeder, soldered to that block's rails. No other wire connects
  to a block's rails, apart from the frog feeds.
- Red is the inner rail and black the outer rail, on every block including the bypasses. The colours
  then match on both sides of every gap. A swapped pair shorts the track each time a wheel crosses the
  gap.
- Turnouts have no feeders of their own.

## BD20 detectors

- One BD20 per block, on the block's **red** feeder near the bus, with the feeder passed once through
  the hole (trips at 8 mA). The black feeder goes straight to the bus.
- Each BD20 connects to the Mega sensor shield as follows:

| BD20 terminal | Shield |
|---|---|
| 1 GND | G |
| 2 LOGIC | S on the block's pin (table above). LOW = occupied; the Mega's internal pull-up is used |
| 4 V+ | V (5 V) |
| 3 output | Indicator LED only: LED short leg through 330 Ω to 1 kΩ to terminal 3, long leg to terminal 4 |

- D25 to D29 are free in the current `kitt_mega` pin map. Each new BD20 is added to the sketch's
  `detectors[]`, the READY line, the sketch README and `hardware/wiring/kitt-system.toml`, and passes
  the BD20 bench test before it is fitted.

## Turnouts and frog relays

- Each turnout (Peco SL-E89 Electrofrog) is a `SERVO_TURNOUT` on the servo driver, with the servo
  beside the turnout and linked to the throw bar.
- The servo driver and the MCP23017 are both on the command station's I2C bus. The command station
  controls both.
- Each frog is fed through one SPDT relay on the 4-channel relay module. The relay input is driven by
  the MCP23017, from the turnout's ONTHROW and ONCLOSE handlers.
- Relay COM goes to the frog. NO and NC go to the red and black feeders of the turnout's curve block
  (T1 and T4 to B1, T2 and T3 to B2), taken on the **track side** of that block's BD20 so a loco on
  the frog is still detected. Which contact takes which colour is set per turnout on the bench by
  running a loco through both routes.
- The relay coils are powered from the 5 V accessory supply, not from the track, so they add no
  current through the BD20.
- Cut Peco's factory link between the point blades and the frog so the frog is fed only through the
  relay. Check Peco's SL-E89 instructions before cutting.
- A train entering a turnout from the leg it is not set for shorts the track.

### Relay delay

**TO CONFIRM:** the relay switches 100 ms after the throw command (`DELAY(100)` in the ONTHROW and
ONCLOSE handlers). This is a starting value. Time each turnout's servo travel on the bench and set the
delay to about half the travel time. The DCC-EX servo profiles are Fast (0.5 s), Medium (1 s) and
Slow (2 s).

### EX-RAIL pattern (candidate, not flashed)

The DCC-EX examples do not show `SET` inside `ONTHROW`, so this pattern is proved on the bench with
one turnout before it is used on all four. Pin names, angles and the profile are TO CONFIRM.

```cpp
// T1 only. Not flashed. All values TO CONFIRM.
SERVO_TURNOUT(1, T1_SERVO_PIN, T1_THROWN_POS, T1_CLOSED_POS, Medium, "T1 north-west")

ONTHROW(1)
  DELAY(100)            // TO CONFIRM: about half the servo travel time
  SET(T1_RELAY_PIN)     // MCP23017 output to the relay input
DONE

ONCLOSE(1)
  DELAY(100)
  RESET(T1_RELAY_PIN)
DONE
```

If the relay module input is active-low, `SET` releases the relay and `RESET` energizes it. Check the
fitted module and the contact wiring together on the bench.

Sources: [EX-RAIL command reference](https://dcc-ex.com/exrail/exrail-command-reference.html),
[DCC-EX servo module reference](https://dcc-ex.com/reference/hardware/servo-module.html).

## Power

| Circuit | Source | Loads |
|---|---|---|
| Track | Command station and its supply | Rails, through the bus, feeders and BD20s |
| Accessory 5 V | 5 V, 5 A plug-in supply, on its own 5 V rail | Servo driver V+ (all 4 servos), relay module JD-VCC (relay coils), MCP23017 |
| Mega | USB from the Pi | Mega, sensor shield, BD20 V+ |

- Both mains supplies (track and accessory) plug into a GFCI outlet.
- Recommended: a USB isolator between the command station and the Pi, and another between the Pi and
  the Mega.
- The relay coils (JD-VCC) are isolated from the relay module's logic side by its optocouplers. The
  module's input VCC comes from the logic side; the coil supply comes from the 5 V rail.
- The 0 V (GND) returns meet at one common ground point. TO CONFIRM: where that point is, and how
  the accessory supply ground, the Mega ground, the servo driver and the MCP23017 grounds join it.

## Full layout notes

The full layout is a loop of about 100 ft. A proposed control design with a node at each turnout is in
[full-layout.md](full-layout.md). The same wiring rules apply: gaps in both rails at every
block boundary, red on the inner rail, one BD20 per block on the red feeder, frog relays fed from
the track side of the BD20.

- Bus: 12 to 14 AWG. Feeders: 20 to 22 AWG, every few feet.
- TO CONFIRM: how a block with several red feeders is routed through its one BD20.
- Run the coin test (see [commissioning.md](commissioning.md), step 6) at the farthest point from the
  command station on every block.
- A booster may be needed later. TO CONFIRM once the full layout's current is known.
