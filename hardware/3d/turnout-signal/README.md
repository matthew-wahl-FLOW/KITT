# Turnout stop light (3D-printed)

One stop light per turnout, asked for by the owner on 2026-12-12: "a 3d printed little stop light that we put at all
turnouts. needs to face both ways (6 lights total) and sit hot glued on a plywood board." Changed the same day: "separate
set of signal light for trains in b3 and b4 heading into b2. for all main/sidings". So each signal has three 3-light
heads (9 LEDs): one facing the points, and one for each leg (main and siding) side by side on the other face.

**Status: design draft. The look, the LED size and the aspect meanings are waiting for the owner.** Nothing is wired
or flashed. What the lights mean, and how they connect to the Mega, is in [docs/turnout-signals.md](../../../docs/turnout-signals.md).

| Points side (head P) | Legs side (heads M and S) |
|---|---|
| ![Points side, 3 mm LEDs](renders/assembly-led3.png) | ![Legs side, 3 mm LEDs](renders/assembly-led3-legs.png) |

## What it is

| Part | Per signal | What it does |
|---|---|---|
| `shell_p` | 1 | Head **P**: one 3-light head, faces trains coming from the points (trunk) side. |
| `shell_l` | 1 | Heads **M** and **S**: two 3-light heads side by side, for trains on the main and on the siding. Glued back to back with `shell_p`. |
| `mast` | 1 | Hollow mast (4.0 mm OD, 2.4 mm bore), carries the 10 wires. A 5/32" (3.97 mm) brass tube fits the same sockets. |
| `cap` | 1 | Relay box. Holds the mast and a 2x5 male pin header (pins down). It is the plug: lift the signal straight up to unplug it. |
| `footing` | 1 | Hot-glued to the plywood. Holds a 2x5 female header (the socket). The under-table cable is soldered to it. |

Sizes with 3 mm LEDs: heads 13.2 mm wide on the legs side (6.2 mm on the points side), 9.0 mm deep, 20.8 mm tall; relay
box 18.1 x 10.5 x 19.2 mm; footing 25.1 x 17.5 mm; about 72 mm tall above the plywood (about 6.3 m in HO). With 5 mm
LEDs the heads are 17.2 mm wide, 11.0 deep and 26.8 tall, and the signal 78 mm tall.
A 3 mm LED is about 26 cm across in HO, so the head is bigger than a real HO head; the LED sets the size.

The cap's chamfered corner matches the footing's boss, so the signal only plugs in one way round.

## The LEDs: not known yet

The owner's LEDs are Amazon B073QMYKDM ([owner-led-stock]). Their size, colours and resistor values are **not known**.
The model uses the common 3 mm (T-1) and 5 mm (T-1 3/4) sizes only as placeholders. Before printing a batch:

1. Measure one LED: body diameter (`led_d`), rim diameter (`led_flange_d`), rim thickness (`led_flange_t`), and rim to
   dome tip (`led_len`).
2. Set `led_size` and those four numbers at the top of `turnout_signal.scad`, run `./build.sh`, print one shell, and
   check that an LED pushes in snugly with its rim on the back of the face plate.

Both sizes are pre-built in `stl/led3/` and `stl/led5/`.

## Bill of materials (per signal)

| Qty | Item | Notes |
|---|---|---|
| 9 | LED, from the owner's kit | 3 red, 3 yellow, 3 green (one of each per head) |
| 1 | 2x5 male pin header, 2.54 mm, straight | standard: 6 mm mating pins, 3 mm tails |
| 1 | 2x5 female pin header, 2.54 mm, 8.5 mm body | |
| ~0.8 m | 30 AWG wire-wrap (Kynar) wire, 10 pieces | mast to header; one colour for the common, another for the rest |
| 1 | 10-conductor cable, length to suit | footing to the LED driver under the table |
| 9 | resistor, one per LED | 470 ohm to 1 kohm, final value from the LEDs' specs (**not known yet**). They sit under the table, not in the signal. |

## Wiring

All nine LEDs share one common cathode (ground). Each anode has its own wire, so 10 wires run down the mast. The
driver sources the current, so the LEDs stay dark at power-up and on reset (docs/turnout-signals.md, section 3).

Header pins, counted as on a normal 2x5 header (pin 1 at the marked corner: the dimple on the footing boss and the
dimple low on the cap's side; odd pins in one row, even pins in the other):

| Pin | Signal |
|---|---|
| 1 | COMMON, ground, all nine cathodes |
| 2 | P red |
| 3 | P yellow |
| 4 | P green |
| 5 | M red (main leg) |
| 6 | M yellow |
| 7 | M green |
| 8 | S red (siding leg) |
| 9 | S yellow |
| 10 | S green |

M is the column on the main's side of the mast, S the one on the siding's side. Which column that is depends on the
turnout's hand, so check it at the turnout before soldering: pins 5-7 always go to the main's head.

The resistors and the LED driver are under the table; see [docs/turnout-signals.md](../../../docs/turnout-signals.md).

## Print plan

Material: PETG or PLA, black for the shells, grey for the rest (or paint). 0.4 mm nozzle; 0.12 mm layers for the shells,
0.16-0.2 mm for the rest. No supports for any part.

| Part | Orientation | Notes |
|---|---|---|
| `shell_p`, `shell_l` | glue face on the bed, lens face up (as exported) | The visors print straight up. The cavity roof is a short bridge. |
| `mast` | standing (as exported), 5 mm brim | Or cut a 5/32" brass tube to 37 mm. |
| `cap` | upside down, top on the bed (as exported) | No overhangs. |
| `footing` | plate on the bed (as exported) | |

`stl/led3/plate.stl` (and `led5`) has all five parts of one signal laid out on one plate. For the test table's four
turnouts print 4 plates (4 of each part), plus one spare `shell_p` to try the LED fit first.

## Assembly

1. Decide at the turnout which column of `shell_l` is on the main's side (M) and mark it.
2. Push the LEDs into the shells from the back (cavity side): green top, yellow middle, red bottom (the railway
   order; the owner may choose another). Bend all nine cathodes (the short leg, flat side of the rim) together and solder them to the
   common wire. Solder one wire to each anode. Label the wires with the pin numbers above.
3. Thread the 10 wires down through the mast, lay them into the half-sockets, and glue the shells back to back with the
   mast top between them (CA or plastic cement).
4. Thread the wires through the cap's top hole, glue the mast into the cap, solder the wires to the male header's
   short tails (heat shrink on each), and press the header up into the cap until it stops on the ledge, mating pins
   down. A drop of CA holds it.
5. Drill a 10 mm hole in the plywood where the footing goes. Thread the 10-conductor cable up through it, solder it to
   the female header's tails in the same pin order, press the header into the footing (pin 1 at the dimple), and
   hot-glue the footing over the hole.
6. Plug the signal in: chamfered corners together, straight down.

Placement: the long side of the footing runs along the track, so the heads face along the track. Head P faces the
points end; heads M and S face the frog end, M on the main's side. Keep the whole signal clear of the widest car and loco on the layout; check with an NMRA gauge or the
widest car before gluing.

## Rebuilding

```bash
OPENSCAD=openscad ./build.sh
```

`build.sh` writes `stl/led3/*`, `stl/led5/*` and `renders/*`. It needs OpenSCAD 2021.01 or later.

[owner-led-stock]: ../../../docs/turnout-signals.md#open-questions-for-the-owner
