# Block occupancy light fixture

One fixture per block, trackside: five LEDs in a horizontal row, three white then two red (owner,
2026-12-12: "track side but positioned horizontally"; the coloured signal lights are the ones that stand
vertical on a post; the red lights 4 and 5 were added the same day).
Design and wiring: [docs/block-lights.md](../../../docs/block-lights.md).

![The fixture for B1](preview.png)

| LED | Light | Wired to |
|---|---|---|
| 1 (left, from the aisle) | current draw | the block's BD20, terminals 4 (+V, through R1) and 3 |
| 2 (middle) | sensor | its Mega pin (or PCA9685 channel) through 470 Ω–1 kΩ |
| 3 | logic | its Mega pin (or PCA9685 channel) through 470 Ω–1 kΩ |
| 4 (red) | Pi lost | PCA9685 channel 12 or 13, through about 1 kΩ (sourced, like 2 and 3) |
| 5 (red, right) | Mega lost | a self-flashing red LED: LED supply 5 V → resistor → LED → PCA9685 channel 14 (B1–B3) or 15 (B4–B6), sunk |

Size: head 53 × 10 × 13 mm, LED centres 28 mm above the table, base 55 × 18 mm with two screw holes and a
6 mm wire hole under the post. The wires run down the hollow post into the table.

## Check before printing

- **LED diameter.** The model assumes 5 mm LEDs (`led_d = 5`) for all five, the self-flashing red one included. The owner's kit (Amazon B073QMYKDM) has not
  been measured. For 3 mm LEDs use `-D led_d=3 -D flange_d=3.8 -D pitch=7`.
- **Screws:** 2.2 mm clearance holes, for #2 or M2 wood screws.

## Export

```bash
cd hardware/3d/block-lights
for b in B1 B2 B3 B4 B5 B6; do openscad -o block_lights_body_$b.stl -D 'part="body"' -D "label=\"$b\"" block_lights.scad; done
openscad -o block_lights_cover.stl -D 'part="cover"' block_lights.scad
```

Print the body lying on its back (the open back of the head down on the bed): no supports needed, and
the LED holes come out round. Print six covers. Red LEDs 4 and 5 sit to the right of a wider gap. PLA is fine. Use an opaque colour so the LEDs don't light
each other up through the walls.

## Fitting

1. Push each LED in from the back until its rim sits in the counterbore, long leg (anode) up.
2. LED 1: anode → R1 → BD20 terminal 4; cathode → BD20 terminal 3. LEDs 2 and 3: anode → 470 Ω–1 kΩ → Mega pin (or PCA9685 channel);
   cathodes → GND. LED 4: anode → about 1 kΩ → its channel; cathode → GND. LED 5 (self-flashing): LED supply
   5 V → resistor (from its datasheet) → anode; cathode → channel 14 (B1–B3) or 15 (B4–B6). Sleeve the joints.
3. Run the wires down the post and through the table. Press the cover into the back of the head.
