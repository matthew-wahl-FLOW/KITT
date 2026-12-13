# KITT LINK: one BMS-style System view (design)

Status: **built**: the model (`link_bms.py`, steps 2-3) and the System tab (step 4); "Every wire" (step 5) is next. This
doc replaces KITT LINK's **System** and **Wiring (draft)** tabs with one view. **Removing a tab is a major
change** (owner, 2026-12-12: "flag major changes (e.g. removing a tab from kitt-link, etc.)"); the owner
approved removing Wiring when the new System view lands (2026-12-12).
Mock-up: [kitt-link-bms-mockup.svg](kitt-link-bms-mockup.svg) (whole layout, Systems: Delivery & ordering,
the fridge selected; real data from main).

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
| **Systems** | chips, any number: Track control · Delivery & ordering · Sensors · Lights · Power · Controllers · Unassigned | shows only items in the chosen systems, plus what they connect to one step out (drawn as "one step out": the Mega for the delivery sensors). Several chips = items in any of them. All on = everything |
| **Kind** | chips: Boards · Sensors · Lights · Actuators · Power · Track (and Wiring parts at the Every wire level) | the "all lights" kind of filter, from the units' inventory kinds, else the device's own `kind`. Kinds don't pull in neighbours |
| **Focus** | an area list (the inventory's areas): Whole layout · Enclosure (ENC-01) · Hut (HUT-01) · Lift (LIFT-01) · Elevator (ELEV-01) · Fridge (COLD-01) · Beer Ordering Station (BOS-01) · Blocks B1 … B6 · Turnouts T1 … T4 · a train | zooms to that area's items and what they connect to one step out (a supply, the Mega). Breadcrumb "Whole layout › Fridge" and **Show all** (or Esc) |
| **Find** | a text box | an equipment tag, a name or an id. Picks and centres it |
| **Status** | chips: Fault · Stale · No report · Placeholder · OK | shows only items in those live states, e.g. "everything that is a placeholder" |

Filters combine (AND across controls, OR within one row of chips). The toolbar line under it says what
is shown: "Showing 6 of 23 devices, 4 of 27 links · Focus: Fridge · Layer: Both".

**Hidden neighbours are never silently cut.** When a chosen item connects to something filtered out, the
line ends in a short stub with the other end's name in grey ("→ Arduino Mega (hidden)"), one label per
hidden device. Clicking the stub shows that item. A neighbour drawn one step out doesn't sprout stubs of
its own (the Mega would show ten); it says how many of its links are hidden ("one step out · 10 more
hidden"); so does a placeholder kept in view ("PLACEHOLDER · 1 more hidden").

### 2.2 Every component is clickable

Click a device, a place (pin-level part), a wire or a link. The panel at the right shows:

- **Name, equipment tag, kind, system, area** (from the inventory items: section 3).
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
Status chips leave them out, so "what is not known yet" is never hidden by accident: one that doesn't
match is shown as it is ("N placeholders kept" in the summary line) but adds no neighbours or stubs of its
own. While the equipment tags are not on main, every device is Unassigned, so the Systems chips and Focus
can't narrow anything; the summary line says so instead of a bare "Nothing matches".

### 2.5 What links into it

- "Where this sensor is used" → **Go to Wiring** becomes **Go to System**: focus on the device, both layers.
- The Monitor tab's sensor popover, the Sensors tab details and the Firmware check rows get **Show in
  System**.
- `--tab wiring` keeps working and opens System (`link_admin.TAB_ALIASES`), with no filter set.

## 3. Data: one model, grouping and tags on the inventory

The view reads only what exists: `cirkitt_model` (kitt-system.toml + included wiring files + parts),
`inventory.toml`, and KITT LINK's live state. **System, area and equipment tag have one home: each
inventory item** (one physical unit), as the Equipment Tags session proposes (draft: docs/equipment-tags.md
on its branch; prefixes wait for the owner). kitt-system.toml gets no new fields. Reasons: the inventory
is per unit, so it can say that B3's detector sits in B3 and B5's in B5, which one `detectors` device
cannot; and the tag, stage and pins already sit there.

```toml
# hardware/wiring/inventory.toml (proposed by Equipment Tags; not on main yet)
[[items]]
id = "fridge_door"
device = "fridge"
tag = "..."                     # the Equipment Tags scheme
system = "delivery"             # track-control, delivery, sensors, lights, power, controllers
area = "COLD-01"                # B1..B6, T1..T4, COLD-01, LIFT-01, ELEV-01, BOS-01, ENC-01, HUT-01, or a train tag
```

How the view joins them, through Equipment Tags' read-only lookup `services/pi_services/kitt_tags.py`
(not on main yet: it lands with the tag registry, after the tag standard PR 103)
(`tag_rows()`: one dict per tag with tag, item, title, kind, system, area, place, device, parent, retired;
`areas()`: area id → title; `check()`), never by parsing the tag text or the TOML layout:
- a **Cirkitt place** → the inventory item whose `place` is that id → its tag, system and area;
- a **kitt-system device** → every inventory item with that `device` (one device can be several units:
  `power_leds` is three lights). At the Devices level the device box is in **every** system and area its
  units are in. Focused on one area, it is drawn with "1 of 5 units here (det_b3)";
- a **train** → its `kind = "train"` item (Equipment Tags: BEER-01 = 6313, BEER-02 = CEFX 3176);
- a **cable** → the `cable` field on Cirkitt's `[[wires]]` (`cable = "CBL-001"`, shared by every conductor
  in one cable).
- a **place with no inventory item** (a resistor, a connector) → its `of` device's item; a **wire** has no
  area of its own and is in the areas of its two ends' items (Cirkitt Designer, 2026-12-12). It uses the
  same place → item join as `cirkitt_inventory.stage_by_place`. Two items naming one place is a Cirkitt
  ERROR, so the join takes one item per place.

Chips use those values: **Systems** = Track control · Delivery & ordering · Sensors · Lights · Power ·
Controllers · Unassigned; **Focus** areas show the registry's `[[areas]]` title with the id ("Fridge (COLD-01)",
"Beer Ordering Station (BOS-01)": the manual RFID scanner people order with, not a loco reader).
Today 20 of kitt-system.toml's 23 devices have inventory items; `mains`, `track_main` and `track_prog`
have none, so they are **Unassigned** (their own chip, never hidden) until items are added. Equipment Tags
proposes items for them (mains AC-01, track_prog PROG-01, track_main by block B1 … B6), owner to approve. The
inventory's `kind` gives the Kind chips.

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
2. **Grouping data** (built with step 3, `link_bms.join`): comes from Equipment Tags' registry PR (tag, system, area on inventory items; after
   the tag standard, PR 103). This view's PR adds only the join (device / place / train / cable → items) on
   `kitt_tags.tag_rows()` and `areas()`, with tests.
3. **`link_bms.py`** (built; no tab uses it yet): the filters, focus (one step out), hidden-neighbour stubs, the selection's detail
   lines and the filtered wire schedule, as pure functions over the model (3.1), rendered to SVG by
   extending `link_system.render_svg`. No GTK; tested without a window.
4. **The new System tab** (built) in KITT LINK: toolbar, drawing, detail panel, wire schedule, links in (2.5).
   It removes the Wiring tab (`--tab wiring` opens System), approved by the owner (2026-12-12). "Go to System"
   and "Focus here" always show both layers (`link_bms.jump`). Wire numbers, the live dotted lines and a key
   are drawn as on the old tabs. Every module KITT LINK imports is checked view-only (`ViewerImportTests`).
5. **Every wire** detail level: Cirkitt's pin-level places and wires, placed with `cirkitt_scene`'s
   geometry, coloured by `cirkitt_live.snapshot` (after PR 93 merges), filtered the same way.

Each PR that changes KITT LINK is reported to Mom, who decides the version.

## 6. Open questions

For the owner:
1. ~~Remove the Wiring tab~~: **owner, 2026-12-12: "Yes, remove Wiring when System lands"** (build step 4).
2. The **Systems** and **Areas** lists in section 3 (shared with Equipment Tags): right names? Anything
   missing (e.g. the test table as an area)?
3. Filtered-out items: **hide** them with grey stubs to hidden neighbours (proposed), or **dim** them in
   place?

For other sessions (asked 2026-12-12, answers to be folded in):
4. ~~Equipment Tags~~: answered 2026-12-12. Tag, system and area go on inventory items, read through
   `kitt_tags` (section 3). The registry PR waits for the owner's approval of the tag standard (draft PR 103).
5. ~~Cirkitt Designer~~: answered 2026-12-12: the read-only pieces (3.1); reuse `cirkitt_live.snapshot` for
   the wiring level. (The `systems` / `area` fields on `[[devices]]` first agreed with Cirkitt are dropped:
   the inventory holds them.)
6. Which units sit in which area (enclosure, hut, lift, fridge …) is set on the inventory items by
   Equipment Tags with those sessions, not by this view.
