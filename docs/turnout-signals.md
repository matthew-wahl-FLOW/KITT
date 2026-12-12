# Turnout stop lights: what they show, and how they connect

Owner request, 2026-12-12: a 3D-printed stop light at every turnout, hot-glued to the plywood. First asked as "face both
ways (6 lights total)"; changed the same day (via Mom) to a separate head for each leg: "separate set of signal light
for trains in b3 and b4 heading into b2. for all main/sidings". So each turnout has **three 3-light heads, 9 lamps**.
The printed part is in [hardware/3d/turnout-signal/](../hardware/3d/turnout-signal/README.md).

**Status: PROPOSAL.** The meanings below need the owner's approval before any code is written. Nothing is wired or flashed.

## 1. Heads

Each turnout gets one signal (one mast, one plug) with three heads:

- **Head P** faces trains coming from the **points** (trunk) side. It protects a move from the trunk into whichever leg
  the points are set for.
- **Head M** faces trains on the **main** (straight) leg. It protects a move from the main through the points into the trunk.
- **Head S** faces trains on the **siding** (bypass, diverging) leg. It protects a move from the siding into the trunk.

M and S sit side by side on the face opposite P: the one on the main's side of the mast is M, the other is S. Which
side that is depends on the turnout's hand, so it is set when the signal is wired (section 4).

On the test table (block names from `kitt/layouts/oval-4x8/block_signals.toml`):

| Turnout | Trunk side | Main / siding | Head P serves | Heads M / S serve |
|---|---|---|---|---|
| T1 north-west | west_curve (B1) | north_main (B3) / north_bypass (B4) | CW, B1 into B3/B4 | CCW, B3 / B4 into B1 |
| T2 north-east | east_curve (B2) | north_main (B3) / north_bypass (B4) | CCW, B2 into B3/B4 | CW, B3 / B4 into B2 |
| T3 south-east | east_curve (B2) | south_main (B5) / south_bypass (B6) | CW, B2 into B5/B6 | CCW, B5 / B6 into B2 |
| T4 south-west | west_curve (B1) | south_main (B5) / south_bypass (B6) | CCW, B1 into B5/B6 | CW, B5 / B6 into B1 |

CW/CCW as in `occupancy.toml` (seen from above, north up): CW runs T1, B3/B4, T2, B2, T3, B5/B6, T4, B1, T1.

### Equipment tags

Each LED gets a tag in the owner's pattern `L-<blocks>-<turnout>-<CW|CCW>-<colour>-<nn>` (Equipment Tags, 2026-12-12).
The head P tags below are final (blocks = the blocks the move enters; directions confirmed by Equipment Tags), except
that only `G` came from the owner: the `Y` and `R` colour letters wait for the owner's OK. Heads M and S name the one
leg they guard (Equipment Tags, from the owner's answer, 2026-12-12).

| Head | Green | Yellow | Red |
|---|---|---|---|
| T1 P (CW, into B3/B4) | `L-B3-B4-T1-CW-G-01` | `L-B3-B4-T1-CW-Y-01` | `L-B3-B4-T1-CW-R-01` |
| T2 P (CCW, into B3/B4) | `L-B3-B4-T2-CCW-G-01` | `L-B3-B4-T2-CCW-Y-01` | `L-B3-B4-T2-CCW-R-01` |
| T3 P (CW, into B5/B6) | `L-B5-B6-T3-CW-G-01` | `L-B5-B6-T3-CW-Y-01` | `L-B5-B6-T3-CW-R-01` |
| T4 P (CCW, into B5/B6) | `L-B5-B6-T4-CCW-G-01` | `L-B5-B6-T4-CCW-Y-01` | `L-B5-B6-T4-CCW-R-01` |
| T1 M (CCW, B3 into the trunk) | `L-B3-T1-CCW-G-01` | `L-B3-T1-CCW-Y-01` | `L-B3-T1-CCW-R-01` |
| T1 S (CCW, B4 into the trunk) | `L-B4-T1-CCW-G-01` | `L-B4-T1-CCW-Y-01` | `L-B4-T1-CCW-R-01` |
| T2 M (CW, B3 into the trunk) | `L-B3-T2-CW-G-01` | `L-B3-T2-CW-Y-01` | `L-B3-T2-CW-R-01` |
| T2 S (CW, B4 into the trunk) | `L-B4-T2-CW-G-01` | `L-B4-T2-CW-Y-01` | `L-B4-T2-CW-R-01` |
| T3 M (CCW, B5 into the trunk) | `L-B5-T3-CCW-G-01` | `L-B5-T3-CCW-Y-01` | `L-B5-T3-CCW-R-01` |
| T3 S (CCW, B6 into the trunk) | `L-B6-T3-CCW-G-01` | `L-B6-T3-CCW-Y-01` | `L-B6-T3-CCW-R-01` |
| T4 M (CW, B5 into the trunk) | `L-B5-T4-CW-G-01` | `L-B5-T4-CW-Y-01` | `L-B5-T4-CW-R-01` |
| T4 S (CW, B6 into the trunk) | `L-B6-T4-CW-G-01` | `L-B6-T4-CW-Y-01` | `L-B6-T4-CW-R-01` |

## 2. Proposed aspects

A head shows **proceed** (green or yellow) only when KITT *knows* all of these, for the move that head protects:

1. **Points known.** The turnout's position is reported by its controller (not just commanded), and it is not moving.
   Heads M and S: the points are set for **that head's own leg**. The head on the other leg shows steady red.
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
| **Dark** | Stop. The light controller has lost power or the Mega has reset (fail-dark, section 3). |

"Next signal ahead" is the head at the far end of the block being entered, facing the same way. For example, CW from
B1: T1's head P (points set for the main), then T2's head M at the end of north_main. Red-flashing follows the owner's
rule for the block-signal lamp ("Keep red" for unknown), not the track-power lamp's yellow.

At most one of M and S can show proceed at a time, because the points serve only one leg.

The lights are for the people watching. KITT never reads its own lights to make a decision: the same checks 1-4 decide
every throw and every move, whether or not a light is fitted.

### What the test table will show today

Every head will show **flashing red**, and that is correct. No block has a commissioned detector (B1's BD20 is
uncommissioned, B2-B6 have none), no IR foul sensor exists, and turnout positions are not read back yet. A head
turns green only once its turnout, its IR sensor and the blocks it protects are all known.

## 3. Connection to the Mega

**Need:** 4 turnouts x 9 LEDs = 36 outputs.

**Direct Mega pins don't fit.** After the Pi temperature bar (D2-D13) about 18 pins are free (D22, D23, D30, D44-D46,
D49, A0-A7, A13-A15), D22/D23 are offered to the block occupancy lights, and D50-D53 are on hold for EPICAC.

**Proposal: four PCA9685 16-channel LED drivers, one per turnout, on the Mega's I2C bus** (D20 SDA, D21 SCL; already
kept free for the block-signal drivers), plus one Mega pin for output enable (A13). They are on the Mega's own bus,
so this keeps the owner's "one Mega for all sensors and lights" rule.

| Board | I2C address | Turnout | Channels |
|---|---|---|---|
| sig1 | 0x48 | T1 | 0-8, 9-15 spare |
| sig2 | 0x49 | T2 | 0-8, 9-15 spare |
| sig3 | 0x4A | T3 | 0-8, 9-15 spare |
| sig4 | 0x4B | T4 | 0-8, 9-15 spare |

Channel order on each board: P red, P yellow, P green, M red, M yellow, M green, S red, S yellow, S green (the same
order as header pins 2-10 on the signal). One board per turnout means each turnout's cable goes to one board and no
turnout is split across boards. The 28 spare channels could also carry the 12 block-signal LEDs if the owner moves
them off direct Mega pins. 0x40/0x41 stay with the block-signal draft, 0x44/0x45 are held for a fridge sensor, and
0x58-0x5B are EPICAC's. In Pin Map's hut-0 proposal the 50 Hz servo board is 0x42 with its own OE on D46, and the Pi temperature bar's board is 0x43.
Every PCA9685 also answers the All Call address 0x70, so one write there would change every board, including the servo
board's 50 Hz prescale. The firmware clears ALLCALL (MODE1 bit 0) on each light board at start-up and never writes to 0x70.

- **Wiring (sourcing, common cathode):** each signal's common (header pin 1) to ground; each LED's anode through its
  own resistor from a PCA9685 output, which sources the current (output high = LED on). MODE2 stays at its power-up
  values INVRT = 0, OUTDRV = 1 (totem pole), OUTNE = 00. The PCA9685's PWM sets each colour's brightness, so red,
  yellow and green can be matched in software. It also makes the flashing.
- **Why sourcing, not sinking** (raised by Mega Firmware & Power Lamp, checked in NXP's PCA9685 datasheet Rev. 4):
  the power-on reset state of every output is LOW (every LEDn_OFF_H "full OFF" bit is 1, and INVRT = 0), and with
  OE high and OUTNE = 00 (the default) every output is driven LOW too (Table 11). LEDs wired to sink (anode to +5 V)
  would therefore all light, green included, at power-up and whenever OE is high. Wired to source, LOW is dark in
  both cases.
- **Main or siding side:** wire header pins 5-7 to the column on the main's side of the mast and pins 8-10 to the
  siding's side, so the channels mean the same on every turnout whatever its hand.
- **Resistors:** one per LED, 470 ohm to 1 kohm, the final value from the LEDs' specs (owner's kit, **not known
  yet**). The datasheet gives the output's high level at 10 mA (VOH at least 4.0 V at VDD = 4.5 V, Table 14) and
  25 mA per pin absolute maximum (Table 13), so each LED stays under 10 mA. Some PCA9685 boards already have series
  resistors on every output; which board KITT uses is not known yet.
- **Fail-dark:** the PCA9685s hold their last outputs if the Mega dies, which could leave a stale green. So every
  board's OE (output enable) pin goes to one Mega pin (**A13**, agreed with Pin Map) with a pull-up. The firmware
  drives it low only while it is running; a reset leaves the pin floating, the pull-up sets OE high, every output
  goes LOW (OUTNE = 00), and every head goes dark. In Pin Map's hut-0 proposal A13 is the OE of every light board: these four, the block lights
  (0x40) and the Pi temperature bar (0x43). The servo board is not on it. The pull-up has to win against the OE pull-downs of
  every board on the line in parallel, so its value is set once the board is chosen, from its schematic.
- **Dark means stop.** A Mega reset, a bootloader wait, or a `mega_feed` DTR recovery after 3 s of Mega silence
  darkens every board on A13 together for a second or more. That is safe only because dark is defined as stop
  (section 2), as on a real railway, and nothing in KITT reads the lights to decide anything.
- **Power:** the light boards run from their own 5 V supply, never through the Mega (owner 2026-12-12: "LED driver
  boards and servos on their own 5 V supply"), with grounds common. When sourcing, the LED current comes through
  each PCA9685's own supply pin (VDD), so that pin is fed from this supply; how the chosen board routes VDD and the
  I2C pull-ups is checked on its schematic. At most one LED is lit per head, 3 per board, so at most 12 at under
  10 mA each (well under 120 mA in total; each chip's ground limit is 400 mA). The supply is sized and checked in
  Cirkitt before wiring.
- **Separate from the servo board:** the turnout servos also move to a PCA9685 on the Mega (owner 2026-12-12, no
  Mini Maestro), but that board runs at 50 Hz. The light boards stay separate so they can run at a higher PWM
  frequency (proposed about 1 kHz, no visible flicker).
- **Full-size layout ("hut 0"):** the test table works like a full-size hut (owner 2026-12-12). Each hut's Mega drives
  its own turnouts' signals the same way: one light board per turnout, channels 0-8 in the same order, the same
  10-pin plug. A hut with 2 turnouts has 18 turnout lamps; each board's spare channels 9-15 can carry the occupancy
  lights (3 per block) of the blocks next to that turnout.

Pin Map agreed 0x48-0x4B and A13 on 2026-12-12. They are in `hardware/wiring/inventory.toml` as proposed:
`pca9685_sig1`-`sig4`, and one item per head (`turnout_signal_t1_p`, `_m`, `_s` ... `t4_s`) with its three
`pwm-channel` rows, so a channel used twice is caught. That needs Pin Map's PR 110 (stacked on PR 104). The Cirkitt
wiring file follows once the owner approves.

## 4. Firmware and Pi side (later, after the owner approves the meanings)

- Pi: the aspect logic above, fed by KITT's turnout, IR and occupancy states; it sends aspects to the Mega through
  `mega_feed` (the only program that opens the Mega's port).
- Occupancy input: reuse Block Occupancy Lights' `read_shared(data_dir, now)` (`services/pi_services/block_lights.py`,
  PR 117). It reads KITT LINK's `occupancy_report.json`, gives every block UNKNOWN if the report is missing or older
  than 10 s, and gives the next-block-ahead set. Aspects use the combined `report.state(block)` (OCCUPIED / CLEAR /
  UNKNOWN), not the block lights' separate sensor and logic lights. The next signal ahead needs the topology
  (`occupancy.Topo` or `link_locos` path_ahead) plus turnout positions, which this module adds.
- Mega (`kitt_mega`): drives the PCA9685s over I2C, does the flashing, drives A13, and falls back to all-flashing-red
  after 5 s without a fresh aspect message.

## Open questions for the owner

1. **The LEDs.** A photo of the LED box or bag (Amazon B073QMYKDM): size (3 or 5 mm), colours, and the resistor value
   if the kit includes resistors. The printed head's size follows from the LED.
2. **The look.** Approve the renders in `hardware/3d/turnout-signal/renders/` (HO, railway style with hoods, about
   72 mm tall, one mast with the points head on one face and the main and siding heads side by side on the other),
   or send a photo of the look you want. The alternative is a small separate mast beside each leg: 3 masts, 3 plugs
   and 3 holes per turnout.
3. **Light order.** Top to bottom green, yellow, red (railway) is drawn. Is that right?
4. **Meanings.** Approve section 2.
5. **Lights during a Mega reset.** Proposed: every head goes dark (dark = stop). Alternative (suggested by Pi
   Temperature Lights): every head shows red when nothing drives it. That needs the red LEDs wired the other way
   (sinking, anode to +5 V) while yellow and green stay sourcing, so each signal needs both a +5 V and a ground
   common (11 wires, a 2x6 plug). Wiring every LED to sink would light green and yellow too, so it is not an option.
6. **Driver boards.** Four PCA9685 boards: does KITT have any, and which board?
