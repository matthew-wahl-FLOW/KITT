# Cirkitt Designer: design for review

**Status: design only, 2026-12-11. Nothing here is built.** No code is written until the owner
approves this design. The decisions the owner still has to make are listed at the end
([Decisions for the owner](#9-decisions-for-the-owner)), each with a recommendation.

Cirkitt Designer is a planned **developer-mode tab in KITT LINK**: a circuit diagram and wiring
IDE that maps every wire in KITT, checks it, helps build it, proves the build matches the design,
and then shows the real layout's readings on the same drawing. It is for troubleshooting both the
4' x 8' test track and the full-size layout.

It has five panels:

| Panel | What it does | Touches hardware? |
|---|---|---|
| **Design** | Draw and edit the wiring: parts, pins, wires with colour, gauge and length | No |
| **Simulate** | Load, voltage-drop, gauge, resistor, LED, fuse and PSU checks; Falstad-style animated current and a virtual oscilloscope; DCC track waveform | No |
| **Build** | Wire list, cut list, labels, BOM, netlist; later KiCad export | No |
| **Test** | Commissioning checklists that prove each real wire and sensor matches the design | Reads only. Any step that would *command* hardware needs its own owner approval (none planned) |
| **LIVE** | The design coloured by real readings from the track and boards | Reads only, exactly as KITT LINK does today |

How developer mode is entered, and what it may do, is set in `docs/permission-modes.md` (PR 55).
In short: type `dev` in the KITT LINK Console, then the Pi password, checked as for admin mode
(PAM `sudo` and the Pi's `sudo` group; KITT stores nothing). This document does not redesign the
permission model. Section 7 maps each panel to that design's rows X10–X12.

Contents:
1. [What the owner asked for](#1-what-the-owner-asked-for)
2. [Research: the reference tools](#2-research-the-reference-tools)
3. [What KITT has today, and how Cirkitt builds on it](#3-what-kitt-has-today-and-how-cirkitt-builds-on-it)
4. [The data model](#4-the-data-model)
5. [The five panels](#5-the-five-panels)
6. [Architecture: simulation, drawing, performance](#6-architecture-simulation-drawing-performance)
7. [Safety boundaries and who sees what](#7-safety-boundaries-and-who-sees-what)
8. [Phased plan in small PRs](#8-phased-plan-in-small-prs)
9. [Decisions for the owner](#9-decisions-for-the-owner)

---

## 1. What the owner asked for

From the owner, 2026-12-11 (lightly cleaned up):

> Developer mode should have a circuit diagram/builder IDE for fully mapping out the wiring of
> KITT, as a tab named "Cirkitt Designer". Look at LTspice, Logisim-evolution, Cirkit Designer,
> KiCad's schematic editor, KiCad PCB design (to be developed later, but allow for it in the code),
> and Falstad. Falstad's visualisation is important, especially its virtual oscilloscope. It should
> have wire colours and gauges, do load calculations, and advise whether wire gauges, resistors and
> so on are appropriate. It should have Design, Simulate, Build, Test and LIVE panels, with LIVE
> showing real feedback from the track. It will be used to help troubleshoot the test layout and the
> full-size layout.

Ground rules this design keeps (CLAUDE.md, `docs/SAFETY.md`, owner decisions in the shared memory):

- **One source of truth.** Cirkitt extends `hardware/wiring/kitt-system.toml`; it does not start a
  second wiring model.
- **KITT LINK never writes to a board or a serial port.** Cirkitt lives in the viewer process and
  obeys the viewer import ban: the same static safety tests as `VIEWER_MODULES` run over every
  Cirkitt module (`CirkittStaticSafetyTests` in `tests/unit/test_cirkitt_checks.py`).
- **Standard library only** for services, GTK3 via `gi` (and pycairo, already used by GTK) in GUI
  code. Any extra package is proposed to the owner, never installed.
- **No code copied** from GPL or proprietary tools. Ideas, published standards and documented file
  formats are fine; calling an external program is possible but not needed by this design.
- **Never guess.** A placeholder or unknown value is shown as unknown, never filled in with a
  plausible number. A check that lacks the facts it needs says "cannot check: gauge not recorded",
  not "OK".

---

## 2. Research: the reference tools

Researched 2026-12-11 from each project's own site, repository, licence file and docs (links
below). Facts the research could not confirm from a primary source are marked *unconfirmed*.

### 2.1 Summary

| Tool | Best idea for KITT | Licence | Reuse in KITT |
|---|---|---|---|
| **Falstad** (CircuitJS) | Animated current dots, voltage-coloured wires, the scope dock | GPL v2 | Ideas only. Optional "export to Falstad" text file. No code |
| **Logisim-evolution** | Logic-state wire colours, sub-circuits you can open while running, chronogram | GPL v3 | Ideas only. No code |
| **LTspice** | Probe-to-plot, `.meas`-style readouts, parameter sweeps | Proprietary freeware | Nothing: no Linux or Pi build |
| **ngspice** | A real SPICE engine, scriptable | Modified BSD core (some parts LGPL/MPL/GPL) | Could be called as a separate program later (owner installs `ngspice`). Not needed by this plan |
| **Cirkit Designer** | Real-looking boards with pin labels on hover, wire colour picker by net role | Proprietary SaaS; terms forbid copying its parts and images | Ideas only. No files, no images |
| **KiCad schematic** | Pin electrical types → ERC; net labels; hierarchical sheets; stable reference designators | GPL v3+; libraries CC-BY-SA 4.0 with a design exception | Write a KiCad netlist from our model (a documented file format). `kicad-cli` only if the owner installs KiCad |
| **KiCad PCB** | Netlist → PCB flow; IPC-2221 trace width calculator; DRC | GPL v3+ | Later: export the netlist into Pcbnew. Model carries what that needs now (4.4) |

No code from any of these goes into KITT. Calling an external program would be a separate process
with no linking, so its licence would not reach KITT's code; but no phase in this plan needs one.

### 2.2 Falstad Circuit Simulator (CircuitJS1)

Sources: <https://github.com/pfalstad/circuitjs1> (README, COPYING.txt, INTERNALS.md),
<https://www.falstad.com/circuit/directions.html>. Licence **GPL v2** (COPYING.txt). Originally a
Java applet by Paul Falstad, then GWT, now TypeScript.

**Does well.** It makes current visible. Dots move along every wire at a speed proportional to the
current, scaled by an exponential "current speed" slider, so milliamps and amps can both be seen;
when a dot would jump too far in one frame it draws a solid line instead, so fast currents never
alias into backward-looking motion. Wires are shaded from red (negative) through grey (0 V) to green
(positive) over a voltage range the user sets, with a gradient along each wire between its two end
voltages. A power mode colours parts by whether they consume or supply power.

**The scope.** Scope panels sit along the bottom. Any element's menu has "View in Scope". Each scope
holds several plots (voltage green, current yellow, power and more), with a time scale, auto or
manual "max scale", readouts for peak, peak-to-peak, RMS, average, frequency and duty cycle, an
FFT, V-vs-I and X–Y plots, triggers and cursor cross-hairs. "Stack All" and "Combine All" arrange
the panels.

**How it simulates.** Modified nodal analysis with "stamps" per element (from the Pillage/Rohrer
textbook); connected wires merged into one node first; a purely linear circuit is factorised once
and only the right-hand side changes each step; capacitors and inductors become companion models;
diodes and transistors are re-linearised and re-solved until they converge, halving the timestep if
they don't.

**KITT borrows:** the dot animation (phase per wire, exponential slider, solid-line cap), voltage
colouring with a range per net kind (0–16 V for track, 0–5 V for logic), the scope dock with its
readouts, Stack/Combine and X–Y. The solver approach is textbook MNA, which KITT writes itself.

**Reuse:** running Falstad itself is possible as a separate offline web app in Chromium (it needs
Node to build), but embedding it in GTK3 would need WebKit2GTK, which is not installed, and it would
not know KITT's parts or readings. *Not recommended.* Writing Falstad's circuit text format, so a
selected sub-circuit can be opened in Falstad for comparison, is cheap and clean (later, optional).

### 2.3 Logisim-evolution

Source: <https://github.com/logisim-evolution/logisim-evolution> (README, LICENSE.md, built-in
guide). Licence **GPL v3**. Java 21; release 5.1.0, 2026-11-26.

**Does well.** Digital logic you can poke while it runs. Wires are coloured by state: bright green
1, dark green 0, blue floating (nothing drives it), red conflict (two outputs fight), orange width
mismatch, grey unconnected. Sub-circuits are defined once, used many times, drawn as a box with
pins, and you can open a running instance to see inside. The chronogram shows chosen signals on a
shared time axis with a cursor and text export. It also runs headless for test vectors.

**KITT borrows:** logic colouring for sensor and signal wires (a BD20 output with no pull-up shows
*blue floating*; two outputs on one wire *red*); board sub-circuits (the Mega, a detector card, a
signal driver as a box you can open); a chronogram for sensor events in LIVE (occupancy, RFID tags,
power state on one time axis); a "poke" that highlights a whole net and its value.

**Reuse:** none needed. Its `.circ` files are plain XML, and the jar can run headless as a separate
program, but KITT's logic is simple enough that its own colouring covers it.

### 2.4 LTspice

Sources: <https://www.analog.com/en/resources/design-tools-and-calculators/ltspice-simulator.html>
(page timed out; versions from search snippets, *unconfirmed*), <https://en.wikipedia.org/wiki/LTspice>.
Licence **proprietary freeware**. Windows x64/ARM64 and macOS only; no Linux build.

**Does well.** Schematic, a fast SPICE engine and a waveform viewer in one tool, with thousands of
vendor part models. Click a node to plot it; `.meas` directives print numbers (peak, RMS, drop);
`.step` sweeps a value; simulation settings are text on the schematic. (*The feature list is from
experience, not a primary page.*)

**KITT borrows:** click-to-probe into the scope; measurement readouts with cursors (Δt, ΔV);
sweeps in Simulate scenarios ("feeder length 1 ft to 10 ft", "PSU 12 V to 16 V"), shown as a table.

**Reuse:** nothing. It would need Wine plus x86 emulation on the Pi, which is impractical.

### 2.5 ngspice

Sources: <https://ngspice.sourceforge.io/> (manual, shared-library page),
<https://sourceforge.net/p/ngspice/ngspice/ci/master/tree/COPYING>,
<https://packages.debian.org/search?keywords=ngspice>. Licence: core **Modified BSD**; some parts
LGPL v2, MPL 2.0 or GPL v2+. Debian packages for arm64: trixie `ngspice` 44.2 (this Pi runs trixie;
not installed).

**Does well.** The open SPICE engine: DC, AC, transient analysis with real device models. It runs in
batch mode (`ngspice -b deck.cir`, writing columns of numbers with `wrdata`), or as a shared library
(`libngspice`) that Python could call through `ctypes` (stdlib), *unconfirmed but low risk*.

**Fit for KITT.** A DCC track waveform is routine work for it (a pulse source with 58 µs
half-bits, wire resistance and inductance, a loco load). But KITT's circuits are small and mostly
resistive, and its own solver (6.2) covers them without a new package.

**Reuse:** the one external engine worth keeping in mind. If SPICE-model accuracy is ever needed,
the plan is batch mode through `subprocess` (simplest, and a crash cannot take KITT LINK down), and
only after the owner installs `ngspice` (9.8).

### 2.6 Cirkit Designer

Sources: <https://www.cirkitdesigner.com>, <https://www.cirkitdesigner.com/terms-of-use.html>,
<https://snapcraft.io/cirkit-designer>. Licence **proprietary**, free to start with a paid tier.
The terms forbid reverse engineering, scraping and large-scale copying of content, including part
images and designs. Mainly a web app; an older desktop Snap (2024) exists, arm64 support
*unconfirmed*. Project file format: not published (*unconfirmed*). BOM export *unconfirmed*.

**Does well.** Makes wiring approachable: drag real-looking Arduino boards, sensors and modules onto
a canvas or breadboard, wire them pin to pin, and switch to a "net view" that hides the breadboard.
Pin labels appear on hover. Some parts can be simulated with the Arduino code running. Custom parts
are defined by a pin table.

**KITT borrows (ideas only):** the Board view (5.1): a drawn outline of the Mega's headers, the
CSB1's terminals, a terminal strip, with pin labels on hover; wire colour defaults by net role (DCC
track, 5 V, GND, signal); a part defined by its pin table; a "can simulate" marker in the parts
library. KITT draws its own board outlines; it must not use Cirkit Designer's images or library.

### 2.7 KiCad schematic editor (Eeschema)

Sources: <https://www.kicad.org/about/licenses/>, <https://www.kicad.org/libraries/license/>,
<https://dev-docs.kicad.org/en/file-formats/sexpr-schematic/>,
<https://docs.kicad.org/9.0/en/cli/cli.html>. Licence **GPL v3 or later**; symbol and footprint
libraries **CC-BY-SA 4.0** with an exception that frees designs made with them. Debian trixie has
KiCad 9.0 for arm64 (not installed).

**Does well.** Professional schematics: large symbol libraries, hierarchical sheets, net labels so
wires need not cross the page, automatic reference designators, an electrical rules check (ERC)
driven by each pin's electrical type, and BOM and netlist export. `kicad-cli` does ERC, netlists,
BOM, PDF and SVG headless.

**KITT borrows:** pin electrical types and the ERC rules they allow; net labels; sheets per board or
area; reference designators that never change; fields for value, footprint, part number and supplier.

**Reuse:** **write a KiCad netlist** from KITT's model (S-expression or XML; small, stable, and
Pcbnew imports it). Writing a full `.kicad_sch` is possible but harder (symbol graphics must be
embedded, and the format moves between versions), so it comes later if wanted. `kicad-cli` only if
the owner installs KiCad, which is large.

### 2.8 KiCad PCB editor (Pcbnew)

Sources: <https://dev-docs.kicad.org/en/file-formats/sexpr-pcb/>,
<https://docs.kicad.org/9.0/en/pcb_calculator/pcb_calculator.html>. Licence **GPL v3 or later**.

**Does well.** Board layout from a netlist ("Update PCB from Schematic" matches footprints to symbols
by UUID, then reference), design rules check, Gerber and drill export, and a calculator whose track
width tool uses the IPC-2221 formula.

**KITT allows for it now** (4.4): v4 UUID and stable reference per part, a `Library:Footprint` slot,
pin numbers that match pad numbers, pin names and types, unique stable net names, optional net class
(track width, clearance), and free fields (MPN, supplier). When a board exists, its traces are just
wires with a width instead of a gauge, checked with IPC-2221:
`I = k · ΔT^0.44 · A^0.725` (I in A, ΔT in °C, A in mil²; k = 0.048 outer layers, 0.024 inner),
a conservative formula since superseded by IPC-2152.

### 2.9 Facts the checks will use

These come from the same research and are cited again in the code when it is written.

- **Copper wire** (solid, 20 °C): diameter `d = 0.127 × 92^((36 − AWG)/39)` mm. Resistance per
  metre: 14 AWG 8.29 mΩ, 16 13.2, 18 20.9, 20 33.3, 22 53.0, 24 84.2, 26 134, 28 213, 30 339.
  Resistance rises about 0.39% per °C. Ampacity: the 60 °C / 75 °C columns of the AWG table
  (NEC 310.15(B)(16) and *Reference Data for Engineers*), e.g. 22 AWG 3 / 7 A, 24 AWG 2.1 / 3.5 A,
  18 AWG 10 / 14 A; bundle derating 2 wires 94%, 3 89%, 4 83%, 5 76% (MIL-W-5088, *secondary
  source, unconfirmed*). <https://en.wikipedia.org/wiki/American_wire_gauge>
- **EX-CSB1** (dcc-ex.com product page and full guide): input 10–25 V (the product page says
  12–25 V) on a 5.5 × 2.1 mm jack; track voltage = supply voltage (HO: 14–16 V recommended); two
  outputs, A = MAIN and B = PROG by default, up to 5 A each; terminals take 16–28 AWG; DRV8874
  driver with hardware overcurrent detection; MAIN trips at about 5,000 mA, PROG at 250 mA. With a
  supply under 5 A the trip limit should be lowered to about 90% of the supply, or a short will not be
  detected. Trip time and retry: *unconfirmed* (in the firmware source).
  <https://dcc-ex.com/mkdocs-test/support/ex-csb1/ex-csb1-full-guide/>
- **NMRA S-9.1** (2026 draft) and **S-9.2**: "1" half-bit 58 µs (55–61 sent), "0" half-bit 100 µs
  (95–123 sent, stretched up to 9,900 µs); edges at least 2.5 V/µs; HO peak track voltage 8.5–22 V,
  15 V nominal; preamble at least 14 ones, then start bit, address, data, XOR error byte, end bit;
  idle packet `FF 00 FF`. RailCom cutout (S-9.3.2) does not affect the BD20.
  <https://www.nmra.org/sites/default/files/standards/sandrp/DCC/S/s-9.1_electrical_standards_for_digital_command_control.pdf>,
  <https://www.nmra.org/sites/default/files/s-92-2004-07.pdf>
- **NCE BD20** (manual rev 07/01/02): a current transformer, one rail's feeder through the hole;
  trips at 8 mA with one turn (4 mA two turns, down to 1.5 mA at five); open-collector output, active
  low, **no pull-up of its own** (spec'd with 10 kΩ to 5 V; the Mega's `INPUT_PULLUP`, which the
  `wip/power-lamp` sketch uses, should do); long blocks can false-trigger through rail capacitance,
  cured with a 500 Ω–10 kΩ desensitising resistor.
  <https://ncedcc.zendesk.com/hc/en-us/article_attachments/200554199>
- **Wiring for DCC** (Allan Gartner): HO bus 16–12 AWG, feeders 24–20 AWG kept short; a feeder every
  6 ft for code 83 rail; twist the bus about one turn per foot where there is block detection (more
  twists cause false occupancy); the quarter test must trip everywhere. Gartner's experiment with a 5 A
  booster: 22 AWG feeders marginal at 4 ft, failing at 6 ft, although Ohm's law alone says they should
  pass. So the predicted short check must keep a wide margin (9.5).
  <https://www.wiringfordcc.com/track_2.htm>, <https://www.wiringfordcc.com/trakwire.htm>

---

## 3. What KITT has today, and how Cirkitt builds on it

| Today | What it is | What Cirkitt does with it |
|---|---|---|
| `hardware/wiring/kitt-system.toml` | 23 devices and 27 links (power and logic), each `known` or `placeholder`, with positions for the drawings | **The model Cirkitt extends.** New optional fields and tables, same file family (section 4) |
| `services/pi_services/link_system.py` | Parses that file; draws the System page and the Power/Logic wiring drawings with a wire schedule; `live_health()` colours devices from what KITT LINK sees; `--write`/`--check` keep the SVGs in step | Its parser becomes the shared loader (moved into `cirkitt_model.py`, re-exported so nothing breaks). Its drawings stay; Cirkitt adds a pin-level layer underneath |
| KITT LINK System and Wiring tabs | View-only drawings of the same file; Wiring has a wire schedule table | Unchanged. Later they gain gauge, colour and check results, read-only, so normal mode benefits (section 7) |
| `services/pi_services/link_sensors.py` | `SensorBook` keeps the newest and previous reading of every sensor, from tapped lines only; `sensor_rows()` joins that with the system file | LIVE reads the same `SensorBook`/`MonitorState`. No new data source, no new port |
| `link_tap.py`, `link_usbmon.py`, `mega_feed` | The only ways KITT LINK hears the CSB1 and the Mega: the port owners' taps and read-only usbmon | Same, read-only. LIVE gets CSB1 track current (`<* TRACK A NORMAL … mA *>`), track alerts, power state, `<Q n>` sensors, and the Mega's `OCC`, `TAG` lines |
| Occupancy engine (`occupancy.py`, `link_occupancy.py`, layout `occupancy.toml`) | Which detector sits at which block, `commissioned` and `date` per detector | Test builds its sensor steps from it and writes the same `commissioned`/`date` fields. Cirkitt does not keep its own commissioning record for sensors |
| `docs/commissioning.md`, `python3 -m services.pi_services.occupancy --layout …` | The written sensor commissioning procedure and printed checklist | Test is the "admin wizard later" that page promises, plus wire and voltage checks |
| `docs/sensor-pins.md` | Design for one pin table (`hardware/wiring/pins.toml`) checked against firmware | Superseded: the pin table is the device inventory's `hardware/wiring/inventory.toml` (`kitt_inventory.py`, 4.5), which also checks pins against the sketch. Cirkitt checks its wires against those assignments (decision 9.2) |
| `hardware/bom/parts.csv` | Three commented-out rows | Replaced by a BOM generated from the design (Build) |
| `kitt/layouts/oval-4x8/diagram.toml`, `block_signals.toml`, `map.toml` | Track plan, blocks, gaps, signals, dispatch map | Track is referenced by block name, never redrawn. Cirkitt adds only the electrical facts: feeders, gapped rail, rail length per block |

### A gap Cirkitt would have caught already

`kitt-system.toml` says the track-power lamp is on Mega pins **22 (green) and 23 (red)** through
220 Ω. The track-power lamp sketch on the `wip/power-lamp` branch uses **33 green, 32 red and 31
yellow**. (`firmware/arduino/mega_io/` is not on `main` yet at all.) One of them is wrong, and today
nothing notices. The device inventory's checker now compares its pin table with the sketch
(`kitt_inventory.py`), and Cirkitt compares its wires with that pin table (`cirkitt_inventory.py`,
4.5), so this kind of gap is caught once the Mega is placed in the wiring.

### What the model is missing for load and gauge checks

None of the 27 links records a wire gauge, a length, a fuse, or a current. No power supply has a
rating. So the very first calculation run on today's file will mostly say "cannot check", and that
is the honest answer: the first PR adds the fields and the checks, and the report becomes the to-do
list of facts to measure on the layout.

---

## 4. The data model

### 4.1 One model, three levels of detail

```
System level   devices + links          (today: kitt-system.toml; System and Wiring tabs)
   └── Wiring level   parts + pins + wires + nets    (new: what Cirkitt draws and checks)
         └── Board level   footprints + tracks          (later: PCB, KiCad export)
```

A **link** stays the system-level summary ("CSB1 track A → main track"). A **wire** may say which
link it details (`link = "csb1 -> track_main"`); the link itself is not edited. A link without wires
is drawn as today and counted as "not detailed yet". The ERC flags wires that say they detail a link
but do not join its two devices, so the two levels cannot drift apart.

`status` says how sure the drawing is:

| status | Meaning | Drawn |
|---|---|---|
| `placeholder` | Not known yet | Grey, dashed, PLACEHOLDER (as today) |
| `known` | From KITT's firmware, BOM or notes; not checked on the layout | Solid (as today) |

How far each device has got is a separate axis, its **stage**, kept in the device inventory (4.5).

### 4.2 Files

Everything stays TOML under `hardware/`, read with `tomllib`. Big layouts are split by `include`,
so the full-size layout does not become one 5,000-line file:

```
hardware/wiring/kitt-system.toml        devices, links (as before) + include = [...]
hardware/wiring/test-track.toml         places and wires for the 4' x 8' oval (included)
hardware/wiring/full-layout/*.toml      later: one file per area or bus (included)
hardware/parts/*.toml                   the parts library (one file per part)
hardware/wiring/inventory.toml          the device inventory: stages and pin assignments (4.5),
                                        read by kitt_inventory.py; not included, loaded on its own
```

Writing TOML back: `tomllib` only reads, so the editor (step 8) has its own small writer for its own
schema, with stable ordering and the files' comments kept, so an exported change diffs cleanly. The
editor never writes these files: it keeps a draft on the Pi (`services/data/cirkitt/draft/`, outside
git) and exports a patch, which a person applies in a worktree for a pull request.

### 4.3 The schema as built (steps 1 and 2)

`schema_version` stays 1: every addition is optional, and files written before Cirkitt still load.

On **`kitt-system.toml`** (step 1, read by `link_system.py`, used by `cirkitt_checks`):

```toml
include = ["test-track.toml"]      # wiring files in the same folder

[[devices]]                        # existing fields unchanged; optional electrical facts:
supply_v = 12.0                    # a supply's output voltage
supply_a = 5.0                     # a supply's current rating
draw_a = 0.2                       # worst-case draw of the device itself (on a track: its trains)

[[links]]                          # existing fields unchanged; optional electrical facts:
net = "dcc"                        # dc | ac (mains: not checked) | dcc | logic
volts = 5.0                        # when no supply upstream records supply_v
awg = 14                           # 10-30
colour = "red/black"
length_m = 1.8                     # one way, metres (shown in feet and inches too)
bundle = 3                         # current-carrying wires in the bundle (derates the gauge)
current_a = 2.0                    # running current, when known or measured
fuse_a = 5.0
trip_a = 5.0                       # a booster output's short-circuit trip
resistor_ohm = 220.0               # with resistor_w, led_vf, led_if_a, pin_limit_a for LED checks
```

In an **included wiring file** (step 2, read by `cirkitt_model.py`, checked by `cirkitt_erc`):

```toml
schema_version = 1

[[place]]                          # one physical unit placed in the wiring
id = "bd20"                        # a kitt-system.toml device id, or a wiring-only item ...
part = "nce-bd20"                  # -> hardware/parts/nce-bd20.toml
ref = "U5"                         # stable reference designator, never reused
title = "..."                      # ... which then needs its own title
status = "known"                   # known | placeholder (how sure the drawing is)
pullups = ["D24"]                  # pins with a pull-up (INPUT_PULLUP or a fitted resistor)
notes = ["..."]

[[wires]]
id = "W003"                        # printed on the labels at both ends
from = "track_main:RAIL_2"         # place:PIN, pins come from the part
to = "bd20:SENSE_IN"
net = "TRACK_A_2"                  # nets are worked out from the wires; this names one
link = "track_main -> bd20"        # the system link this wire details (optional)
colour = "red"
awg = 22
length_m = 0.3
status = "placeholder"
notes = ["..."]
```

Not built yet, and still planned: `[[fuses]]` as their own entries (today `fuse_a` on a link),
`cable` ids for bundles (today a `bundle` count), per-view positions (`[views.schematic]`; today the
Design drawing places system devices where the System page has them), and `uuid` for KiCad export.
How far each device has got (its stage) and which board pin it uses are the inventory's (4.5), so
there is no `verified` status and no firmware table in these files.

A **part** (one file in `hardware/parts/`) carries what the checks need, and what PCB export will
need later:

```toml
id = "ex-csb1"
title = "DCC-EX EX-CSB1 command station"
datasheet = "https://dcc-ex.com/…"
# bridges = [["SENSE_IN", "SENSE_OUT"]]  # top level, before any [table]: pins that are one conductor
#                                        # inside the part (see hardware/parts/nce-bd20.toml)
[ratings]
v_in = [10.0, 25.0]                # allowed input range, from dcc-ex.com (cited)
wire_awg = [16, 28]                # what the track terminals accept
[[pins]]
name = "TRACK_A_1"                 # what wires use: csb1:TRACK_A_1
number = "TRACK_A-1"               # the physical pin, as KiCad would number it
type = "power_out"                 # KiCad ERC types: input | output | bidirectional | tri_state |
                                   # passive | power_in | power_out | open_collector | open_emitter |
                                   # no_connect (rails and ground pins are passive)
i_max_a = 5.0
[footprint]                        # later, for PCB: a KiCad footprint name; empty for now
kicad = ""
```

Starting library (each with its datasheet cited; values not yet confirmed are marked unknown, never
guessed): EX-CSB1, EX-MotorShield8874, Arduino Mega 2560, Raspberry Pi 5, NCE BD20, Grove 125 kHz
RFID, PCA9685 board, SG90-class servo, generic PSU (V, A), terminal block, barrier strip, fuse and
fuse holder, resistor (value, watts), LED (colour, Vf, If), IR emitter/receiver pair, track section
(rail code and metal, length), feeder, insulated rail joiner, push button, e-stop switch.

**Not in the library:** JMRI and the EX-WebThrottle. Both are being removed from KITT (owner,
2026-12-11). The only part of JMRI that stays is the DecoderPro install on the Pi for programming
decoders; if it appears at all, it is a note on the programming track ("programmed with
DecoderPro"), not a device with wires or live readings.

### 4.4 Allowing for PCB later

The PCB editor itself is a later project. What the model must carry **now** so a later export to
KiCad is easy, rather than a rewrite:

- **Stable reference designators** (`ref`) on every placed part, never reused: *built*. **UUIDs**:
  *still planned*.
- **Pin numbers** that are the physical pin numbers, separate from pin names: *built* (parts files).
- **Pin electrical types** using KiCad's set (so ERC rules carry over): *built*.
- A `[footprint]` slot on every part (empty for now): *built*.
- **Named nets** as things in the model of their own: *still planned*; today a net is worked out from
  the wires and named by them.
- A `kind = "pcb_trace"` for wires, with `width_mm` and `layer` instead of `awg`, so the same load
  checks run on traces (IPC-2221 formula) when a board exists: *still planned*.
- Positions per view (`[views.*]`), so a later `[views.pcb]` is just another view: *still planned*.

### 4.4.1 KiCad netlist export: what Build carries, what is missing (design, 2026-12-12)

**Status: design only.** No part has a KiCad footprint yet (every `[footprint] kicad` is empty), so
no KiCad file is written. This records what a later PCB step needs and what is already there.

**What Build's netlist carries today** (`netlist.txt`, `cirkitt_build.netlist`): every net by name
(from its wires, or `N?<first pin>` when no wire names it), and on it every pin as
`<ref>.<pin name>(<pin number>)`. The parts library gives each pin a number, a name and a KiCad
electrical type. That is most of a KiCad netlist.

**What KiCad's netlist (S-expression, version "E", what Pcbnew imports) needs**, per
<https://dev-docs.kicad.org/en/file-formats/sexpr-intro/> and KiCad's own exports:

| KiCad netlist | Cirkitt today | Gap |
|---|---|---|
| `(comp (ref "U1") ...)` | `ref` on every place: built | none |
| `(value "...")` | the part title; a resistor's `ohms` (#89) | resistor values are still unknown |
| `(footprint "Lib:Name")` | `[footprint] kicad` slot on every part | **empty for every part** |
| `(libsource (lib) (part))` | the part id | none (a `kitt` library name) |
| `(tstamp "uuid")` | none | **a stable UUID per place** (planned in 4.3) |
| `(net (code) (name) (node (ref) (pin) (pintype)))` | nets, names, pin numbers and types | unnamed nets get `N?` names; give them real names first |
| pad numbers = footprint pad numbers | pin `number` | the Mega's pins are numbered by Arduino name (`D24`), not header position |

**KITT's wiring is not one circuit board.** The EX-CSB1, the Mega, the Pi and the BD20 are bought
modules joined by wires; a PCB would be one *carrier* board, for example a Mega breakout or shield
holding the temperature bar's LEDs and resistors and the detector inputs. So the exporter will:

1. take the places on one board: a new optional place field `board = "<name>"`;
2. turn every wire that leaves that board into a pin of a connector part (a screw terminal or a
   header) placed on it, so the off-board modules appear only as connectors;
3. write KiCad's netlist for that board, refusing (with the list) while any part on it has no
   footprint, any place no UUID, or any net only an `N?` name.

**Footprints are the owner's choice**, part by part, because they depend on what is bought: for
example the kit's LEDs (5 mm or 3 mm, through-hole), the resistors (1/4 W axial), the screw terminals
(pitch). Nothing is guessed: until a part's footprint is recorded, its board cannot be exported.

**Plan, each its own small PR, when a board is wanted:**

1. A stable UUID on every place: the editor adds one when it places a part; existing places get theirs
   in one recorded change.
2. `board` on places, and a connector part family (screw terminal, pin header) in the parts library.
3. Footprints recorded for the parts on the first board, with the owner's choices.
4. The exporter (`cirkitt_kicad.py`, standard library), tested by reading its output back. If the
   owner approves installing KiCad (`kicad-cli`, a large package), it can also be checked with
   `kicad-cli` (ERC, and a trial import).

Questions for the owner when a board is wanted: **which board first** (a Mega breakout carrying the
temperature bar and detector inputs is the obvious one); **through-hole or surface-mount**; and
**whether to install KiCad on the Pi** or use it on another computer.

### 4.5 Device stage and pin assignments (agreed with the device inventory, 2026-12-12)

The owner asked (2026-12-12) for a full list of every sensor, servo and board with how far each has
got, and for every Arduino pin to be assigned, working with Cirkitt as one model. The "KITT device
inventory, status and pin plan" session owns that part:

- `hardware/wiring/inventory.toml` (read by `kitt_inventory.py`): one item per physical device, with
  its **stage**: `planned` → `acquired` → `installed` (built, not tested) → `tested` (tested, not
  confirmed working) → `confirmed` (confirmed working), with the date and the evidence.
- Its `[[items.pins]]` rows are **the pin assignment table**: board pin, the device's own pin, role,
  pull-up, sketch and constant, and whether the assignment is in the firmware or only proposed.
  Changes to the Mega's pins are proposals to the Mega sketch's owner (`firmware/arduino/kitt_mega`).
- An item names Cirkitt's `[[place]]` when it has one; the place's part and system device are then
  not repeated in the item.

So each fact has one home: the wiring files hold parts, places and copper (wires); the inventory
holds stage and pin assignments; `occupancy.toml` keeps `commissioned` for the occupancy engine.
Cirkitt reads the inventory and checks that a wire landing on a board pin agrees with its
assignment. Every panel shows each device's stage (badge and shading in Design; "to buy" and "to
build" in Build; Test is where `installed` becomes `tested` and `confirmed`; LIVE shows `installed`
and later). A "Devices & pins" view in the Cirkitt tab shows the inventory and the free pins of each
board, to answer "do we need another Arduino?".

---

## 5. The five panels

All five share one layout: the drawing fills the panel; a side panel shows the selected item's
properties; a table below lists the same items (wires, checks, steps). Clicking in any one selects
in all three, like the Wiring tab's "Go to Wiring" highlight today. Colours and the D-DIN font
follow the rest of KITT LINK (owner decision 2026-12-11); only real terminals stay dark.

### 5.1 Design

**The editor.** A Cairo canvas showing parts as symbols with numbered pins. Two views of the same
model, switchable:

- **Schematic view**: tidy symbols, nets by name (KiCad-style net labels so long runs don't cross
  the page), hierarchical sheets for the full layout (one sheet per board or area; a sheet appears
  as a box on its parent, as in KiCad and Logisim).
- **Board view** (the Cirkit Designer idea): a drawn outline of the real board, e.g. the Mega's
  header rows with every pin label, so "which hole does this wire go in" is answered by looking.
  Hovering a pin shows its name, number, what is wired to it, and what the firmware uses it for.

**Wires.** Each wire has: colour (from a palette of the colours actually bought, plus stripe), AWG
gauge (drop-down 10–30), length, cable/bundle, net, label text, status. The canvas draws each wire
in its real insulation colour and with a line width that grows with the gauge, so a thin wire on a
fat bus stands out. Wire colour convention (`hardware/wiring/README.md`: red/black track power,
yellow/black accessories) is checked, as a warning only (9.5).

**Wire schedule.** The table under the canvas: number, from (device:pin), to, net, colour, AWG,
length, current, status, and the device's stage. It is editable in place and sortable; it is the same data
as the drawing.

**Editing** (developer mode only): place a part from the library; drag from pin to pin to make a
wire; set properties; undo/redo; delete with confirmation. **Electrical rules check (ERC)** runs as
you edit, KiCad-style: two outputs on one net, an input pin with nothing driving it, an open-collector
input with no pull-up (BD20 → Mega without `INPUT_PULLUP`), a power pin on the wrong net, a net with
one end only, a device pin used twice. Saving writes a draft, not the live file (9.1).

**Track.** The layout's own track plan (`diagram.toml`) is shown read-only as a strip; Cirkitt adds
feeders, which rail is gapped, BD20 sense loops, and rail length per block. It never redraws or
edits the track plan.

### 5.2 Simulate

Two levels, so useful answers come early and the hard part comes later.

**Level 1: checks (no solver).** Pure arithmetic over the model; each result is OK, WARN, FAIL or
CANNOT CHECK (with the missing fact named). Runs in milliseconds, re-runs on every edit.

| Check | How |
|---|---|
| Wire current | Sum of the loads downstream of the wire (the wiring is a tree per supply) |
| Wire gauge vs current | Compare with a conservative ampacity table for the gauge and bundle size (table and source chosen in 9.5) |
| Voltage drop | I × R, with R = copper Ω/m for the gauge × length × 2 (out and back). Warn and fail thresholds per net kind (9.5) |
| PSU budget | Sum of worst-case loads on each supply vs its rating (and 80% continuous) |
| PSU vs booster trip | A CSB1 supply rated below the trip current (about 5 A) means a short may never trip it: warn unless the trip limit was lowered to about 90% of the supply (DCC-EX guidance) |
| Fuse coordination | Each fuse below the smallest wire it protects can carry; above the normal load |
| Short-circuit "quarter test", predicted | Loop resistance from booster to the farthest point of each block; predicted short current must be at least twice the CSB1's trip current, or a short at that spot may not trip it. Cross-checked against Gartner's measured feeder limits (2.9), because Ohm's law alone is optimistic |
| Resistor | Power I²R vs rating, derated to 50% |
| LED | I = (V − Vf) / R vs the LED's If and the driving pin's limit |
| Board pin limits | Mega: per-pin and per-port current; Pi GPIO 3.3 V only; total 5 V draw from the Pi's USB ports |
| Logic levels | 5 V output into a 3.3 V-only input (Pi), open collector without pull-up (a BD20 output needs `INPUT_PULLUP` or 10 kΩ to 5 V) |
| Block detection | BD20 turns vs the booster size it allows; long blocks flagged for a desensitising resistor; bus twist rate noted where detection is used |
| Pin table and firmware | Wire's board pin = pin table = sketch constant (the 22/23 vs 31–33 gap above) |

Worked example on today's facts (track-power lamp, if the 220 Ω and 5 V figures are right): a red LED
with Vf ≈ 2.0 V draws (5 − 2.0) / 220 ≈ 13.6 mA. That is under the Mega's recommended 20 mA per pin;
the resistor dissipates about 41 mW, well inside a ¼ W part. Vf is not recorded, so today the
check would say "OK if Vf is 1.8–3.2 V" and ask for the LED's part number.

**Level 2: circuit simulation, Falstad-style.** A small circuit solver of KITT's own (section 6.2)
runs a selected part of the design: a supply, its wires, its loads. On the canvas:

- **Animated current**: dots move along each wire at a speed that grows with the current (log scale,
  so 5 mA and 3 A are both visible), in the direction of conventional current. A speed slider, and a
  pause.
- **Colour mode** (toggle): *as built* (real insulation colours) · *voltage* (Falstad: green for
  positive, red for negative, grey near 0 V, shading by level) · *current* (thickness and heat
  colour vs the gauge's rating: a wire near its limit glows amber, over it red) · *logic* (Logisim:
  bright green high, dark green low, blue floating, red conflict).
- **Virtual oscilloscope**: a strip of scope panels along the bottom, Falstad-style. Pick any wire or
  pin and "add to scope". Each panel plots voltage, current or power against time, several traces per
  panel, with time/div and volts/div, auto or manual scale, min/max readout, cursors with Δt and ΔV
  (the LTspice viewer idea), a trigger (rising edge, level), and X–Y mode. Panels can be stacked or
  combined.
- **DCC track waveform**: a DCC signal source generates real packets bit by bit to the NMRA timing
  (one half-bit 58 µs, zero half-bit ≥ 100 µs, preamble, address, data, error byte). The scope shows
  the square wave at the booster and at any point on the track, through the bus, feeder and rail
  resistance (and their inductance, roughly), with a loco modelled as a load. Practical uses: see the
  voltage at the far end of the layout under load; see that a dirty or long feeder lowers the
  amplitude; show why a far-away short may not trip. A packet decoder under the trace labels each
  packet ("speed 28 to loco 6313"). What it does **not** do: model a decoder's motor, RailCom, or
  real ringing exactly; those need measured values and are out of scope.

**Scenarios.** "All locos running", "one loco stalled", "short at the far end of B3", "servo stall",
"PSU at 80%": named sets of loads saved with the design, so the same check can be re-run after a
change.

### 5.3 Build

Everything here is generated from the design and written to files; nothing is typed twice.

- **Wire list** (CSV and printable PDF): one row per wire, sorted by area, then by cable.
- **Cut list**: total length per gauge and colour, plus a slack allowance, for shopping.
- **Labels**: a printable sheet with one label per wire end ("W012 · CSB1 A+ → BUS1-1"), sized for
  the labels the owner actually uses (9.6), and cable tags per cable.
- **BOM**: parts with quantity, part number, supplier, datasheet; replaces `hardware/bom/parts.csv`.
- **Netlist**: a plain text netlist of KITT's own; later a KiCad netlist and `.kicad_sch` export.
- **Build progress**: tick wires off as they are installed; this sets `status = "known"` on a
  placeholder wire, and a device's stage to `installed`. Only Test moves a stage past `installed`.
- **Drawings for the binder**: power and logic schematics, per-board views and the wire list as one
  PDF, through pycairo's PDF surface (no new package).

### 5.4 Test

Test proves the real layout matches the design. It is the admin wizard `docs/commissioning.md`
promises, extended from sensors to wires and voltages. Every step is generated from the design, so
a new wire gets a test step without anyone writing one.

Step kinds, all **passive**: a person does something, KITT watches or the person types a reading.

| Step | Person does | KITT checks |
|---|---|---|
| Sensor at its block (owner requirement) | Puts a loco or resistor wheelset on one block | Only that block's detector changes, within 2 s, at both ends and the middle (as `docs/commissioning.md`) |
| RFID reader | Passes a tagged loco over it | One `TAG` line, the right tag, from the right reader |
| Continuity | Power off. Meters the wire end to end | Typed value vs expected R from gauge × length; flags open or high |
| No short | Power off. Meters between nets that must not touch | Typed value must be open |
| Voltage | Power on (only where the step says, with the usual live-test rules). Meters a node | Typed value vs the simulated value at that node, ± tolerance |
| Rail resistance | Meters a known length of rail | Stores Ω/m for the rail; Simulate uses it from then on |
| Track current | Runs a known loco on the test track (via the existing lap process, not Cirkitt) | CSB1-reported mA vs the scenario's predicted current |
| Short trip ("quarter test") | Lays a coin across the rails at the step's point, with the e-stop rules for that layout | CSB1 reports the short and cuts that track within its trip time |

A passing step moves the device's stage from `installed` to `tested` in the device inventory, with
the date and the evidence (4.5); the owner's confirmation moves it to `confirmed`. For a detector it
also writes `commissioned`/`date` in the layout's `occupancy.toml`, which the occupancy engine reads;
a cross-check flags a detector whose two records disagree. Results and readings also go to
`services/data/cirkitt_tests.jsonl` on the Pi (not in git, like lap logs). A wiring change on a
tested or confirmed device takes it back to `installed`, as `docs/commissioning.md` already asks for
sensors.

**Commanded steps** (KITT itself switches something, e.g. lights a lamp, moves a servo, turns track
power on): **none are planned.** If one is ever wanted, it is a separate proposal with its own owner
approval, it never runs in the viewer process, and it goes through the port's owner (`mega_feed`,
or a lap-style process) with the same checklist/ON/GO gates the lap uses. The Test panel would only
start that process and watch, as the Test & routes tab does with the lap terminal today.

### 5.5 LIVE

The design drawn with real readings, **read only**, from the same sources KITT LINK already reads
(taps and usbmon). No new device is opened.

- Devices coloured by `live_health()` as on the System page.
- Track feeds coloured and annotated with the CSB1's reported current (mA) and alerts; the predicted
  current for the running scenario is shown beside it, so "measured 1.9 A, predicted 0.6 A" is
  obvious.
- Each detector's sense loop and logic wire shows OCCUPIED/CLEAR with the reading's age; a stale
  reading is greyed with its age, never shown as current.
- RFID: the last tag and its age on the reader.
- **LIVE scope**: the same scope panels, but plotting readings over time (seconds to hours): track
  current, occupancy, power state. Clearly labelled "reported readings, not an oscilloscope": the
  CSB1 and Mega report at most about once a second, so no waveform can be shown live. A real live
  DCC waveform would need extra hardware (a DCC sniffer or USB scope, 9.7).
- **Compare**: highlights where LIVE disagrees with the design (a detector that reports but is not
  in the design; a track current with no loco expected; a board that should be there and isn't).
- Replay: LIVE can run on a recorded `.jsonl` log (KITT LINK's `ReplaySource`) for troubleshooting
  after the fact.

LIVE is not a safety device, the same as KITT LINK (CLAUDE.md): it never decides that power is off.

LIVE shows no JMRI or EX-WebThrottle state: both are being removed from KITT. DecoderPro stays on
the Pi only as a decoder programming tool and has no place in LIVE.

---

## 6. Architecture: simulation, drawing, performance

### 6.1 Modules

All new modules go in `services/pi_services/`, are standard library only (the GUI one uses GTK3 and
pycairo), and are covered by `CirkittStaticSafetyTests` (`tests/unit/test_cirkitt_checks.py`): the
viewer's own static safety tests (`tests/unit/test_link_monitor.py`) run over every Cirkitt module, so
none of them can import a serial module or a command path, or open a device.

| Module | Job | GUI? |
|---|---|---|
| `cirkitt_wire.py` | Gauge tables: diameter, Ω/m, ampacity, bundle derating | No |
| `cirkitt_checks.py` | Link-level checks: gauge, voltage drop, short trip, fuses, LEDs, supplies | No |
| `cirkitt_model.py` | Parts library and wiring files: places, wires, nets (read only) | No |
| `cirkitt_erc.py` | Electrical rules check over the nets; wires against the links they detail | No |
| `cirkitt_inventory.py` | Cross-checks with the device inventory (`kitt_inventory.py`) and `occupancy.toml` | No |
| `cirkitt_wirechecks.py` | Per-wire gauge, voltage drop, terminal gauges, colour note | No |
| `cirkitt_scene.py` | Where the Design drawing puts boxes, pins and wires; hit-testing | No |
| `cirkitt_build.py` | Wire list, cut list, labels, BOM, netlist | No |
| `cirkitt_toml.py`, `cirkitt_edit.py` | TOML writer; the draft editor with undo, save, patch export | No |
| `cirkitt_mna.py` | The circuit solver (6.2) | No |
| `cirkitt_gui.py`, `cirkitt_editor_gui.py` | The tab, and the editor's toolbar and dialogs | Yes |

Still planned: `cirkitt_dcc.py` (DCC packets to a waveform, and the decoder under the scope trace),
`cirkitt_scope.py` (scope traces, triggers, cursors), `cirkitt_live.py` (LIVE readings onto the model)
and `cirkitt_test.py` (Test steps and results).

Each text-only module has a command line (`python3 -m services.pi_services.cirkitt_checks`) and unit
tests, as `link_system` does today. `link_monitor_gui.py` only gains one call that adds the tab when
the permission model allows it.

### 6.2 Simulation approach

**Level 1** is arithmetic (5.2): no solver, instant.

**Level 2** is KITT's own **modified nodal analysis (MNA)** solver, written from the textbook method
(not from Falstad's or any other GPL code): each element "stamps" its conductances and sources into a
matrix, and solving the matrix gives every node voltage and source current.

- Elements: resistor, voltage and current source, wire (a resistor from gauge × length), switch,
  fuse (a switch that opens above its rating for longer than its curve allows), diode and LED
  (Newton–Raphson iteration), capacitor and inductor (trapezoidal companion models), H-bridge as four
  switches driven by the DCC source, a loco as a current sink, a decoder/servo as a scenario load.
- **Speed.** KITT's circuits are small: tens of nodes for a board, low hundreds for the full layout's
  power tree. For linear circuits the matrix is factorised once and each timestep is only a
  back-substitution (n² operations, about 10,000 for 100 nodes). A sparse, tree-ordered matrix keeps
  it smaller still. In pure Python that is roughly 1–5 ms per step for 100 nodes.
- **DCC transients** need small timesteps (about 2 µs) over many packets, so they run on a reduced
  model: the booster, the path to the point being scoped, and the lumped rest of the load (10–20
  nodes), which is fast enough to fill the scope in well under a second.
- **Runs off the GUI thread**, in a separate worker process (`multiprocessing`, stdlib) fed the model
  and returning frames, so the window never freezes and the GIL is not shared with drawing.
- **ngspice** is not needed for any of the above. It stays a possible later extra for SPICE-model
  accuracy, proposed to the owner only if a real need appears (9.8).

### 6.3 Drawing in GTK3

The existing tabs draw SVG into an image (`PlanView`). Cirkitt needs interaction and animation, so
it uses a `Gtk.DrawingArea` with Cairo directly:

- A **static layer** (parts, wires, labels) is drawn once into an off-screen Cairo surface and
  re-drawn only when the design, zoom or colour mode changes.
- A **dynamic layer** (current dots, glowing wires, LIVE values) is drawn on top each frame.
- Animation at up to 30 frames per second, and only while the tab is visible and the simulation is
  running; LIVE redraws only when a reading changes (at most a few times a second).
- Zoom and pan with the mouse wheel and drag; hit-testing for pins and wires uses a simple spatial
  grid, so clicking stays instant with thousands of wire segments.
- The scope is its own `DrawingArea` per panel.
- SVG and PDF output (Build, and the existing drawings) use the same drawing code with a Cairo SVG
  or PDF surface, so what is printed is what is on screen.

### 6.4 Performance on the Pi 5

The Pi 5 (4 cores, 16 GB here) runs KITT's services and KITT LINK already. Budgets for Cirkitt:

| Item | Budget |
|---|---|
| Level 1 checks, full layout | under 50 ms, on every edit |
| Static layer redraw, full layout | under 100 ms, only on change |
| Animation frame (dots + overlay) | under 10 ms at 30 fps; drops to 15 fps by itself if slower |
| Simulation worker | one core at most, paused when the tab is hidden |
| Memory | scope buffers capped (e.g. 100,000 points per trace) |

If a budget is missed on the full layout, the fall-backs are: animate only the selected sheet, lower
the frame rate, and simulate only the selected net.

---

## 7. Safety boundaries and who sees what

| Panel | Reads | Writes | Hardware | Needs |
|---|---|---|---|---|
| Design, viewing | Model | Nothing | None | Developer mode (the tab); read-only view of gauges and colours could also appear in the existing Wiring tab for everyone (9.3) |
| Design, editing | Model | A draft of the model (9.1) | None | Developer mode |
| Simulate | Model | Saved scenarios (in the draft) | None | Developer mode; check *results* (warnings) could appear read-only in the Wiring/System tabs for everyone (9.3) |
| Build | Model | Export files the person chooses | None | Developer mode |
| Test, passive steps | Model, LIVE readings, typed readings | stage (`tested`, `confirmed`) in `inventory.toml`, `commissioned` in `occupancy.toml`, a results log | None: a person does the action | Developer mode. The live-test rules still apply to the person (test track: one person; full layout: two people and the e-stop) |
| Test, commanded steps | — | — | Would command hardware | **Not planned.** Each one a separate design, separate owner approval, a separate process through the port's owner, never the viewer |
| LIVE | Taps, usbmon, logs | Nothing | Reads only, as KITT LINK does today | Developer mode (the tab); could be admin or normal mode later (9.3) |

What never changes, in any mode:

- The viewer import ban holds for every Cirkitt module (`CirkittStaticSafetyTests`, the same tests as
  `VIEWER_MODULES`): no `serial`, no `dccex_serial` except its `parse_*` parsers, no dispatcher, no
  lap scheduler, no `send_command`.
- No serial port is opened. LIVE uses only what KITT LINK already reads.
- Simulate and Build results are advice. They never arm, unlock or allow anything in the
  dispatcher, the throttle or the occupancy engine.
- Only Test's passive steps can move a device to `tested` or `confirmed`, or mark a detector
  `commissioned`, and only after a person has done the step and KITT has seen the expected result.

Cirkitt needs three permissions, and no hardware permission at all. They are rows in
`docs/permission-modes.md` (PR 55), all at developer level, and the tab checks them through that
design's `kitt_modes.py` levels (its build step 3) rather than any check of its own:

| Row | Permission | Level | Cirkitt panels |
|---|---|---|---|
| X10 | See the Cirkitt Designer tab | Developer | All five |
| X11 | Edit the wiring model (`hardware/wiring/*.toml`, `hardware/parts/*.toml`), saved as a draft for a PR | Developer | Design (editing), Build (progress ticks), Simulate (saved scenarios) |
| X12 | Record passive commissioning results (a device's stage in `inventory.toml`; `commissioned` and date in `occupancy.toml`) | Developer, with a strict audit line: if the line cannot be written, the result is not recorded | Test |

**Decided by the owner, 2026-12-11 (D15 in `docs/permission-modes.md`):** recording commissioning
results is developer mode, with a strict audit line, because a commissioned detector is trusted to
say CLEAR, which lets automation use the block. X10 and X11 are developer mode too.

---

## 8. Phased plan in small PRs

Each PR is small, has unit tests, and leaves KITT working. Phases 1–2 have no GUI, so they do not
collide with the sessions restyling `link_monitor_gui.py`.

| # | PR | What it delivers | GUI? |
|---|---|---|---|
| 1 | **Gauge and load checks over today's file** | Optional `awg`, `colour`, `length_m`, `current_a`, `fuse_a` on links; ratings on supplies; `cirkitt_wire.py` tables; `cirkitt_checks.py` level 1 checks with CLI report. On today's file it mostly says "cannot check", which becomes the list of facts to measure | No |
| 2 | **Parts, pins, wires, nets** | `schema_version` stays 1 (every addition optional), `include`d wiring files, `hardware/parts/` with the first parts, pin-level `[[wires]]` for the test track, and the ERC. The pin table and firmware cross-check went to the device inventory (4.5) | No |
| 3 | **The tab, read-only** | Cirkitt Designer tab behind developer mode; Design canvas (view, zoom, select), wire schedule, Simulate check list | Yes |
| 4 | **Build outputs** | Wire list, cut list, labels, BOM, netlist, binder PDF | Small |
| 5 | **LIVE** | Overlay from `MonitorState`/`SensorBook`, compare, replay, LIVE scope of readings | Yes |
| 6 | **Solver and animation** | `cirkitt_mna.py` (DC and slow transients), animated dots, colour modes, scope panels | Yes |
| 7 | **DCC waveform** | `cirkitt_dcc.py`, reduced-model transients, packet decoder under the trace | Yes |
| 8 | **Editing** | Place, wire, edit, undo, ERC as you type, save to draft, export patch (9.1) | Yes |
| 9 | **Test, passive** | Steps generated from the design, typed readings, stage and `commissioned`, results log | Yes |
| 10+ | **Later** | KiCad netlist and `.kicad_sch` export; PCB view and traces; optional ngspice; any commanded test step, each approved separately | — |

The smallest useful first step is PR 1. It needs no decision except approval of this design.

### 8.1 Releasing a version (owner rules, 2026-12-12)

KITT LINK versions are numbered by era, `vERA.MAJOR`: era 1 the read-only Link Monitor, 2 the
multi-tab app, 3 operations and admin mode, 4 driving trains. Anything that newly lets KITT LINK or
its tools send commands starts a new era; a new tab, feature or visible layout change bumps the
second number; small fixes get no version.

Our Asian mom (the watcher session) decides every version number and makes the tag, the
`run-vX.Y` worktree and the desktop icon. Cirkitt sessions never make them. When a Cirkitt PR is
merged into GitHub `main`, the session that built it sends Mom the PR number and one line on what
changed.

For Cirkitt, that means:

- PRs that change KITT LINK's window (steps 3 to 9, and later GUI work such as the PCB view) are
  major changes within the current era.
- Text-only PRs (steps 1 and 2, text-only exports) are not KITT LINK releases on their own.
- A Test-panel step that ever commands hardware would start a **new era**, on top of needing its
  own owner approval (5.4, section 7). None is planned.

---

## 9. Decisions for the owner

Each question has a recommendation. Only 9.1 to 9.3 matter before PR 3; PR 1 needs only approval
of this design. Where commissioning results are recorded is already decided: developer mode (D15
in `docs/permission-modes.md`, 2026-12-11).

**9.1 Where do Design's edits go?** *Settled as built (the editor, owner-approved PR 79):*
KITT LINK runs from a clean worktree of merged code (`run-main`, or a versioned `run-vX.Y`, 8.1),
which must stay a clean copy of what was merged (CLAUDE.md). So Cirkitt keeps edits as a **draft on
the Pi** in `services/data/cirkitt/draft/` (gitignored); LIVE, System and Wiring keep showing the
committed model, and Build will not export from a draft. **Export patch** writes the change as a
`.patch` outside every git working tree (it offers `~/cirkitt-patches/`); a person applies it in a
worktree and opens a pull request like any other. Cirkitt never writes the repository's files,
commits or pushes.

**9.2 One pin table or two?** *Settled 2026-12-12 with the device inventory session (4.5):* one
pin table, the inventory's `hardware/wiring/inventory.toml`. It replaces `docs/sensor-pins.md`'s
`pins.toml`, and its checker applies the sensor-pins rules (reserved pins, duplicates, wrong type,
firmware must match). Cirkitt's wires are the copper and are checked against it.

**9.3 Who sees what?**
*Recommendation:* the **Cirkitt Designer tab is developer mode only**, all five panels. In
**normal mode**, the existing Wiring tab gains read-only gauge, colour and length columns and a
count of Simulate warnings, because it costs nothing and helps anyone troubleshooting. LIVE could
move to admin or normal mode later, once it has proved itself. (How developer mode is entered is
set in `docs/permission-modes.md`, PR 55.)

**9.4 Units.**
*Recommendation:* store metres; **show feet and inches first, metres in brackets**, since
model-railway wiring guidance and track lengths are mostly in feet. A setting can flip it.

**9.5 How strict are the gauge checks?**
*Recommendation:* warn, don't block. Wire current: **WARN above the 60 °C ampacity, FAIL above the 75 °C
ampacity** of the AWG table (2.9), derated for bundles. Voltage drop: **WARN above 3%** of the
supply on power nets, **FAIL above 5%**; on the DCC bus at the booster's full trip current, **WARN
above 0.5 V, FAIL above 1 V**. Short-circuit check: predicted short current must be **at least twice
the CSB1 trip current** at every point (Ohm's law alone is optimistic). Wire colours: keep
`hardware/wiring/README.md`'s convention (red/black track, yellow/black accessories) and only warn
on a mismatch.

**9.6 Labels.**
Which labels do you use (printer and label size), if any? *Recommendation:* start with a plain
A4/Letter sheet of cut-out labels, and add your label printer's size when you tell me what it is.

**9.7 Real waveform capture later?**
The CSB1 and Mega report about once a second, so LIVE cannot show a true DCC waveform.
*Recommendation:* **not now.** After PR 7, decide whether to add an opto-isolated DCC sniffer (read
only, decodes packets into a Mega input) or a small USB scope used through sigrok (an external
program). Either needs your approval as new hardware.

**9.8 External simulators.**
*Recommendation:* **none.** KITT's own solver covers the checks, the animation and the DCC
waveform. ngspice (BSD-licensed core, packaged for this Pi's Debian trixie) stays a possible extra you could approve later
if SPICE-model accuracy is ever needed. Falstad and Logisim-evolution are GPL; Cirkitt may offer
"export to Falstad" (a text file) but never bundles their code. No package install is needed for
any phase in section 8.

**9.9 Commanded test steps.**
*Recommendation:* **none** in this plan. Every Test step is passive: a person acts, KITT watches or
the person types a meter reading. If you ever want KITT itself to switch something during a test, it
comes as its own proposal for your approval.

**9.10 Go ahead with PR 1?**
*Recommendation:* yes: gauge and load checks over `kitt-system.toml`, text only, no GUI. The result
is a list of facts to measure on the test track (gauges, lengths, PSU ratings).
