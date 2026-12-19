# KITT equipment tags

**Status (2026-12-12): prefixes approved by the owner ("Yes, approve the prefixes"); a few rules still
open (marked *open*).** The tags the owner gave are fixed: `BEER-01`, `BEER-02`, `COLD-01`, `BOS-01`, and the
light pattern `L-B3-B4-T2-CCW-G-01` (the owner dropped the lone `4` of their first example on
2026-12-12: "Drop it").

Every piece of KITT equipment gets one equipment tag: printed on a label stuck to it, and written
in the registry so the software, the wiring drawings and KITT LINK all use the same name. The owner asked
for it on 2026-12-12:

> all equipment (everything) needs equipment tags. kokanee express 1 & 2 e.g. BEER-01, BEER-02. every
> light. e.g L-B3-B4-4-T2-CCW-G-01 (LIGHT-BLOCK 3 & 4-TURNOUT 2-COUNTER CLOCKWISE TRAVEL-GREEN-LIGHT 1,
> COLD-01 (FRIDGE) BOS-01 (BER ORDERING STATION - THIS IS THE MANUAL RFID SCANNER FOR ORDERING A BEER
> (DIFFERENT THAN THE RFID SCOPE for train loco ID)

## 1. Rules for every tag

- Capital letters `A-Z`, digits `0-9` and hyphens only. No spaces, no lower case, no other punctuation.
- Starts with the class prefix (section 2) and ends with a number.
- The number is two digits, `01` to `99`. Cables use three (`CBL-001`), because there will be more than 99.
- Numbers count up from `01` within the same tag stem: `BEER-01`, `BEER-02`; `L-B3-B4-T2-CCW-G-01`,
  `L-B3-B4-T2-CCW-G-02` (the owner's "GREEN-LIGHT 1", "GREEN-LIGHT 2").
- **A tag names a position or a job, not a particular unit.** A like-for-like swap (a dead LED, a new
  servo in the same turnout) keeps the tag; the inventory records the swap. *(open: owner to confirm the
  general rule.)* Decided for the two units destroyed in the 2026-12-15 fault (D-206): the replacement Pi
  and the replacement EX-CSB1 keep `PI-01` and `CSB-01` (D-225), and the inventory records the swap.
- **A tag is never reused.** When a position is removed for good, its tag is retired: it stays in the
  registry with `retired = "<date>"` and a reason, and the check refuses any new item that takes it.
  Renaming is retire + new tag.
- One physical unit, one tag. A group (`qty` above 1) lists one tag per unit; a group whose count is
  not known yet (`qty = "?"`) has no tags until it is counted.

There are three shapes, all class first:

| Shape | Used for | Example |
|---|---|---|
| `<CLASS>-<nn>` | stand-alone equipment | `BEER-01`, `MEGA-01`, `PSU-02` |
| `<CLASS>-<where>-<nn>` | equipment fixed to the track, named by its block, turnout or end | `DET-B1-01`, `IR-T2-01`, `SRV-T3-01` |
| `<parent tag>-<CLASS>-<nn>` | a part built into one machine, removed with it | `COLD-01-SRV-01`, `LIFT-01-LSW-02` |

Lights have their own shape (section 3).

## 2. Classes

Approved by the owner on 2026-12-12. **Bold** = the owner's own words.

| Prefix | Class | Notes |
|---|---|---|
| **`BEER-`** | **Kokanee Express beer trains** | **`BEER-01` Kokanee Express 1 (6313), `BEER-02` Kokanee Express 2 (CEFX 3176)** |
| `FRT-` | freight trains | `FRT-01` BC Rail 645, `FRT-02` BC Rail 688 (the owner's roster, 2026-12-10) |
| **`L-`** | **every light** | section 3 |
| **`COLD-`** | **fridge** | **`COLD-01`** |
| **`BOS-`** | **beer ordering station** (the manual RFID scanner people use to order) | **`BOS-01`**. Its reader is part of it: `BOS-01-RDR-01` |
| `LIFT-` | track lift | `LIFT-01` |
| `ELEV-` | elevator | `ELEV-01` |
| `DET-` | block detector (BD20 or other) | `DET-<block>-<nn>`: `DET-B1-01` |
| `RFID-` | loco ID RFID reader on the track (not the BOS) | `RFID-01` to `RFID-08`. The tags on the locos belong to their train (`BEER-01`), no tag of their own |
| `IR-` | IR sensor on the track (turnout foul, siding) | `IR-T1-01` (T1 foul); siding ends `IR-B4-W-01`, `IR-B4-E-01` |
| `SPOT-` | spot sensor (a track position, e.g. delivery exit) | `SPOT-01` loop exit, `SPOT-02` staging exit, `SPOT-03` delivery exit |
| `T` | turnout (track) | keeps its track name `T1` to `T4`, as in the light tags |
| `SRV-` | servo (turnout motor or other) | turnouts `SRV-T1-01`; in a machine `COLD-01-SRV-01` |
| `MTR-` | motor (lift, elevator) | `LIFT-01-MTR-01` |
| `RLY-` | relay | `COLD-01-RLY-01` (Peltier), `COLD-01-RLY-02` (fan) |
| `LSW-` | limit switch | `LIFT-01-LSW-01` (up), `LIFT-01-LSW-02` (down) |
| `SEN-` | other sensor built into a machine (door, temperature, stock) | `COLD-01-SEN-01` (door) |
| `LC-` | load cell (with its amplifier) | `BEER-01-LC-01` once it is known which car carries it |
| `PI-` | Raspberry Pi | `PI-01`. The Pi destroyed in the 2026-12-15 fault (D-206) is replaced; the replacement keeps `PI-01` (D-225) |
| `MEGA-` | Arduino Mega | `MEGA-01` |
| `CSB-` | EX-CSB1 command station | `CSB-01`. The unit destroyed in the 2026-12-15 fault (D-206) is replaced; the replacement keeps `CSB-01` (D-225) |
| `SHLD-` | shield on a board | `SHLD-01` Mega sensor shield, `SHLD-02` EX-MotorShield8874 |
| `PWM-L-` | PCA9685 board that drives lights (D-210, replaces `LDRV-`) | `PWM-L-01` (0x40), `PWM-L-02` (0x41) |
| `PWM-S-` | PCA9685 board that drives servos (D-210) | `PWM-S-01` (a hut servo board) |
| `NODE-` | CAN turnout node or other non-Mega microcontroller, an ESP32 included (D-225; CAN nodes approved in D-207). There is no `ESP-` class | `NODE-01` |
| `HUB-` | USB hub | `HUB-01` |
| `PSU-` | power supply | `PSU-01` Pi, `PSU-02` CSB1, `PSU-03` accessory |
| `ESTOP-` | emergency stop | `ESTOP-01` |
| `FAN-` | fan | built into a structure: `ENC-01-FAN-01` to `-03`, `HUT-01-FAN-01` to `-03` (three-fan towers); on its own `FAN-01` |
| `ENC-` | enclosure | `ENC-01` central control enclosure |
| `HUT-` | trackside block controller hut | `HUT-01` to `HUT-06` = huts H1 to H6. Hut 0 is the test table itself, not a hut structure: its equipment is tagged on its own (`MEGA-01`) |
| `AC-` | mains outlet or power strip | `AC-01` |
| `B` | track block | keeps its block name `B1` to `B6`, as in the light tags; the main track is its blocks |
| `PROG-` | programming track | `PROG-01` |
| `CBL-` | cable (one run from one tag to another) | `CBL-001`. The registry records both ends by tag |

*Open:* a PCA9685 that drives both lights and servos has no decided prefix. *Open:* whether the Pololu
Maestro gets a tag class. The Maestro is allowed again as a turnout controller type (D-218, which
supersedes M-03), so "no Maestro" in the first version of this page no longer applies; the owner decides
the class.

A class the table doesn't cover gets a new prefix only with the owner's yes, added here first.

## 3. Lights

The owner's example, field by field:

```
L  - B3-B4  - T2      - CCW                - G     - 01
|    blocks   turnout   direction of travel   colour  number
```

| Field | Rule |
|---|---|
| `L` | every light |
| blocks | the block or blocks it governs, lowest first, each `B<n>`: `B3-B4` = "BLOCK 3 & 4" |
| turnout | the turnout it stands at, `T<n>` |
| direction | the travel it is for: `CW` or `CCW` (below) |
| colour | `G` green (the owner's). Proposed, *open*: `R` red, `Y` yellow, `B` blue, `W` white |
| number | `01`, `02` ... within the same stem |

**Direction.** CW and CCW are as seen on the track plan from above, north at the top, the same
definition `occupancy.toml` and KITT LINK already use. On the test oval, CW runs T1 → B3/B4 → T2 → B2 →
T3 → B5/B6 → T4 → B1 → T1: west to east along the north side, east to west along the south. CCW is the
other way. The full-size layout uses the same rule on its own track plan.

So `L-B3-B4-T2-CCW-G-01` is the first green light at turnout T2 for trains running CCW into B3/B4
(B3 north main, B4 north bypass, both between T1 and T2).

**Turnout signals** (owner, 2026-12-12: "separate set of signal light for trains in b3 and b4 heading
into b2. for all main/sidings"). A turnout has a head for trains coming from the points, and one head
per leg, main and siding each, for trains leaving that leg towards the points. The blocks field names
the blocks the head guards:

| Head at T2 | Tags |
|---|---|
| from the points (B2 into B3/B4) | `L-B3-B4-T2-CCW-R-01`, `-Y-01`, `-G-01` |
| on leg B3 (B3 into B2) | `L-B3-T2-CW-R-01`, `-Y-01`, `-G-01` |
| on leg B4 (B4 into B2) | `L-B4-T2-CW-R-01`, `-Y-01`, `-G-01` |

**CROR signals.** PR 129 proposes CROR signals (Q-055 open; draft, not approved yet): per
turnout a two-head facing signal plus a main-exit head and a siding-exit dwarf. Their tags wait for PR 129.
Proposed then: the facing signal keeps the stem `L-B3-B4-T2-CCW`, with the upper (main) head `01` and the
lower (diverging) head `02`; the exit heads keep `L-B3-T2-CW-…` and `L-B4-T2-CW-…`.

Open, for the owner:

1. A light with no turnout (a block occupancy light on plain track), or for both directions: leave the
   field out (`L-B5-CW-R-01`)? *(open)*
2. Lights that are not on the track (the track-power lamp, the Pi temperature bar, EPICAC): a short job
   code in place of blocks/turnout/direction, `L-PWR-G-01`, `L-TEMP-B-01`, `L-EPI-...`? *(open)*

## 4. Registry

One source of truth, no new file. Agreed with Cirkitt Designer and Hardware Architecture & Pin Map on
2026-12-12:

- `hardware/wiring/inventory.toml`: a `tag` on every `[[items]]` entry (`tags = [...]` for a counted
  group, one per unit). An item has one or the other, never both. Items with pins or a Cirkitt place
  are one unit, so they use `tag`. The trains join the inventory as `kind = "train"` (`board = "none"`,
  no pins). A part built into a machine names it by tag: `parent = "COLD-01"`.
- A light item with several lamps (a signal head: one assembly, one plug, R/Y/G) tags each lamp on its
  pin row: `{ ..., item_pin = "R", tag = "L-B3-T2-CW-R-01" }`. Only lamp pins carry a tag (`pwm-channel`
  or `digital-out` on a `kind = "light"` item), never bus pins (SDA, SCL, OE). Such an item has no
  item-level `tag`, and each of its lamp pins has exactly one. Its stage stays per item.
- Cirkitt (`kitt-system.toml` and its includes) does not repeat equipment tags: a `[[place]]` takes
  its tag from the inventory item that names it, as it already does for `stage`. Places with no
  inventory item (resistors, connectors) keep their Cirkitt `ref` (R3, J2) as their label.
- Cables: `cable = "CBL-001"` on Cirkitt's `[[wires]]`. Every wire inside one physical cable shares it,
  and they must all run between the same two places. Wire ids (`W012`) stay as they are.
  Cirkitt checks the cable side (a cable tag repeats only across wires joining the same two places) and
  prints the cable tag on Build's labels and wire list, with the wire id kept small. Two inventory items
  naming the same place is an error (the place would get two tags).
- Retired tags stay in the file (`retired`, `retired_reason`). `kitt_inventory` drops retired items in
  one place (`Inventory.active()`), so they hold no pins and leave the capacity, stage, procurement and
  shopping counts. Only the tag check still sees them.
- For filtering (KITT LINK's System view), each item also gets `system` and `area`, so nothing has
  to parse a tag to group it (agreed with KITT LINK App).
  - `system`: `track-control`, `delivery`, `sensors`, `lights`, `power`, `controllers` (one each).
  - `area`: where it is, `B1`..`B6`, `T1`..`T4`, `COLD-01`, `LIFT-01`, `ELEV-01`, `BOS-01`, `ENC-01`,
    `HUT-01`, or a train tag.
  - Each `area` id has a title in an `[[areas]]` table in the same file (`id = "COLD-01"`,
    `title = "Fridge"`).
- Readers use `services/pi_services/kitt_tags.py`: `tag_rows()` (one plain row per tag: tag, item id,
  title, kind, system, area, place, device, parent, retired), `areas()` (area id to title) and
  `check()`. Standard library only; it only reads files.

Checks, run with the tests:

- every tag matches its class's pattern (section 2) or the light pattern (section 3);
- no tag appears twice, retired ones included;
- every inventory item with a count has its tags; an item with `qty = "?"` is listed as not tagged yet;
- an item has `tag` or `tags`, not both;
- a multi-lamp light item tags every lamp pin and has no item tag;
- uniqueness covers item tags, `tags` lists, pin tags and cable tags together, retired included;
- a `parent` tag exists and is not retired.

## 5. Labels

A printable label sheet made from the registry, sized for the owner's label maker (model and tape
width to come from the owner).

## 6. KITT LINK

Tags shown, read only, wherever KITT LINK shows equipment (the System/Wiring view, Cirkitt, detectors,
locos). Coordinated with the KITT LINK App session.

