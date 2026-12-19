# Maintenance: test oval

TO CONFIRM: intervals. Until they are set, do these checks before each operating session and after
any change listed below.

## Routine checks

| Check | How | Pass |
|---|---|---|
| Mega firmware | KITT LINK shows the `kitt_mega` READY line | `kitt_mega` is on the board, not a bench sketch |
| Servo end positions | Throw and close each turnout | Points close fully in both positions; no buzzing from the servo at rest |
| Joiners and feeders | Run a loco slowly over every block and through both routes of every turnout | No dead spots or stalls |
| Relay delay | Throw each turnout and compare when the relay clicks with the servo movement | Relay switches at about half the servo travel |
| Detectors | Loco on each block | That block alone reads OCCUPIED; CLEAR when lifted |

## After a change

| Change | Redo |
|---|---|
| Any bench test or bench sketch on the Mega | Re-flash `firmware/arduino/kitt_mega` |
| Any wiring change | Coin test at the farthest point ([commissioning.md](commissioning.md), step 6), and the detector check for every block affected (step 7) |
| A new or moved gap, feeder or joiner | Block isolation and polarity checks (steps 3 and 4) |
| A servo replaced or re-linked | Servo end positions, relay delay and frog polarity (step 5) |
| A BD20 replaced | BD20 bench test (step 2), then the detector check for its block (step 7) |
| Any change to the CAN wiring (full layout) | CAN bus check: power off, about 60 Ω across CAN-H and CAN-L ([full-layout.md](full-layout.md#commissioning-and-maintenance-can-bus-check)) |
| A board swap or firmware change that renames a pin | Detector check for every block on that board ([`docs/commissioning.md`](../commissioning.md)) |

## Repairs

- **Dead spot within a block:** check the rail joiners first. Solder the joiners within a block. Never
  solder or bridge a joiner across a block boundary.
- **Servo buzzing at rest:** adjust that turnout's end positions so the servo is not pushing against
  the points.
- **Frog polarity wrong in one route:** swap the NO and NC wires on that turnout's relay, then repeat
  commissioning step 5 for that turnout.
