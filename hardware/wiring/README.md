# Wiring

Overview: Overview of layout wiring guidance.
Details: Summarizes wiring conventions and safety considerations.

Wiring guides and connection maps for the physical layout.

## System Overview
Wiring diagrams define how power, data, and sensor lines connect the layout. They
ensure the Pi, EX-CommandStation, microcontrollers, and sensors share a consistent
physical topology.

## Scope Breakdown
- **Pi**: Wiring guides cover Pi IO and power feeds.
- **EX-CSB1/EX-RAIL**: Track and accessory power wiring is specified here.
- **Web app**: UI status depends on wiring for sensors and outputs.
- **Python automation**: Wiring references support troubleshooting and maintenance.
- **Microcontrollers**: Wiring maps define UART, sensor, and actuator connections.
- **Sensors**: Wiring ensures sensor circuits match firmware expectations.
- **Messaging**: Sensor IDs align with MQTT topics from wiring docs.

## Control Flow
1. Wiring diagrams define the physical layout connections.
2. Installers wire the layout according to the diagrams.
3. Firmware and services use the documented IDs.

## Data Flow (authoritative sources)
- **Cable routes**: Wiring diagrams are authoritative.
- **Labeling**: Cable labels defined here are authoritative.
- **Connector pinouts**: Wiring diagrams are authoritative.

## Startup & Runtime Behavior
- Wiring validation occurs during commissioning.
- Updates should be reviewed before powering hardware.

## Operational Philosophy
- Maintain consistent labeling to simplify troubleshooting.
- Keep data wiring isolated from power runs.
- Validate wiring before firmware changes.

## Draft system drawing (with placeholders)

`kitt-system.toml` lists every device and every power and logic connection KITT knows about.
`kitt-power.svg` and `kitt-logic.svg` are wiring drawings generated from it, each with a wire
schedule. `kitt-system.svg` is the whole system on one page. KITT LINK's System and Wiring tabs
draw the same file.

**These are drafts. Do not wire from them.** Solid items come from KITT's firmware and BOM notes
and have not been checked against the layout. Grey dashed items marked PLACEHOLDER are not known
yet. To fill one in, edit `kitt-system.toml` (set `status = "known"` once checked), then run:

```bash
python3 -m services.pi_services.link_system --write
```

A unit test fails if the SVGs are out of date with the TOML.

## Gauge and load checks (Cirkitt Designer, first step)

`kitt-system.toml` can also carry electrical facts. Cirkitt Designer's checks use them to say
whether a wire's gauge, a voltage drop, a fuse, a supply, a resistor-and-LED pair or a board's own
5 V regulator (heat, and USB back-feed onto its 5 V rail) is suitable:

```bash
python3 -m services.pi_services.cirkitt_checks
```

Each result is OK, WARN, FAIL, CANNOT CHECK (with the facts it still needs) or NOT CHECKED (mains
wiring). A fact that is not in the file is reported as missing; it is never guessed. The thresholds
are the ones recommended in `docs/cirkitt-designer.md` (decision 9.5), not yet decided by the owner.
The checks are advice only and touch no hardware.

Fill in a fact once it is known. All are optional; numbers must be above 0. Lengths are one way, in
metres (the report also shows feet and inches).

| On | Field | Meaning |
|---|---|---|
| device | `supply_v`, `supply_a` | a supply's output voltage and current rating |
| device | `draw_a` | worst-case current the device draws; on a track, the trains on it |
| device | `regulator_v` | output of the board's own linear regulator (an Arduino's 5 V) |
| device | `regulator_w` | that regulator's safe dissipation in watts, cited (it depends on the board's copper) |
| link | `net` | `dc`, `ac` (mains: not checked), `dcc` (track power) or `logic` |
| link | `volts` | voltage on the link, when there is no supply upstream with `supply_v` |
| link | `awg` | wire gauge, 10 to 30 |
| link | `colour` | insulation colour(s) as bought, e.g. `"red/black"` |
| link | `length_m` | one-way length in metres |
| link | `bundle` | current-carrying wires sharing the bundle or cable (derates the gauge) |
| link | `current_a` | running current, when known or measured (otherwise worked out from `draw_a`) |
| link | `fuse_a` | fuse rating on this link |
| link | `trip_a` | the booster output's short-circuit trip current (DCC links) |
| link | `resistor_ohm`, `resistor_w` | a series resistor and its power rating |
| link | `led_vf`, `led_if_a` | the LED's forward voltage and current rating |
| link | `pin_limit_a` | the driving pin's recommended current limit |
| link | `into` | on a power link into a board with `regulator_v`: `regulator` (VIN, barrel jack) or `rail` (the 5V pin, USB) |

## Pin-level wiring (Cirkitt Designer, second step)

`kitt-system.toml` stays the system level: devices and links, as drawn by the System and Wiring
tabs. Its `include` lists wiring files in this folder that go down to pins and wires:

- `[[place]]`: a part from `hardware/parts/` placed in the wiring, either a system device
  (`id = "csb1"`) or a wiring-only item with its own `title` (a terminal strip, a gapped rail).
  `ref` is a stable reference designator (U2, TB1), never reused. `pullups` lists pins with a
  pull-up.
- `[[wires]]`: `from = "csb1:TRACK_A_1"`, `to = "track_main:RAIL_1"`, plus `net`, `colour`, `awg`,
  `length_m`, `current_a` (when known or measured), `status` and `link = "csb1 -> track_main"` when
  the wire details a system link.

Which board pin each device uses (and the sketch constant behind it) and how far each device has got
(planned, acquired, installed, tested, confirmed) are kept once, in the device inventory
(`inventory.toml`, added by the device inventory work, PR 71), not in these files.
`python3 -m services.pi_services.cirkitt_erc` also checks the two against each other
(`cirkitt_inventory.py`).

Nets are worked out from the wires and never typed twice. KITT LINK's Cirkitt Designer tab can edit
these files as a draft (Edit draft) and export the change as a patch for a pull request; it never
writes them itself. Check everything with:

```bash
python3 -m services.pi_services.cirkitt_erc --nets
```

`test-track.toml` holds the test track's track and detector wiring, all placeholders for now. The
Mega's pins are left out until the combined Mega sketch settles its pin map.

## Sections
- Track power bus routes and feeder drops.
- Accessory power bus for switches, signals, and lights.
- Data wiring for sensors, RFID readers, and control nodes.

## Conventions
- Red/black for track power, yellow/black for accessories.
- Label both ends of every cable with a durable tag.
- Keep low-voltage data wiring separated from track power runs.

## Missing Info
- Inputs: exact cable gauges and connector part numbers.
- Outputs: finalized wiring map with node IDs and cable labels.
- Actions: test procedure after wiring changes.
- Methods: grounding strategy and noise mitigation checklist.
