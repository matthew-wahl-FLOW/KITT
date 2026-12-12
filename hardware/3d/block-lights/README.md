# Block occupancy light fixture

One fixture per block, trackside: three white LEDs in a horizontal row (owner, 2026-12-12: "track side
but positioned horizontally"; the coloured signal lights are the ones that stand vertical on a post).
Design and wiring: [docs/block-lights.md](../../../docs/block-lights.md).

![The fixture for B1](preview.png)

| LED | Light | Wired to |
|---|---|---|
| 1 (left, from the aisle) | current draw | the block's BD20, terminals 4 (+V, through R1) and 3 |
| 2 (middle) | sensor | its Mega pin (or PCA9685 channel) through 470 Ω–1 kΩ |
| 3 (right) | logic | its Mega pin (or PCA9685 channel) through 470 Ω–1 kΩ |

Size: head 32 × 10 × 13 mm, LED centres 28 mm above the table, base 40 × 18 mm with two screw holes and a
6 mm wire hole under the post. The wires run down the hollow post into the table.

## Check before printing

- **LED diameter.** The model assumes 5 mm LEDs (`led_d = 5`). The owner's kit (Amazon B073QMYKDM) has not
  been measured. For 3 mm LEDs use `-D led_d=3 -D flange_d=3.8 -D pitch=7`.
- **Screws:** 2.2 mm clearance holes, for #2 or M2 wood screws.

## Export

```bash
cd hardware/3d/block-lights
for b in B1 B2 B3 B4 B5 B6; do openscad -o block_lights_body_$b.stl -D 'part="body"' -D "label=\"$b\"" block_lights.scad; done
openscad -o block_lights_cover.stl -D 'part="cover"' block_lights.scad
```

Print the body lying on its back (the open back of the head down on the bed): no supports needed, and
the LED holes come out round. Print six covers. PLA is fine. Use an opaque colour so the LEDs don't light
each other up through the walls.

## Fitting

1. Push each LED in from the back until its rim sits in the counterbore, long leg (anode) up.
2. LED 1: anode → R1 → BD20 terminal 4; cathode → BD20 terminal 3. LEDs 2 and 3: anode → 470 Ω–1 kΩ → Mega pin (or PCA9685 channel);
   cathodes → Mega GND. Sleeve the joints.
3. Run the wires down the post and through the table. Press the cover into the back of the head.
