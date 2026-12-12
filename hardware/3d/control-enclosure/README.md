# Central control enclosure (Columbia Brewery)

The 3D-printed building inside the test table's west curve. It holds the Pi 5, the Mega and its sensor
shield, a PCA9685 servo board (the Mini Maestro is dropped, owner 2026-12-12), a DCC input board, the EX-CSB1, two USB hubs, the power supplies and the power bar.

**Stage: concept 1, waiting for the owner's approval (2026-12-12).** No printable parts have been
released, and nothing is printed or wired yet. Concept page:
https://claude.ai/artifact/TRJfujfDEBrXw7zwNti8w1 (source in `concept/`, images in `renders/`).

## Files

| File | What it is |
|---|---|
| `params.scad` | Every size. Each one is either sourced (cited on its line) or an allowance named `*_allow` until the owner measures |
| `control_enclosure.scad` | The building. `view` = assembled, lids_off, cutaway, power_open, exploded, fan_tower or deck_plan |
| `../common/fan_tower.scad` | Three-fan cooling-tower module, shared with the Block Controller Hut and the Turnout Stop Lights |
| `renders/` | Concept images |
| `concept/index.html` | Concept page for the owner |

## Render

OpenSCAD 2021.01. The Pi has no system package installed, so a copy is unpacked under
`~/.local/opt/openscad-deb` and run through `~/.local/bin/openscad`.

```bash
openscad -D 'view="assembled"' --imgsize=1400,1000 --camera=240,140,120,60,0,25,1250 -o front.png control_enclosure.scad
```

## Layout

- **Power storey**, floor to the deck at 100 mm: the power bar along the rear wall with the supplies in it. It is reached
  through the removable lower west panel (two halves), or through the annex east wall. Owner go-ahead 2026-12-12: every Arduino
  has its own supply on the same power bar as the CSB1, and USB is data only after the swap. LED driver boards and servos share their
  own 5 V supply. Allowed for: Pi 5 V, CSB1 12 V, LED+servo 5 V, hubs, Mega 1, Mega 2 and 3 (future), fans 12 V. Lights and fans
  never draw through an Arduino's regulator, and grounds are common. Supply sizes are allowances until the owner confirms models.
  DC cords rise through a west-wall deck slot (at the Megas' barrel jacks) and the rear slot (Pi, hubs, CSB1, 5 V to the PCA9685 boards). View
  `power_plan` shows it from above.
- **Deck**: 4 lift-out tiles with M3 nut pockets on a 20 mm grid. Each board sits on a printed sled that bolts anywhere on it.
- **Electronics storey**, 100 to 230 mm: the Mega, the PCA9685 servo board, the DCC input board and two spare Mega spaces at the front under the west lid. The Pi 5
  and the hubs sit at the back under the fans. The CSB1 is on the east side, with the future EX-MotorShield8874 stacked on it.
- **Roof**: two gravity lids lift off, with no tools. The fixed rear strip carries the cooling tower.
- **Downspouts**: hollow U-channels with snap covers, one wiring group each (Test Table Wiring, PR 106). East wall, 62 mm from
  the front: DCC trunks, 22 x 15 mm outside, about 16 % fill with nine 16 AWG wires. Rear wall at 40 mm: B1's feed through its
  BD20. Rear at 230 mm: logic (Mega). Rear at 360 mm: servo (PCA9685). Rear channels are 16 x 12 mm. The mains cord leaves at
  the rear-west corner.
- **Status face**: one removable panel, 98 x 166 mm, in the tower front, facing the person at the table. Left: the Pi temperature
  bar, 10 LEDs up the edge, LED 1 at the bottom, Mega D2-D11. Top: the track-power lamp, D33 green, D32 red and D31 yellow. Below
  them: EPICAC's 8 x 8 grid and the blue beer-order row. Behind it are two keyed IDC plugs, so the face comes off: a 2 x 8 for the bar
  (12 lines with spares), the lamp (3) and GND, and EPICAC's own 2 x 5. The 220 ohm resistors go on a board on the back of the face.
  The ribbons run along the inside of the front wall to the Mega.
- **Airflow**: in through the front and west louvres above the deck, across the boards, and out through the 3 fans. Supply heat
  rises through a rear deck slot directly under the fans.

## Fans (proposed, not wired)

Mega **A14** (used as a plain digital output; D44 and D30 are proposed for the block lights, and every PWM pin is taken) drives one logic-level N-MOSFET
(for example an IRLZ44N) for all three fans. It has a 220 Ω gate resistor, a 10 kΩ gate pull-up to the Mega's 5 V (so the
fans are ON at power-up and during a reset), and a 1N5819 flyback diode across the fans. Unknown = fans on: at power-up and on a
watchdog. The fan output needs a kitt_mega change, which belongs to the Mega Firmware session and goes to Mom as a major change first. The load is 3 × 0.12 A = 0.36 A at 12 V. The fans switch
on and off with hysteresis. The proposal is on at 35 °C and off at 30 °C, measured inside the electronics storey, and on if
the sensor fails. The Mega has no temperature sensor of its own. The owner approves the thresholds and the sensor.

## Waiting on the owner

Scale (1:86 or 1:87), the clear space inside the west curve, the fan's hole pitch and hole size (size known: 40 x 40 x 10 mm), which PCA9685 breakout, a sensor shield
photo and stack height, the USB hubs, the power supplies (plus a 5 V supply for EPICAC, about 0.5 A), the power bar, the printer
bed and fastener choice, and the LED size (3 or 5 mm).
