# Commissioning: test oval

Do the steps in order. A step that fails stops the sequence until it is fixed and repeated. Record
the date and result of each step.

On the test track one person may commission, as for any live test. On the full layout, two people,
with the emergency stop in reach of one of them (see [`docs/SAFETY.md`](../SAFETY.md)).

Steps 1, 2 and 5 replace `kitt_mega` on the Mega or need the bench. Step 8 puts it back.

## 1. Mega pin test

- Sketch: `firmware/arduino/mega_pin_test`. It is in open pull request
  [matthew-wahl-FLOW/KITT#146](https://github.com/matthew-wahl-FLOW/KITT/pull/146), not yet on `main`;
  follow that sketch's README.
- Pass: every pin used by KITT passes. On 2026-12-16 the Mega passed 67 of 68 pins; D13 failed only
  the pull-up check, probably because of the onboard LED on that pin.

## 2. BD20 bench test

Every BD20 passes this test before it is fitted. No command station, no track power and no rails are
needed.

- Sketch: `firmware/arduino/bd20_bench_test`. As of 2026-12-16 it is not on GitHub: it is on the
  local branch `claude/bd20-bench-test` only. TO CONFIRM: link it here once it is merged.
- Wiring diagram: [img/bd20-bench-test.svg](img/bd20-bench-test.svg). Printable version:
  [BD20 bench test sheet](https://claude.ai/artifact/7TPckzwax1QCgLHbqoFZgu).

![BD20 bench test wiring: sensor shield, drive loop through the BD20 hole, BD20 terminals, indicator LED and drive LED](img/bd20-bench-test.svg)

| From | Through | To |
|---|---|---|
| D22 (S) | 330 Ω recommended, 220 Ω minimum, then a wire passed **once** through the BD20 hole | D23 (S) |
| BD20 1 (GND) | | G |
| BD20 2 (LOGIC) | | D24 (S) |
| BD20 4 (V+) | | V, and the BD20 LED long leg |
| BD20 LED short leg | 330 Ω to 1 kΩ | BD20 3 |
| D30 (S) | drive LED (long leg first), then 220 Ω | G |

Nothing else connects to the drive loop. The resistor in the loop is required: without it, D22 and D23
short into each other.

Procedure:

1. Flash `bd20_bench_test.ino` (board: Arduino Mega or Mega 2560).
2. Power the Mega. The sketch cycles by itself: current on for 3 s, off for 3 s.
3. Watch both lights for at least five cycles.

| What you see | Result |
|---|---|
| Drive light and BD20 LED come on and go off together every cycle | Pass |
| Drive light cycles, BD20 LED stays dark | Fail: not detecting. Check the wire is through the hole and both ends are on D22 and D23, then try 3 turns |
| BD20 LED lit while the drive light is off | Fail: output stuck on |

Sensitivity check: change the loop resistor to 1 kΩ (about 5 mA). With 1 turn through the hole the
BD20 LED stays dark (under the 8 mA trip point). With 2 turns it lights (4 mA trip point). The trip
points are given for DCC, not this test waveform, so a result close to the line is confirmed on the
layout later.

The Serial Monitor at 115200 baud gives a timed test as well; see the sketch README.

## 3. Block isolation

Power off, feeders disconnected from the bus. Meter on continuity.

- Each block's red rail beeps only to itself, and each black rail only to itself.
- Repeat with every turnout thrown the other way.

## 4. No short, polarity matches

Power off, feeders connected to the bus.

- Meter on resistance across the bus red and black: open circuit with no loco on the track.
- At every gap, both sides match: red on the inner rail, black on the outer rail.

## 5. One turnout proved end to end on the bench

Before the frog relays are fitted to all four turnouts, prove one turnout on the bench:

- The servo moves to both end positions.
- The relay clicks after the servo starts to move.
- The frog polarity changes: meter the frog against the red and black feeders in both positions.

This also proves `SET` inside `ONTHROW`, which the DCC-EX examples do not show (see
[installation.md](installation.md#ex-rail-pattern-candidate-not-flashed)).

## 6. Coin test

Track power on. Lay a coin across both rails at the farthest point from the command station. The
command station's short protection must trip. If it does not trip, do not run trains until the cause
is found and fixed.

## 7. Detector check per block

Follow [`docs/commissioning.md`](../commissioning.md) for each BD20:

- A loco or resistor wheelset on the block: that block, and no other, reads OCCUPIED.
- Lifted off: CLEAR.
- Only then mark the detector commissioned in the layout's `occupancy.toml`.

## Full layout

The full layout (proposed) adds a CAN bus check: with power off, a meter across CAN-H and
CAN-L reads about 60 Ω. See [full-layout.md](full-layout.md#commissioning-and-maintenance-can-bus-check).

## 8. Re-flash `kitt_mega`

Re-flash `firmware/arduino/kitt_mega` after any bench sketch (steps 1 and 2). Confirm the READY line
appears in KITT LINK before running anything.
