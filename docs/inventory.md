# KITT device inventory

Every sensor, servo, light, controller and board in KITT, how far each one has got, and which pins it
uses. The owner asked for it on 2026-12-11: a full list of what is planned, bought, built, tested and
confirmed working, so every Arduino pin can be assigned and it is clear whether one Mega is enough.

```bash
python3 -m services.pi_services.kitt_inventory            # the whole report
python3 -m services.pi_services.kitt_inventory --pins     # the Mega pin map only
python3 -m services.pi_services.kitt_inventory --shopping # to buy, confirm first, on hold, acquired
```

Data: [`hardware/wiring/inventory.toml`](../hardware/wiring/inventory.toml). Code:
`services/pi_services/kitt_inventory.py`. Tests: `tests/unit/test_kitt_inventory.py`. Text only: it
reads files and never opens a board or a serial port.

## Stages

Each device is at one stage, with the date it reached it, who or what showed it, and notes.

| `stage` | Meaning | Cirkitt Designer panel |
|---|---|---|
| `planned` | planned | Design |
| `acquired` | acquired (bought, on hand) | Design |
| `installed` | installed / built, not tested | Build |
| `tested` | tested, not confirmed working | Test |
| `confirmed` | confirmed working | LIVE |

`evidence` is required for `tested` and `confirmed` ("owner by eye, 2026-12-11", "kitt_mega READY
line"). A device is never marked confirmed without evidence. Anything not sure stays `planned`
with a note that starts with `?`.

The field is called `stage`, not `status`, because Cirkitt's `status` (`placeholder`, `known`,
`verified`) says how sure a *fact* is, and `stage` says how far a *device* has got.

## Procurement: what to buy, and what to confirm first

The owner asked on 2026-12-12 for a list of components that are outstanding, acquired, and still to
be bought, and said nothing may be suggested for purchase until its choice is confirmed. Each item
gets a procurement state. It is worked out from other fields, never typed, so it cannot drift:

| Procurement | When |
|---|---|
| `acquired` | the stage is `acquired` or later |
| `on hold` | planned, and `on_hold` says why the owner put it off |
| `to buy` | planned, `part_choice` names the exact part, `choice_confirmed` says who confirmed it and when, and no `confirm` question is left |
| `outstanding` | everything else that is planned: confirm first, never buy |

Fields: `part_choice` (maker, model, listing), `choice_confirmed` (for example "owner, 2026-12-12"),
`confirm` (the exact questions for the owner), `on_hold`, and `source` and `price` (a candidate
source and the price seen, with the date). The checker warns when a source or price is written on a
part that is not `to buy`. A planned item with no confirmed part and no question written still
shows the question "Which part exactly?", so nothing falls through silently. Acquired items can
carry questions too, such as a supply's rating or a reader's pin.

`--shopping` prints four lists: to buy (with quantity, source and price), confirm first (each
question once, with the items waiting on it), on hold, and acquired. `device_rows()` carries the
same fields for Cirkitt's Devices & pins view.

## One model with Cirkitt Designer

The inventory does not start a second wiring model. Each item points into Cirkitt's:

- `device`: a device id in `hardware/wiring/kitt-system.toml` (checked: an unknown id fails);
- `place`: a Cirkitt `[[place]]` id, when the item has one;
- `part`: a file in `hardware/parts/`.

When `place` is set, leave out `device` and `part`: Cirkitt's place gives them, and its check
fails if they disagree. Use `device` and `part` only for items with no place yet.

`inventory.toml` is KITT's one pin **assignment** table (the `pins.toml` of `docs/sensor-pins.md`,
and Cirkitt's decision 9.2), including devices not built yet, with the sketch constant for each
firmware pin. Cirkitt drops its own `[[firmware]]` rows and leaves the firmware check to this
checker. Cirkitt's `[[wires]]` stay the as-wired copper: its rules check matches a wire that lands on
a board pin against the assignment for that item's `item_pin`. An assignment with no wire yet is
fine while the item is planned or acquired.

One item is one physical unit (`qty = 1`) whenever it has pins or a place. `qty` above 1, or `"?"`,
is only for groups with no pins yet.

A place's stage is read from the inventory item that names it; places and wires have no stage of
their own. Cirkitt's `status` stays `placeholder` or `known` (how sure the drawing is).
Detectors keep `commissioned` in the layout's `occupancy.toml`, because the occupancy engine reads it.
Cirkitt's `cirkitt_inventory.py` (PR 72, not merged yet) will flag a detector marked commissioned
whose inventory stage is not `confirmed`, and the reverse. Until then nothing checks it.

The file is not in `kitt-system.toml`'s `include` list. `kitt_inventory` imports only `link_system`,
and later Cirkitt's parts loader. Cirkitt imports `kitt_inventory`, not the other way round.

Agreed with the Cirkitt Designer session on 2026-12-11.

## Pins

Each item's `pins` list gives `board`, `pin` (Arduino names: `D24`, `A8`), `role`, `item_pin` (the
device's own pin, a `hardware/parts` pin name such as the BD20's `LOGIC`) and `assigned`:
`firmware` when a sketch claims it (then `firmware` names the constant, checked against
`firmware/arduino/kitt_mega/kitt_mega.ino`), or `proposed` for this file's suggestion. `needs`
lists pins still to find (`{ uart_rx = 5 }`). Pins on the CSB1 are VPINs; servos are Maestro
channels.

An item on the Mega's I2C bus lists its 7-bit addresses in `i2c = ["0x40"]` (addresses it uses, or
holds for boards still to come). The report prints the bus's addresses under the pin map.

A light driven by a PCA9685 names its channel: `{ board = "pca9685", pin = "CH0", role = "pwm-channel",
driver = "pca9685_sig1", item_pin = "R", assigned = "proposed" }`. `driver` is the item id of the board,
which must have an `i2c` address. The same channel on one board twice is a CONFLICT. The report shows
each board's channels used, out of 16. Channels use no Mega pins.

The checks, for the Mega 2560:

- the same pin used twice (an I2C bus shared by several boards is fine);
- a pin that cannot do the job: PWM only on D2-D13 and D44-D46, analog only on A0-A15, interrupts
  on D2, D3, D18-D21, hardware serial RX on D19, D17, D15;
- D0 and D1 (USB serial to the Pi), and the TX pin of a serial port a reader uses (it may only send
  on that port, for example to the Maestro), and the I2C and SPI pins once that bus is in use;
- a firmware pin that differs from the sketch, and a pin the sketch's READY line names that the
  inventory does not list;
- more servos than the Mini Maestro 12's 12 channels;
- the same I2C address on two items, or an item with addresses that does not claim D20/D21;
- the same PCA9685 channel twice, or a channel on a board that is not an item or has no address;
- any item at 0x70 while a PCA9685 is on the bus (a warning: every PCA9685 answers All Call 0x70 until the sketch clears MODE1 ALLCALL).

When the sketch is not in the checkout (`kitt_mega` is in PR 64, not yet on main), the firmware
check is skipped with a note. Pass `--sketch <file>` to check against another copy.

## Capacity

The report answers: does everything planned fit on one Mega? It counts free pins by kind and tries
to place every `needs`, first for sensors and lights (the owner's rule: "ONLY ONE MEGA FOR NOW. ALL
SENSOR AND LIGHT STUFF MUST LIVE ON MEGA"), then with the actuators whose board is not decided. Items
with an unknown count (`qty = "?"`) are listed, never guessed. When something does not fit, the
report lists the options; the owner decides.

## Later: a KITT LINK view

Cirkitt Designer hosts it: a "Devices & pins" view inside the Cirkitt tab, built after Cirkitt's
PR 69 once this is on main. Each Design box also shows its stage as a badge and shading. The Test
panel is where a device moves from installed to tested to confirmed (developer mode, with an audit
line). This module stays GUI-free. The view calls `load()`, `device_rows()` (plain rows),
`pin_map_rows()`, `stage_counts()`, `check()`, `capacity()` and `verdict()`.
