# Block hut

A small 3D-printed trackside building for one block's electronics on the full-size layout. It holds
one Arduino Mega 2560 and its PCA9685 servo and light boards. There is no Maestro (owner,
2026-12-12), and the test table is "hut 0" with the same electronics. Three 12 V fans on the roof form a "cooling tower", switched by
the Arduino from a temperature sensor. Why one hut per block, and what goes in it:
[docs/full-layout-block-control.md](../../../docs/full-layout-block-control.md).

**Status: draft, not for printing.** Waiting on the owner for:

- **Q7, the style.** Three styles are drawn (below), and the owner picks one.
- **Q8, which PCA9685 board.** Its outline and holes are needed for standoffs. Until then the
  driver bay beside the Mega is a flat floor with zip-tie anchors. The Datasheets session's candidate,
  Adafruit 815 (from Adafruit's design files, rev C), is 62.23 × 25.40 mm with 4 × Ø2.5 holes
  55.88 × 19.05 mm apart. A turnout hut needs 3 boards (servo plus 2 light boards), which is more than
  the bay holds, so the layout changes once the board is chosen.
- **Fan screw spacing and hole size.** The owner gave the fan as 40 × 40 × 10 mm. The 32 mm spacing
  and Ø3.4 holes are the Central Control Enclosure's placeholders, until the owner confirms them.

Decided: Mega 2560; fan 40 × 40 × 10 mm (CJY 12 V 0.12 A); no Maestro.

Nothing is printed or bought until the owner says so.

![assembly](img/assembly.png)

## Parts

| Part | File | Prints | Notes |
|---|---|---|---|
| Base | `stl/block_hut_base.stl` | flat, as drawn, no support | Screws to the layout (2 × #6 countersunk). Mega standoffs, driver bay, a cable slot to under the layout, zip-tie anchors, a locating rim, 4 magnet pockets |
| Shell | `stl/block_hut_shell.stl` | upright, open end down, no support | The four walls. Lifts off the base for service. Door opening, 6 intake vents, 2 cable notches in the back wall, corner pins for the roof |
| Door | `stl/block_hut_door.stl` | flat, trim up | Presses into the door opening. Removing it reaches the Arduino's USB socket without lifting the shell |
| Roof | `stl/block_hut_roof.stl` | flat side down, no support | Flat curb for the tower, the air opening under it, holes for the shell's corner pins |
| Fan tower casing | `stl/block_hut_tower_casing.stl` | upright, flange down | The shared module from the Central Control Enclosure session (`hardware/3d/common/fan_tower.scad`); the hut only calls it. 4 × M3 into the roof curb |
| Fan stack (× 3) | `stl/block_hut_tower_stack.stl` | upright | Clamps each 40 × 40 × 10 fan to the casing with 4 × M3 |
| Fan guard (× 3) | `stl/block_hut_tower_guard.stl` | flat | Snaps into each stack rim |

Size with the Mega 2560 and 40 mm fans: **171 × 93 mm outside, 48 mm walls**,
plus the roof and tower. In HO (1:87) that is a 14.9 × 8.1 m equipment building with 4.2 m walls.
The length is set by the electronics and by the three fans side by side. Bigger fans make the
building longer automatically.

## What's inside

![layout](img/layout.png)

Inside the walls (166 × 88.3 mm):

- **Arduino** on 5 mm standoffs, USB end toward the door. With the Mega 2560, all 6 holes are used
  (M3 self-tapping, pilot holes 2.6 mm).
- **Driver bay** beside it (34 × 53 mm), for the PCA9685 servo board and light boards. Standoffs get
  added once the board model is known (Q8).
- **Interface bay**, 30 mm deep along the front wall, the whole length of the hut. It holds the
  RS-485 module and its two RJ45 jacks, the DCC optocoupler, the fan MOSFET, the two 12→5 V
  buck converters (12 → 9 V into the Mega's VIN, 12 → 5 V for the servo and light boards), and **the block's light
  connectors**. These modules aren't chosen yet, so the bay
  has zip-tie anchors and flat floor rather than fixed holes. A strip of 2.54 mm headers or JST-XH
  sockets for the lights fits along the front wall.
- **Cable entries**: a 14 × 70 mm slot through the floor, for wires coming up from under the layout
  (Cat5e in and out, 12 V, DCC feeder, detectors, IR sensors, servo leads, lights). Two 12 × 7 mm
  notches at the bottom of the back wall take wiring run on the surface.
- **Airflow**: in through the six low vents in the long walls, out through the three fans in the
  roof tower. The fans blow up, and their leads drop through the roof opening into the hut.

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
| PCA9685 board | waiting on the model (Q8) | — | — |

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

Real photos found on 2026-12-12 (links only; the images belong to their photographers).

**CP wooden speeder shed / section tool house** (`section_house`). This style has the best era photos from the route:
- [Speeder Sheds at Field BC](https://www.flickr.com/photos/142269515@N05/37216936625/), Ken Young,
  11 Oct 1985, CP Mountain Sub. A long, low frame shed beside the track, with a shallow gable, small
  square side windows, a stovepipe and a ramp to the rails.
- [Speeder Shed at Midway](https://www.flickr.com/photos/38628255@N00/3714677717/), Robin Bodnaruk,
  2009, at the Kettle Valley Railway museum on Highway 3. It is a preserved CP combined tool and
  speeder shed, described as "typical of hundreds" at section points. It has boxcar-red drop siding,
  a steep grey cedar-shingle gable, and double plank doors with a strap latch on the gable end.

**CP metal signal/relay bungalow** (`bungalow`). Common in the 1990s, but no BC photo was found.
A 1968 CP employee news article ([okthepk.ca](https://www.okthepk.ca/dataCprSiding/cprNews/cpNews10/1968030101.htm))
gives CTC "metal bungalows" as about six feet square, which is 21 mm in HO. Ours would be far
larger than a real one.

**Concrete-block communications building** (`block_building`). No BC photo found.

Seen but not suited to a hut: a [Cranbrook beehive burner](https://www.flickr.com/photos/under_volcano/257594844/)
(2006) and the [Creston grain elevators](https://commons.wikimedia.org/wiki/File:Creston_BC_-_grain_elevators.jpg) (2009).

Scale: at 154 × 93 mm the hut is about 13 × 8 m in HO. That is bigger than any real speeder shed
(about 3 × 4.5 m) or relay bungalow, because the Mega and the three fans set its size. A long, low
shed reads best at this size.

## Print plan

Draft, for when the style is settled. It assumes PLA or PETG on a bed of at least
180 × 100 mm, with a 0.4 mm nozzle and 0.2 mm layers.

| Part | Orientation | Support | Infill | Approx. time / material |
|---|---|---|---|---|
| Base | flat | none | 20 % | to be filled in from the slicer |
| Shell | upright | none (vents, door and notches bridge 12–22 mm) | 15 % | |
| Door | flat, trim up | none | 100 % | |
| Roof | flat side down | none | 10 % | |
| Tower casing, 3 stacks, 3 guards | as in the shared module | none | 20 % | |

PETG is the safer choice near warm electronics and fans; PLA softens at about 55–60 °C.

Hardware per hut: 6 × M3 × 6 self-tapping (Mega), PCA9685 screws (once the board is known), 12 × M3 (fans to casing,
through the stacks), 4 × M3 × 8 self-tapping (tower to roof curb), 2 × #6 wood screws (base to layout),
optional 8 × 6 × 3 mm disc magnets.

## Re-render

```bash
./export.sh
```

Needs OpenSCAD (tested with 2021.01). Parameters at the top of `block_hut.scad`: `arduino`,
`style`, `fan_size`, `fan_thk`, `wall_h`, `bay_d`.
