# KITT device inventory

Every sensor, servo, light, controller and board in KITT, how far each one has got, and which pins it
uses. The owner asked for it on 2026-12-12: a full list of what is planned, bought, built, tested and
confirmed working, so every Arduino pin can be assigned and it is clear whether one Mega is enough.

```bash
python3 -m services.pi_services.kitt_inventory            # the whole report
python3 -m services.pi_services.kitt_inventory --pins     # the Mega pin map only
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

`evidence` is required for `tested` and `confirmed` ("owner by eye, 2026-12-12", "kitt_mega READY
line"). A device is never marked confirmed without evidence. Anything not sure stays `planned`
with a note that starts with `?`.

The field is called `stage`, not `status`, because Cirkitt's `status` (`placeholder`, `known`,
`verified`) says how sure a *fact* is, and `stage` says how far a *device* has got.

## One model with Cirkitt Designer

The inventory does not start a second wiring model. Each item points into Cirkitt's:

- `device`: a device id in `hardware/wiring/kitt-system.toml` (checked: an unknown id fails);
- `place`: a Cirkitt `[[place]]` id, when the item has one;
- `part`: a file in `hardware/parts/`.

`inventory.toml` is KITT's pin **assignment** table (the `pins.toml` of `docs/sensor-pins.md`, and
Cirkitt's decision 9.2), including devices not built yet. Cirkitt's `[[wires]]` and `[[firmware]]`
rows stay the as-wired and as-flashed detail. The file is not in `kitt-system.toml`'s `include`
list, because that loader expects `[[place]]`, `[[wires]]` and `[[firmware]]` tables.

## Pins

Each item's `pins` list gives `board`, `pin` (Arduino names: `D24`, `A8`), `role` and `assigned`:
`firmware` when a sketch claims it (then `firmware` names the constant, checked against
`firmware/arduino/kitt_mega/kitt_mega.ino`), or `proposed` for this file's suggestion. `needs`
lists pins still to find (`{ uart_rx = 5 }`). Pins on the CSB1 are VPINs; servos are Maestro
channels.

The checks, for the Mega 2560:

- the same pin used twice (an I2C bus shared by several boards is fine);
- a pin that cannot do the job: PWM only on D2-D13 and D44-D46, analog only on A0-A15, interrupts
  on D2, D3, D18-D21, hardware serial RX on D19, D17, D15;
- D0 and D1 (USB serial to the Pi), and the TX pin of a serial port a reader uses (it may only send
  on that port, for example to the Maestro), and the I2C and SPI pins once that bus is in use;
- a firmware pin that differs from the sketch, and a pin the sketch's READY line names that the
  inventory does not list;
- more servos than the Mini Maestro 12's 12 channels.

When the sketch is not in the checkout (`kitt_mega` is in PR 64, not yet on main), the firmware
check is skipped with a note. Pass `--sketch <file>` to check against another copy.

## Capacity

The report answers: does everything planned fit on one Mega? It counts free pins by kind and tries
to place every `needs`, first for sensors and lights (the owner's rule: "ONLY ONE MEGA FOR NOW. ALL
SENSOR AND LIGHT STUFF MUST LIVE ON MEGA"), then with the actuators whose board is not decided. Items
with an unknown count (`qty = "?"`) are listed, never guessed. When something does not fit, the
report lists the options; the owner decides.

## Later: a KITT LINK view

Planned to live with Cirkitt Designer, where the stages map to its panels (table above). The
module is GUI-free so a Cirkitt panel can call `load()`, `check()`, `capacity()` and
`pin_map_rows()`. Where it lives is being agreed with the Cirkitt Designer session.
