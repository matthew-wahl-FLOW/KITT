# Turnout stop lights: what they show, and how they connect

Owner request, 2026-12-12: a 3D-printed stop light at every turnout, facing both ways (6 lights), hot-glued to the
plywood. The printed part is in [hardware/3d/turnout-signal/](../hardware/3d/turnout-signal/README.md).

**Status: PROPOSAL.** The meanings below need the owner's approval before any code is written. Nothing is wired or flashed.

## 1. Heads

Each turnout gets one signal with two 3-light heads back to back:

- **Head P** faces trains coming from the **points** (trunk) side. It protects a move from the trunk into whichever leg
  the points are set for.
- **Head L** faces trains coming from the **legs** (straight and diverging) side. It protects a move from a leg through
  the points into the trunk.

On the test table (block names from `kitt/layouts/oval-4x8/block_signals.toml`):

| Turnout | Trunk side (head P faces it) | Legs (head L faces them) |
|---|---|---|
| T1 north-west | west_curve (B1) | north_main / north_bypass |
| T2 north-east | east_curve (B2) | north_main / north_bypass |
| T3 south-east | east_curve (B2) | south_main / south_bypass |
| T4 south-west | west_curve (B1) | south_main / south_bypass |

## 2. Proposed aspects

A head shows **proceed** (green or yellow) only when KITT *knows* all of these, for the move that head protects:

1. **Points known.** The turnout's position is reported by its controller (not just commanded), and it is not moving.
   Head L: the points are set for the leg the train is on (see 3).
2. **Not fouled.** The turnout's IR foul sensor is installed, commissioned and reads clear (memory: turnout IR foul
   check; unknown counts as fouled).
3. **Block ahead clear.** The block the move enters is known clear: by its detector or by KITT's logic. Unknown is not
   clear (occupancy is never guessed).
4. **Not reserved** for another train by KITT's right-of-way logic.

| Aspect | Meaning |
|---|---|
| **Green** | Proceed. All of 1-4 hold, and the next signal ahead shows green or yellow. |
| **Yellow** | Proceed, prepare to stop. All of 1-4 hold, but the next signal ahead shows red (steady or flashing). |
| **Red, steady** | Stop. KITT knows why: the points are set against the move, the IR sensor sees something, the block ahead is occupied, or it is reserved for another train. |
| **Red, flashing** | Stop. KITT does not know: position unknown or moving, IR sensor missing or unknown, block ahead's occupancy unknown, or no fresh data for 5 s (the Mega's watchdog, like the track-power lamp and the temperature bar). |
| **Dark** | Stop. The light controller has lost power or the Mega has reset (fail-dark, section 4). |

"Next signal ahead" is the head at the far end of the block being entered, facing the same way, for example T1's
head P then T2's head L (CW through north_main). Red-flashing follows the owner's rule for the block-signal lamp
("Keep red" for unknown), not the track-power lamp's yellow.

The lights are for the people watching. KITT never reads its own lights to make a decision: the same checks 1-4 decide
every throw and every move, whether or not a light is fitted.

### What the test table will show today

Every head will show **flashing red**, and that is correct. No block has a commissioned detector (B1's BD20 is
uncommissioned, B2-B6 have none), no IR foul sensor exists, and turnout positions are not read back yet. A head
turns green only once its turnout, its IR sensor and the blocks it protects are all known.

## 3. Question for the owner: head L serves two legs

One head L faces both legs. A train on the straight leg and a train on the diverging leg see the same lights, but only
one of them can go: the one whose leg the points are set for.

Proposal: head L shows the aspect for the leg the points are set for, **except** that it shows steady red when the
other leg holds a known train, and flashing red when the other leg's occupancy is unknown. A train waiting on the leg
set against never sees green. The cost is that a train on the set leg also sees red while another train waits beside
it.

## 4. Connection to the Mega

**Need:** 4 turnouts x 6 LEDs = 24 outputs.

**Direct Mega pins don't fit.** After the Pi temperature bar (D2-D13) about 18 pins are free (D22, D23, D30, D44-D46,
D49, A0-A7, A13-A15), and D50-D53 are on hold for EPICAC. 24 LEDs would take every free pin and still not fit.

**Proposal: two PCA9685 16-channel LED drivers on the Mega's I2C bus** (D20 SDA, D21 SCL; already kept free for the
block-signal drivers), plus one Mega pin for output enable. These are on the Mega's own bus, so this keeps the owner's
"one Mega for all sensors and lights" rule.

| Board | I2C address | Channels |
|---|---|---|
| sig1 | 0x48 (proposed) | T1: 0-5, T2: 6-11, 12-15 spare |
| sig2 | 0x49 (proposed) | T3: 0-5, T4: 6-11, 12-15 spare |

Channel order inside each turnout: P red, P yellow, P green, L red, L yellow, L green (the same order as header pins
2-7 on the signal). 0x40/0x41 stay with the block-signal draft and 0x42-0x47 with EPICAC.

- **Wiring:** each signal's common (header pin 1) to +5 V; each cathode through its own resistor to a PCA9685 output,
  which sinks the current (output low = LED on; the firmware sets the PCA9685's INVRT and OUTDRV to match). The
  PCA9685's PWM sets each colour's brightness, so red, yellow and green can be matched in software. It also makes the
  flashing.
- **Resistors:** one per LED, from the owner's kit, value **not known yet**; at least 220 ohm. Some PCA9685 boards
  already have series resistors on every output; which board KITT uses is not known yet.
- **Fail-dark:** the PCA9685s hold their last outputs if the Mega dies, which could leave a stale green. So both
  boards' OE (output enable) pins go to one Mega pin (proposed **D22**) with a pull-up. The firmware drives it low only
  while it is running; a reset leaves the pin floating, the pull-up turns all outputs off, and every head goes dark.
  The pull-up's value depends on the board's own OE pull-down: to check against the board's datasheet.
- **Load:** at most one LED lit per head, so at most 8 lit at once. At 220 ohm that is about 8 x 13 mA = about 105 mA
  from the Mega's 5 V, on top of the temperature bar (about 133 mA worst case). To be load-checked in Cirkitt before
  wiring.
- **Full-size layout:** each block's own Arduino drives its turnouts' signals; the 6-channel-per-turnout order and the
  signal's 8-pin plug stay the same.

Pin and address claims are proposed to the Hardware Architecture & Pin Map session for `hardware/wiring/inventory.toml`,
and to Cirkitt Designer for the wiring model. They are not in either file until those sessions agree.

## 5. Firmware and Pi side (later, after the owner approves the meanings)

- Pi: the aspect logic above, fed by KITT's turnout, IR and occupancy states; it sends aspects to the Mega through
  `mega_feed` (the only program that opens the Mega's port).
- Mega (`kitt_mega`): drives the PCA9685s over I2C, does the flashing, drives D22, and falls back to all-flashing-red
  after 5 s without a fresh aspect message.

## Open questions for the owner

1. **The LEDs.** A photo of the LED box or bag (Amazon B073QMYKDM): size (3 or 5 mm), colours, and the resistor value
   if the kit includes resistors. The printed head's size follows from the LED.
2. **The look.** Approve the render in `hardware/3d/turnout-signal/renders/` (HO, railway style with hoods, about
   72 mm tall), or send a photo of the look you want.
3. **Light order.** Top to bottom green, yellow, red (railway) is drawn. Is that right?
4. **Meanings.** Approve section 2, and the head-L rule in section 3.
5. **Driver boards.** Two PCA9685 boards: does KITT have them, and which board?
