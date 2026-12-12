# KITT LINK: one BMS-style System view (design)

Status: **design only, nothing built.** This doc replaces KITT LINK's **System** and **Wiring (draft)**
tabs with one view. **Removing a tab is a major change** (owner, 2026-12-12: "flag major changes
(e.g. removing a tab from kitt-link, etc.)"), so nothing is removed until the owner approves this plan.
Mock-up: [kitt-link-bms-mockup.svg](kitt-link-bms-mockup.svg).

The owner's request (2026-12-12, through Mom): "combine the system and wiring tabs. redundant. should
be able to filter by power vs logic or both. level of detail (all wiring, all lights, etc. every
component should be clickable). filter by track control, delivery/ordering, etc, etc. should be like a
building bms system. should be able to easily focus on a particular area (fridge or lift, etc)."

## 1. What is there today

- **System** draws `hardware/wiring/kitt-system.toml` (23 devices, 27 links) with power and logic
  links together. Each device is coloured by what KITT LINK sees now: OK, stale, fault, no report,
  placeholder. Click a device for its live facts and notes (`link_system.live_health`, `details`).
- **Wiring (draft)** draws the **same file** again, as power *or* logic, with wire numbers and a wire
  schedule (pins, voltage, colour). "Go to Wiring" from "Where this sensor is used" outlines one device.
- **Cirkitt Designer** (developer mode) reads the same file plus its included pin-level files
  (`[[place]]`, `[[wires]]`, `hardware/parts/`) through `cirkitt_model`, and has its own LIVE panel.
- **Inventory** (`hardware/wiring/inventory.toml`) holds each device's stage
  (planned → confirmed), its pins and its kind (sensor, light, servo …).

So System and Wiring are two pictures of one model. The new view is one picture with filters, over
the same model. No second model.

## 2. The view

One tab, called **System** (the name stays; Wiring goes). It is laid out like a building BMS: a
toolbar of filters, the drawing in the middle, the selected thing's details at the right, and the wire
schedule underneath. See the mock-up.

### 2.1 Toolbar

| Control | Choices | What it does |
|---|---|---|
| **Layer** | Power · Logic · Both | which links and wires are drawn. Power red, logic blue, as today. Default Both |
| **Detail** | Devices · Every wire | *Devices*: one box per device and one line per link (today's System drawing). *Every wire*: Cirkitt's pin-level places and wires where they exist (terminal strips, resistors, each LED), and the device-level link where no pin-level wiring is recorded yet, drawn dashed and labelled "not wired in detail yet" |
| **Systems** | chips, any number: Power supply · Track control · Train detection · Delivery & ordering · Lights · Computers & links · Unassigned | shows only items in the chosen systems. Several chips = items in any of them. All on = everything |
| **Kind** | chips: Boards · Sensors · Lights · Actuators · Power · Wiring parts | the "all lights" kind of filter, from the item's kind (inventory or system `kind`) |
| **Focus** | an area list: Whole layout · Control enclosure · Test table · Track lift · Elevator · Fridge · Block B1 … B6 · Turnouts | zooms to that area's items and what they connect to one step out (a supply, the Mega). Breadcrumb "Whole layout › Fridge" and **Show all** (or Esc) |
| **Find** | a text box | an equipment tag, a name or an id. Picks and centres it |
| **Status** | chips: Fault · Stale · No report · Placeholder · OK | shows only items in those live states, e.g. "everything that is a placeholder" |

Filters combine (AND across controls, OR within one row of chips). The toolbar line under it says what
is shown: "Showing 6 of 23 devices, 4 of 27 links · Focus: Fridge · Layer: Both".

**Hidden neighbours are never silently cut.** When a shown item connects to something filtered out, the
line ends in a short stub with the other end's name in grey ("→ Arduino Mega (hidden)"). Clicking the
stub shows that item.

### 2.2 Every component is clickable

Click a device, a place (pin-level part), a wire or a link. The panel at the right shows:

- **Name, equipment tag, kind, systems, area** (tag from the Equipment Tags scheme: section 3).
- **Stage** from the inventory (planned, acquired, installed, tested, confirmed) with its date and
  evidence.
- **Now**: the live status and facts KITT LINK already has (`link_system.live_health`, the sensor
  rows, the firmware check), with the time of the last report. Unknown says unknown.
- **Wiring**: every link and wire at that item, both layers, with the other end, pins, net, voltage,
  colour, gauge, length and status, and any Cirkitt check result (gauge, load, ERC) as text.
- **Pins** (boards): which pins are used and by what, from the inventory.
- **Notes** and **where it is used** (the existing `link_xref` index: logic files, routes, firmware).
- Buttons: **Focus here** (this item and its neighbours), **Sensors tab** (its sensor row, when it has
  one), and, in developer mode only, **Open in Cirkitt**.

A double-click is **Focus here**. Clicking a wire picks the wire and lights up its two ends.

### 2.3 Wire schedule

Under the drawing, the wire table from today's Wiring tab: number, from, to, what (pins, voltage,
wire), status. It lists **only what the filters show**, and the selected item's wires are bold, as
"Go to Wiring" does today. Every wire, not just one layer, when Layer is Both.

### 2.4 Live colours and the never-guess rule

As today: green OK, amber stale or not visible, red fault, grey no report yet, grey dashed
PLACEHOLDER. Track power follows the owner's indicator colours (ON green, OFF red, unknown yellow).
Nothing is drawn as working unless a board said so. Placeholders stay visible in every filter unless the
Status chips leave them out, so "what is not known yet" is never hidden by accident.

### 2.5 What links into it

- "Where this sensor is used" → **Go to Wiring** becomes **Go to System**: focus on the device, both layers.
- The Monitor tab's sensor popover, the Sensors tab details and the Firmware check rows get **Show in
  System**.
- `--tab wiring` keeps working and opens System (same filters as the old Power/Logic choice).

## 3. Data: one model, two new optional fields

The view reads only what exists: `cirkitt_model` (kitt-system.toml + included wiring files + parts),
`inventory.toml`, the equipment tags, and KITT LINK's live state. It adds **two optional fields** on
`[[devices]]` in kitt-system.toml, checked against two top-level lists in the same file, so a typo is an
error, not a new area (agreed with Cirkitt Designer, 2026-12-12):

```toml
# top of kitt-system.toml
systems = ["power", "track", "detection", "delivery", "lights", "computers"]
areas = ["enclosure", "table", "lift", "elevator", "fridge"]

[[devices]]
id = "fridge"
systems = ["delivery"]          # one or more of the Systems chips
area = "fridge"                 # one Focus area
```

A `[[place]]` takes its system device's values, or its `of` device's for a wiring-only item (PR 96).
It sets its own `area` / `systems` only when they differ. `link_system.py` parses the device fields;
`cirkitt_model` parses the place override. Block areas (`block:B1` …) come from the layout's diagram,
not from this list.

Proposed ids (the owner names them; this is a first list from today's 23 devices):

| System id | Chip | Today's devices |
|---|---|---|
| `power` | Power supply | mains, psu_pi, psu_csb1, psu_acc, estop |
| `track` | Track control | csb1, shield, track_main, track_prog, turnouts |
| `detection` | Train detection | bd20, detectors, rfid, ir |
| `delivery` | Delivery & ordering | lift, elevator, fridge, loadcell |
| `lights` | Lights | signals, power_leds (and the Pi temperature bar, the activity lights when added) |
| `computers` | Computers & links | pi, mega, pca |

| Area id | Focus | Today's devices |
|---|---|---|
| `enclosure` | Control enclosure | pi, csb1, shield, mega, pca, psu_*, estop (until the enclosure session says otherwise) |
| `table` | Test table | track_main, track_prog, turnouts, signals, bd20, detectors, rfid, ir, power_leds |
| `lift` / `elevator` / `fridge` | Track lift / Elevator / Fridge | lift / elevator / fridge, loadcell |
| `block:B1` … | Block B1 … | per block, from the layout's diagram (a detector, its rail feed) |

Unset means **Unassigned**: its own chip, never hidden. Cirkitt Designer owns the schema docs for these
fields (hardware/wiring/README.md, docs/cirkitt-designer.md section 4); the inventory's `kind` gives the
Kind chips. Equipment tags come from the Equipment Tags session's scheme (Cirkitt proposed a `tag` on
`[[place]]`; open: section 6).

### 3.1 The read-only pieces it uses (from Cirkitt Designer, 2026-12-12)

| Piece | Gives |
|---|---|
| `link_system.load_system()`, `live_health()`, `device_health()`, `link_health()` | devices and links (kind power / logic, positions, status, live keys) and their live health, for the Devices level |
| `cirkitt_model.load_wiring()`, `wiring.nets()`, `wiring.part_of(place)` | places, parts, pins, wires and nets, for the Every wire level |
| `cirkitt_scene.build_scene(wiring, stages)`, `hit()`, `place_details()`, `wire_details()`, `schedule_rows()` | pin-level geometry, clicks, detail lines and the wire schedule (no GTK) |
| `cirkitt_live.snapshot(wiring, state, now, fmt_age, flows=None)` (PR 93, not on main yet) | health per place and per wire (a Mark: health, text, facts, colour), read only; `flows=None` skips the solver |

The BMS view never imports `cirkitt_edit`, `cirkitt_editor_gui`, `cirkitt_test`, `cirkitt_test_gui`
(they write drafts, patches and audit lines) or `cirkitt_gui` (the developer tab). A test pins that.
At the Devices level it keeps its own layout (kitt-system.toml's x/y, zoomed to the focus); Cirkitt's
scene layout is used only at the Every wire level.

## 4. Safety and scope

- **View only.** No control in the view sends anything to a board or another program. It reads files and
  KITT LINK's tapped lines, like today's System and Wiring tabs. New modules join `VIEWER_MODULES`.
- **Visible to everyone**, as System and Wiring are today. Editing the model stays in Cirkitt Designer
  (developer mode).
- **The drawing is still a draft** until the wiring is checked against the layout: the "DRAFT WITH
  PLACEHOLDERS: do not wire from this" line stays.
- **KITT LINK is not a safety device**, and this view doesn't change that.

## 5. Build plan (small PRs, view only)

1. **This design** (doc + mock-up). No code.
2. **Grouping data**: `systems` and `area` in kitt-system.toml for today's devices, parsed by
   `link_system` / `cirkitt_model` (optional, checked against the id lists), with tests. With Cirkitt
   Designer. The equipment tag join, with Equipment Tags.
3. **`link_bms.py`**: the filters, focus (one step out), hidden-neighbour stubs, the selection's detail
   lines and the filtered wire schedule, as pure functions over the model (3.1), rendered to SVG by
   extending `link_system.render_svg`. No GTK; tested without a window.
4. **The new System tab** in KITT LINK: toolbar, drawing, detail panel, wire schedule, links in (2.5).
   **This PR removes the Wiring tab** (`--tab wiring` opens System). **Owner's approval needed before it
   merges** (major change). Snapshot pictures in the PR.
5. **Every wire** detail level: Cirkitt's pin-level places and wires, placed with `cirkitt_scene`'s
   geometry, coloured by `cirkitt_live.snapshot` (after PR 93 merges), filtered the same way.

Each PR that changes KITT LINK is reported to Mom, who decides the version.

## 6. Open questions

For the owner:
1. Remove the **Wiring** tab once the new System view lands (PR 4)? (Recommended: yes. The wire
   schedule and both layers move into System.)
2. The **Systems** and **Areas** lists in section 3: right names? Anything missing (e.g. the brewery,
   the beer train, the Pi temperature bar as its own system)?
3. Filtered-out items: **hide** them with grey stubs to hidden neighbours (proposed), or **dim** them in
   place?

For other sessions (asked 2026-12-12, answers to be folded in):
4. **Equipment Tags**: which file holds the tags, the tag format, and which id it joins on
   (kitt-system device, Cirkitt place, inventory item).
5. ~~Cirkitt Designer~~: answered 2026-12-12. The fields go on `[[devices]]` with top-level lists, and
   places inherit (section 3). Reuse `cirkitt_live.snapshot` for the wiring level (3.1).
6. **Central Control Enclosure** and **Track Lift / Fridge**: which devices sit in their areas.
