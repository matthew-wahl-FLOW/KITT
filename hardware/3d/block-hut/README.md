# Block hut

A small 3D-printed trackside building for one block's electronics on the full-size layout. It holds
one Arduino and one Pololu Maestro. Three 12 V fans on the roof form a "cooling tower", switched by
the Arduino from a temperature sensor. Why one hut per block, and what goes in it:
[docs/full-layout-block-control.md](../../../docs/full-layout-block-control.md).

**Status: draft, not for printing.** Waiting on the owner for:

- **Q6, the fan's size.** The CJY 12 V 0.12 A fan's frame size and thickness haven't been measured.
  The model uses 40 × 40 × 10 mm as a placeholder, so the tower and roof opening are not final.
- **Q7, the style.** Three styles are drawn (below), and the owner picks one.
- The Arduino and Maestro choice (Q2, Q3). The model takes either.

Nothing is printed or bought until the owner says so.

![assembly](img/assembly.png)

## Parts

| Part | File | Prints | Notes |
|---|---|---|---|
| Base | `stl/block_hut_base.stl` | flat, as drawn, no support | Screws to the layout (2 × #6 countersunk). Board standoffs, a cable slot to under the layout, zip-tie anchors, a locating rim, 4 magnet pockets |
| Shell | `stl/block_hut_shell.stl` | upright, open end down, no support | The four walls. Lifts off the base for service. Door opening, 6 intake vents, 2 cable notches in the back wall, corner pins for the roof |
| Door | `stl/block_hut_door.stl` | flat, trim up | Presses into the door opening. Removing it reaches the Arduino's USB socket without lifting the shell |
| Roof | `stl/block_hut_roof.stl` | flat side down, no support | Flat curb for the tower, the air opening under it, holes for the shell's corner pins |
| Fan tower | `stl/block_hut_tower.stl` | upright, flange down | Three fan cells and stacks with guard bars. Fans screw up against the deck with their own screws. Shared module: `hardware/3d/fan-tower/fan_tower.scad` |

Size with the Mega 2560, Mini Maestro 12 and 40 mm fans: **154 × 93 mm outside, 48 mm walls**,
plus the roof and tower. In HO (1:87) that is a 13.4 × 8.1 m equipment building with 4.2 m walls.
The length is set by the electronics and by the three fans side by side. Bigger fans make the
building longer automatically.

## What's inside

![layout](img/layout.png)

Inside the walls (149.5 × 88.3 mm):

- **Arduino** on 5 mm standoffs, USB end toward the door. With the Mega 2560, all 6 holes are used
  (M3 self-tapping, pilot holes 2.6 mm).
- **Maestro** beside it, its USB socket toward the back wall (Pololu holes for #2 or M2 screws, pilot
  holes 1.8 mm).
- **Interface bay**, 30 mm deep along the front wall, the whole length of the hut. It holds the
  RS-485 module and its two RJ45 jacks, the DCC optocoupler, the fan MOSFET, the 12→5 V and 12→6 V
  buck converters, and **the block's light connectors**. These modules aren't chosen yet, so the bay
  has zip-tie anchors and flat floor rather than fixed holes. A strip of 2.54 mm headers or JST-XH
  sockets for the lights fits along the front wall.
- **Cable entries**: a 14 × 70 mm slot through the floor, for wires coming up from under the layout
  (Cat5e in and out, 12 V, DCC feeder, detectors, IR sensors, servo leads, lights). Two 12 × 7 mm
  notches at the bottom of the back wall take wiring run on the surface.
- **Airflow**: in through the six low vents in the long walls, out through the three fans in the
  roof tower.

## Service

1. Unplug the door to reach the Arduino's USB socket (flashing, bench checks).
2. Lift the shell off the base for everything else. Optional 6 × 3 mm disc magnets in the base and
   shell corners hold it down; without them it sits on the locating rim. The roof and tower come off
   with the shell: unplug the fans' 2-pin lead first.
3. The roof also lifts off the shell (corner pins) to reach the fans.

## Board dimensions (sources)

From the makers' drawings, not measured or guessed. All in `boards.scad`:

| Board | Size (mm) | Holes | Source |
|---|---|---|---|
| Arduino Mega 2560 Rev3 | 101.6 × 53.34, USB-B overhangs 6.34 | 6 × Ø3.2 at (13.97, 2.54), (15.24, 50.8), (66.04, 7.62), (66.04, 35.56), (90.17, 50.8), (96.52, 2.54) | Arduino board file `MEGA2560_Rev3e.brd` |
| Arduino Nano Every | 43.18 × 17.78 | 4 × Ø1.65, 1.27 from each edge | Nano Every datasheet ABX00028, §7.1 |
| Pololu Mini Maestro 12 | 27.9 × 36.1 (1100 × 1420 mil); headers 8.5 above the PCB | 2 × Ø2.18 at (2.54, 2.54), (15.24, 33.02) | Pololu drawing usc03a (pololu.com/file/0J1173) |
| Pololu Micro Maestro 6 | 21.6 × 30.5 (850 × 1200 mil) | 2 × Ø2.18 at (2.54, 27.94), (19.05, 13.34) | Pololu drawing usc02a (pololu.com/file/0J1172) |

The Nano Every's micro-USB overhang is not dimensioned in its datasheet. The model leaves 3 mm for it.

## Styles (owner picks, Q7)

Mid-1990s Pacific Northwest, the kind of building along the rail line from Creston to Vancouver.
Reference photos and the owner's pick: see "Style references" below.

| `style=` | Look | Walls | Roof |
|---|---|---|---|
| `bungalow` | CP Rail prefab signal/equipment bungalow | ribbed sheet metal, wall-mounted A/C unit | low 10° gable, standing seams |
| `section_house` | wooden section house or tool shed | board and batten, corner boards | 30° gable for snow |
| `block_building` | concrete-block communications building | block coursing | flat, with parapet |

Render a style: `./export.sh -D 'style="section_house"'`.

## Style references

(Being collected; the owner's pick goes here.)

## Print plan

Draft, for when the fan size and style are settled. It assumes PLA or PETG on a bed of at least
160 × 100 mm, with a 0.4 mm nozzle and 0.2 mm layers.

| Part | Orientation | Support | Infill | Approx. time / material |
|---|---|---|---|---|
| Base | flat | none | 20 % | to be filled in from the slicer |
| Shell | upright | none (vents, door and notches bridge 12–22 mm) | 15 % | |
| Door | flat, trim up | none | 100 % | |
| Roof | flat side down | none | 10 % | |
| Fan tower | upright | none (deck and guard bars bridge) | 20 % | |

PETG is the safer choice near warm electronics and fans; PLA softens at about 55–60 °C.

Hardware per hut: 6 × M3 × 6 self-tapping (Mega), 2 × M2 × 6 (Maestro), 12 fan screws (they come
with the fans), 4 × M2.5 × 8 self-tapping (tower to roof), 2 × #6 wood screws (base to layout),
optional 8 × 6 × 3 mm disc magnets.

## Re-render

```bash
./export.sh
```

Needs OpenSCAD (tested with 2021.01). Parameters at the top of `block_hut.scad`: `arduino`,
`maestro`, `style`, `fan_size`, `fan_thk`, `wall_h`, `bay_d`.
