# KITT Link Monitor

A permanent, read-only window on the Pi. Its Monitor tab is in quarters. The top-left quarter is
the layout's track plan (the same drawing as in the layout's README), recoloured live to show which
blocks were last reported occupied and which way each turnout is set, with the locomotives in a
panel at its side. The top-right quarter lists the blocks, turnouts and sensors. The bottom half
shows the serial traffic between the Pi and the EX-CSB1 command station (left pane), and on the
Mega side everything between the Pi, the Arduino Mega and the tag reader (right pane).

Related documents: [throttle-design.md](throttle-design.md) (the Throttle window, throttle debug,
HALT override), [commissioning.md](commissioning.md) (proving each sensor sits at its block),
[sensor-pins.md](sensor-pins.md) (design only: reassigning sensor pins from admin mode).

> **The Link Monitor is not a safety device.** It shows what was *last seen* on a link. That can
> be stale, incomplete or missing entirely. **Never use this screen to decide that track power is
> off** or that a train has stopped. Use the e-stop and look at the layout.

## Tabs (graphical window)

The graphical window (`--gui`) has eight tabs for everyone, two **admin tabs** (Users & totals,
Roster) shown only in **admin mode**, and the developer tab **Test & routes**, shown only in
**developer mode**, which includes admin mode (see "Admin mode" and "Developer mode" below). The
Cirkitt Designer tab, also a developer tab, is shown only with `--cirkitt-preview` for now (its page
is built only then). The number keys switch between the tabs that are shown: `1` is the first,
`0` the tenth and `-` the eleventh. `--tab NAME` opens on one (`monitor`, `sensors`, `system`,
`wiring`, `schedule`, `statistics`, `orders`, `console`); an admin or developer tab (`users`,
`roster`, `test`, `cirkitt`) is refused, because those modes are entered only on the Console tab.

No tab can send anything to a board. Two controls reach *other programs* (never the CSB1): the
Test & routes tab starts the supervised lap as its own program and can send it Ctrl-C, and the MUTE
button along the top saves the mute setting and asks a running lap to apply it. See "Test & routes
tab" and "MUTE button" below.

"Debug" means only the Throttle window's debug mode (`docs/throttle-design.md`). The tab that
was called Debug is now **Test & routes**.

| Tab | What it shows |
|---|---|
| **Monitor** | In quarters: the track plan top left (always a quarter of the tab, whatever the window size) with the locomotives in a panel at its side that folds away; BLOCKS & TURNOUTS and SENSORS top right; the two link panes across the bottom half. See "Monitor tab" below. |
| **Sensors** | Every sensor, grouped by type: track power and current, block detectors, RFID readers, turnout positions (one row each), IR sensors, the EX-RAIL sensors of the flashed sketch, the lift, elevator, fridge and load cell, and the board links. Click a group to open it (all start closed; **Expand all** / **Collapse all**). Each row shows the status, the reading now, the last report and the value before that. Select a row for its details, the board and pin it is wired to and what it serves. **Double-click** a sensor for "Where this sensor is used". Sensors that are planned but not wired are grey PLACEHOLDER rows. See "Where a sensor is used" below. |
| **System** | A BMS-style drawing of the whole system: power supplies, e-stop, Pi, CSB1, Mega, sensors, track and outputs, with power (red) and logic (blue) links. Each device is coloured by what KITT LINK sees now: green OK, amber stale or not visible, red fault, grey no report yet. Click a device for its live facts, notes and connections. |
| **Wiring (draft)** | The power and logic wiring drawings, with a wire number on each line and a wire schedule underneath (pins, voltage, wire colour). |
| **Schedule** | Every timed or automatic job and the train it drives: the timed lap test (run times, next run, last run, whether `lap_scheduler serve` is running and in which mode), the supervised lap (its log), the PROG track reader, the CSB1's own EX-RAIL routes and automations from the flashed sketch, and the beer delivery (PLACEHOLDER until it is built). Click a job to open its side panel with the written description (while it is open, the table hides When, Next and Last run, which the panel shows); **Show code** in it shows the job's EX-RAIL code, read-only. See "Schedule: a job's code" below. |
| **Statistics** | Total beers, total volume, delivery distance and deliveries, the weekly and all-time leaderboards (every saved user, 0 too), deliveries per train, and the test laps run. An **Order beer… (Orders tab)** button opens the Orders tab. |
| **Orders** | **Order beer** (a name box that completes saved names, 1 to 24 beers, Order), the fridge line, the big-order question when it applies, and the live beer queue: place, name, beers ordered, delivered and outstanding, state, train, and a **Cancel…** button per open order. See "Orders tab". |
| **Console** | A few KITT commands (`help`, `status`, `locos`, `users`, `order`, `stats`, `whoami`, `clear`). It is not a shell. Admin and developer mode are entered here. See "Console", "Admin mode" and "Developer mode". |

Admin tabs, shown only in admin mode, and the developer tab Test & routes, shown only in developer
mode (or while a lap runs):

| Tab | What it shows |
|---|---|
| **Test & routes** (developer mode) | Every route and automation under a descriptive name, the last route run, ★ quick-access pins; the supervised test lap in a terminal on the tab with a STOP LAP button; and a live readout of the CSB1 link, the Mega link and every sensor. |
| **Users & totals** | **Add user…** at the top (it asks for a category); every user with their category, this week's and all-time beers, and a **Show** filter by category; select a user, then **Edit <name>** to rename, delete, set the category, save a member's organisation email or correct a total (with a reason); the backups with **Backup now** and **Restore selected…**; the newest admin changes. |
| **Roster** | The four locos: picture, ID, name, model, road, TYPE and priority; click one for its history and the write-ups. The same view as the read-only Roster window, plus the edit controls: a loco's train type, its own priority, and the priority of each type. |
| **Cirkitt Designer** | Developer-mode tab, shown only with `--cirkitt-preview` until developer mode exists. Design: the pin-level wiring drawn with wire colours and gauges (zoom, pan, click for details) over the wire schedule. Simulate: the gauge and load checks and the electrical rules check. Build: wire list, cut list, BOM, netlist, and an export with printable labels. Edit draft: changes to the wiring as a draft (never the repository files), exported as a patch. Test and LIVE come in later steps (`docs/cirkitt-designer.md`). |

The System and Wiring tabs both draw `hardware/wiring/kitt-system.toml`. **It is a draft.** Items
taken from KITT's firmware and BOM notes are drawn solid, but they have not been checked against
the layout. Everything not known yet is a grey dashed **PLACEHOLDER**. Do not wire from it. Fill
in the placeholders in that file, then regenerate the drawings in `hardware/wiring/`:

```bash
python3 -m services.pi_services.link_system --write
```

`services/pi_services/link_sensors.py` keeps each sensor's newest and previous readings, and
`services/pi_services/link_system.py` loads and draws the system file. Neither opens a device.

### Monitor tab

- **Top left, LAYOUT:** the track plan fills the quarter (owner, 2026-12-11). The tab is a grid of
  equal rows and columns, so the plan keeps the top-left quarter as the window is resized. On this tab
  the drawing is cropped to the track and its labels (`link_plan.panel_svg`: the legend row is
  dropped and the white margins trimmed), so it scales as large as the quarter allows. The colour
  key opens from the **Key** button in the panel's title line; the "Occupancy unknown" and picked-loco
  notes sit in that title line too, one line each (point at them for the full text), so nothing
  covers the plan. At its right side, a tiny **LOCOS** strip lists each active loco as its number (in
  its control colour) and speed; point at a row for the rest (model, TYPE, who controls it, where it
  is, route, history). The strip is always shown (no fold-away bar).
  Click, double-click and Esc work as before (see "Locomotives, and the path ahead").
- **On the plan:** after each block's name, where its occupancy comes from: `[S]` sensor, `[L]` logic,
  `[S+L]` both, `[?]` UNKNOWN (amber hatching); the Key button explains them, and "Occupancy unknown
  in N blocks" in the title line warns when any block is UNKNOWN. **Click a train's ID** on the plan
  for its info card, with **View entire roster** (see "Locomotives, and the path ahead").
- **HALT banner:** when the occupancy engine halts KITT, a red banner under the header gives the
  reason. Its **Acknowledge halt** button is shown only in admin mode. See "Occupancy and the HALT
  banner".
- **Checked by eye… (admin mode):** under BLOCKS & TURNOUTS, records a block you saw empty, a loco
  you saw in a block, or an unidentified train that is not on the track. See "Occupancy and the HALT
  banner".
- **Top right:** BLOCKS & TURNOUTS (each block's state and age, the PROG track, the turnouts, whether
  the CSB1's replies are live), and **SENSORS**: every sensor with its status and reading. **Click** a
  sensor for a small popover: what it is, the board and pin it is wired to, the block or turnout it
  serves, its reading now and the one before, whether it is a placeholder, and how many files name it.
  **Double-click** opens it on the Sensors tab, selected and scrolled to, with only that sensor listed
  and a bar "Showing sensor X · Show all" to list them all again. The popover waits the desktop's
  double-click time, so a double click does not flash it.
- **Bottom half:** the CSB1 pane and the ARDUINO MEGA pane (its sensor link: BD20, RFID and,
  later, the lift, elevator, fridge and IR sensors).

### Where a sensor is used

Double-click a sensor on the Sensors tab. The window "Where this sensor is used" lists every file
line that names it, in four groups, each with a button:

| Group | Files | Button |
|---|---|---|
| Wiring diagram | `hardware/wiring/kitt-system.toml`: the device and its connections | **Go to Wiring**: the Wiring tab with the device outlined in blue, its wires bold in the table, and a bar "Showing <device> · Show all" |
| Logic | the layout folder's `block_signals.toml`, `map.toml`, `automation.toml`, `diagram.toml` and `occupancy.toml` (when it exists), and the IR foul check rule in `throttle_modes.py` | **Open file**: the file, read-only, with the line marked |
| Routes and EX-RAIL | `kitt/routes/routes.toml`, the flashed sketch `kitt/ex-csb1/myAutomation.ino` and the oval's candidate sketch | flashed sketch and routes.toml: **Go to Schedule**, the job's side panel with its code shown and the line marked; candidate sketch: **Open file** |
| Firmware pins | the pin constants in `firmware/*/` (pseudocode, not flashed) | **Open file** |

The index is built once at start by `services/pi_services/link_xref.py`, from the files on disk. A
configuration line names a sensor when it holds the sensor's id (`occ:B1`, `turnout:T1`), its block
(`west_curve`), its Mega channel (`B1`) or its turnout (`T1`); comments are skipped. Another layout
file is added by naming it in `LOGIC_FILES` in that module. A file that cannot be read is listed as
a problem on the Sensors tab and never stops KITT LINK. Nothing in this window can change a file or
a board.

The layout's `occupancy.toml` also names sensors of its own: the RFID readers of the direction
pairs (`rfid:RFID-A`, `rfid:RFID-B`), the turnout foul IR sensors (`ir:IR-T1` ...) and the bypass
siding IR sensors (`ir:IR-SB-E` ...). They are listed on the Sensors tab (RFID and IR groups) as grey
PLACEHOLDER rows until they are fitted, and their where-used window shows the occupancy.toml lines
that name them (and, for a foul IR sensor, the IR foul check rule in `throttle_modes.py`).

Two things to know:

- The flashed sketch belongs to a different track plan (main loop, staging siding, delivery spur).
  Its `SENSOR_LOOP_EXIT`, `SENSOR_STAGING_EXIT` and `SENSOR_DELIVERY_EXIT` (VPIN 40, 41, 42) are listed
  as EX-RAIL sensors, PLACEHOLDER until the CSB1 reports them (`<Q n>` / `<q n>`). Its turnouts 1
  and 2 are CSB1 turnout ids 1 and 2, the ids the oval's T1 and T2 use, so they are listed under T1 and
  T2 with the note "flashed sketch".
- How pins could later be reassigned from admin mode is a design only:
  [sensor-pins.md](sensor-pins.md).

### Schedule: a job's code

Click a job: a panel opens at the right with its written description (close it with **Close ✕**).
Under the job's name, **Show code** shows the code behind it, read-only, in a monospace font
(JetBrains Mono when it is installed, else DejaVu Sans Mono):

- an EX-RAIL route or automation: its lines in the flashed sketch, the SEQUENCE it starts with
  `SENDLOCO`, and its entry in `kitt/routes/routes.toml`;
- the lap test (timed or supervised): ROUTE 101 and SEQUENCE 201;
- the PROG track reader and the beer delivery have no EX-RAIL code, and say so.

Sensor and turnout ids in the code (`SENSOR_LOOP_EXIT`, `CLOSE(1)`) are underlined: click one to open
that sensor on the Sensors tab. Changing the code means reflashing the CSB1; KITT LINK never does that.

### Font

KITT LINK uses **D-DIN** for everything except terminal-type views (owner, 2026-12-11), once it is
installed on the Pi; until then it keeps the desktop font and says nothing. The Throttle window does
the same, and the track plan, System and Wiring drawings put D-DIN first in their font list.

Terminal-type views keep a monospace font, so columns still line up:
- the CSB1 and Arduino Mega link panes (Monitor and Test & routes tabs);
- the Console tab: its output, the `kitt>` prompt and the input line;
- the supervised lap terminal on the Test & routes tab (JetBrains Mono);
- the Schedule tab's code panel and the read-only file window from "Where this sensor is used";
- the Throttle window's "would send" list and its raw DCC-EX command box.

How it works: `link_admin.ui_font` finds the family `D-DIN` (only the plain family counts, not
Condensed or Expanded); `link_admin.ui_font_css` sets it on every widget just below application
priority and puts monospace back on anything GTK marks `.monospace` or KITT marks `kitt-mono`.

**Installing D-DIN on the Pi.** D-DIN is by Datto Inc. (2017), under the SIL Open Font License 1.1:
free to use, and it may be bundled with software, but not sold on its own. Font Squirrel hosts it
(https://www.fontsquirrel.com/fonts/d-din, licence at https://www.fontsquirrel.com/license/d-din):
eight OTF styles (D-DIN Regular, Italic, Bold; Condensed Regular, Bold; Expanded Regular, Italic, Bold).

1. In a browser on the Pi, open https://www.fontsquirrel.com/fonts/d-din and press **Download OTF**
   (it saves a zip, usually `~/Downloads/d-din.zip`). Font Squirrel may refuse downloads from
   command-line tools, so use the browser.
2. In a terminal:
   ```bash
   mkdir -p ~/.local/share/fonts/D-DIN
   unzip -o ~/Downloads/d-din.zip -d ~/.local/share/fonts/D-DIN
   fc-cache -f
   fc-list | grep -i "d-din"
   ```
   The last line should list the D-DIN files. No `sudo` is needed: the font is for your user only.
3. Close and reopen KITT LINK.

To go back to the old font, delete `~/.local/share/fonts/D-DIN`, run `fc-cache -f` and reopen KITT LINK.

### Console

The Console tab runs a few KITT commands. Type `help` for the list:

| Command | What it does |
|---|---|
| `help` | lists the commands |
| `status` | what KITT LINK sees now: link status, track power (last seen), active locos, whether a lap runs, admin mode |
| `locos` | the roster: ID, name, model, train type and priority |
| `users` | the saved names for beer orders |
| `order <qty> <name>` | orders beer for a saved name, with the same fridge rules as the Orders tab. A name that is not saved gets "Did you mean …?" and is added only after `yes`; a partial order, or 1 beer when nothing is free, also needs `yes` |
| `stats` | the beer total, the top of both leaderboards and the test laps |
| `whoami` | the Pi user KITT LINK runs as |
| `clear` | clears the Console |
| `exit` (or `leave`) | leaves developer mode (back to the mode `dev` was typed in), else admin mode (listed only while one is on) |

**It is not a shell.** Nothing typed there is passed to the Pi's shell or to any program. The
Up and Down keys bring back earlier commands (never a password).

**Look.** The Console matches the rest of KITT LINK: its normal light background, the same
monospace font as the CSB1 and Mega panes, and KITT LINK's colours: headings, commands and numbers
in blue `#0B6E99`, "ok" in green `#1A7F37`, errors in red `#C62828`, notes in grey `#8A8A8A`, and the
lines that say admin mode is on or off (after `admin`, `exit` or the Leave button) in bold admin
purple `#6A1B9A`, like the admin prompt `kitt#`. (From 2026-12-11 it was briefly a dark Darcula
terminal; the owner asked for it back in LINK's colours the same day. The lap terminal on the Test &
routes tab stays dark.) The output is formatted like a Markdown view: `# heading` is bold and
coloured, `**bold**`, `` `code` `` spans are tinted, `- ` lines are bullets and `> ` lines are dimmed
notes; the markers themselves are not shown. What you type
is shown exactly as typed. The formatting is worked out in
`link_admin.console_spans` (no GTK; tested) and drawn with text tags.

### Admin mode

Admin mode is for light changes (owner, 2026-12-12). It shows the two admin tabs (Users & totals,
Roster). The Test & routes tab moved to developer mode on 2026-12-12 (below).

- **Entering it:** type `admin` on the Console tab (it was `sudo` until 2026-12-12; `sudo` is now an
  unknown command). There is no button, and `help` does not list it.
  The Console asks `[admin] password for <user>:`, and the text box hides what is
  typed. The Pi decides, exactly as for the Pi's own `sudo` command: PAM service `sudo` must accept the
  password, and the user KITT LINK runs as must be in the Pi's `sudo` group. The check runs in the
  background (PAM waits about 3 s after a wrong password), so the window keeps updating. A wrong
  password asks again ("Sorry, try again."); after 3 wrong passwords it locks for 60 s. Esc or
  Ctrl+C cancels.
- **KITT stores no password.** It is used once for the check and is never shown, kept, logged or
  added to the Console's history.
- **While it is on:** a purple banner along the top says `ADMIN MODE · <user> · re-locks after 15
  min idle` with the minutes left, and has a **Leave admin mode** button. The Console prompt
  changes from `kitt>` to `kitt#`.
- **Leaving it:** the Leave button, `exit` (or `leave`) in the Console, or 15 minutes without
  activity. Activity is a key in KITT LINK (keys typed into the lap's terminal included), a command,
  or an action on an admin tab (selecting a user, an edit). The admin tabs disappear, and developer
  mode ends with admin mode.
- **Every admin change is checked again:** if admin mode re-locked in the meantime, nothing is
  changed and the tab says so. Delete and Restore check again after their question is answered, so a
  question left open past the re-lock changes nothing.
- **Logged or not done:** if the audit line for an admin change cannot be written (disk full, file
  not writable), the change is undone and the tab says nothing was changed. **Acknowledge halt** and
  the Orders tab's **Put back in queue…** write their audit line first: if it cannot be written,
  nothing is done (the HALT stays latched; the order stays released).
- **Logged:** entering, a refused or wrong password, leaving, and every admin change go to
  `services/data/admin_audit.jsonl` (who, when, what; for edits the before and after).
- A user who is not in the `sudo` group is told so; no password is asked.

### Developer mode

Developer mode adds to admin mode (owner, 2026-12-12: "dev allows for bigger permissions"). The full
design is `docs/permission-modes.md`; what is built so far is only this:

- **Entering it:** type `dev` on the Console tab, in normal or admin mode. The Console asks
  `[dev] password for <user>:` and checks it exactly as for `admin` (PAM service `sudo`, the Pi's
  `sudo` group, the same 3-try lock). It asks even when admin mode is already on. `help` does not list
  `dev`. Entering it from normal mode turns admin mode on with it.
- **While it is on:** the banner says `DEVELOPER MODE · <user> · ends after 10 min idle or 60 min in
  all`, with the minutes left. The Console prompt is `kitt!`. The admin tabs and the **Test & routes**
  tab are shown (owner, 2026-12-12: the test lap tab "should only be in dev mode").
- **Leaving it:** `exit` (or `leave`) goes back to the mode `dev` was typed in (admin, or normal); the
  **Leave admin mode** button, admin mode's own re-lock, or closing KITT LINK turn both off. It also
  ends after 10 min without activity, or after 60 min in all (type `dev` again).
- **Logged:** `developer_on` (and from which mode), `developer_off` (and why), a refused `dev`, in
  `services/data/admin_audit.jsonl`.
- **Proof for other programs:** the admin proof file (`admin_token.py`) now carries a `level`:
  `developer` while developer mode is on, `admin` otherwise (older files count as admin). A program
  that needs developer mode asks `admin_token.check(token, path, level="developer")`; a developer proof
  also passes an admin check.
- **A running lap is never stranded.** While a supervised lap runs, the Test & routes tab stays
  shown in every mode, so its STOP LAP button never disappears under a running lap. After the lap
  ends it stays shown until you leave the tab, so its last lines (power off confirmed or not) can be
  read; then it disappears. Starting a lap needs developer mode, and so does answering its questions:
  outside developer mode the lap's terminal takes no typing, and Ctrl-C in it does what STOP LAP does.
- **Not built yet:** the developer switches (right of way, interlocks and the rest), the confirm
  screen, the SSH refusal and throttle debug moving here. Throttle debug still opens from admin mode.

**Throttle debug opens only from admin mode (2026-12-11).** Double-clicking a loco while admin mode
is on opens the Throttle window with proof of admin mode (a random token in its environment, checked
against a 0600 file in `$XDG_RUNTIME_DIR`; no password is passed). Its DEBUG mode then needs only
typed CONFIRM. Leaving admin mode, or the idle re-lock, ends throttle debug within 2 s: the locos
driven there are stopped and the window drops to full control. Opened outside admin mode, DEBUG is
greyed. Full control still asks for the Pi login password. Details: `docs/throttle-design.md`,
"Throttle debug and admin mode".

### Test & routes tab

A developer tab (see "Developer mode"; an admin tab until 2026-12-12); it used to be called the Debug tab.

**Routes (left).** Every `ROUTE` and `AUTOMATION` in the flashed sketch, under its descriptive name
from `kitt/routes/routes.toml` (Pi only, see `docs/routes.md`). For each one:

- what it does, read from the sketch (turnouts, blocks, sensors, the loco it sends out);
- when the Pi last started it (`</ START n>` seen on the CSB1 link, and what the CSB1 answered),
  and for route 101 the newest supervised lap from its log. KITT LINK reloads its own log at
  start-up, so this survives a restart;
- whether it can be started from here: **supervised lap** (101), **needs debug mode** (the
  Throttle window, Pi password) or **blocked**, with the reason. Routes that set turnouts are
  blocked until each turnout's IR foul check exists.

The **LAST ROUTE RUN** line shows the newest one. **★ pins** across the top give quick access:
click one to select that route. Select a route and press **Pin** or **Unpin** to change them. The
pins are kept in `services/data/link_debug.json`; until someone changes them, the routes marked
`pinned = true` in `routes.toml` are shown (101 and 1). KITT LINK only sees routes the Pi starts.
A route started inside the CSB1 by another EX-RAIL task never crosses the serial link.

**Supervised test lap (top right).** In developer mode, **▶ Run supervised test lap** (or **Run this
route** on route 101) starts exactly the terminal command from `docs/lap-test.md`, with the loco
picked in the **Loco** selector next to it (the roster's locos; it shows 6313 when the tab opens).
Both buttons use the loco the selector shows, and neither changes it: pick 645 and **Run this route**
runs 645, exactly like the Start button. Only the person changes the selector; refreshes and roster
reloads keep the choice. With no loco chosen the lap is not started.

```bash
python3 -m services.pi_services.lap_scheduler supervised --port /dev/ttyUSB0 --loco 6313
```

For any loco other than 6313 the lap reserves block 1 itself and does not set the turnouts: see
"Running the lap with another loco" in `docs/lap-test.md`.

It runs in a terminal on the tab, so the lap's own checks all stay: the test-track checklist, the
Mute question, `ON`, `GO`, the CSB1's replies line by line, and the stop sequence with power off
confirmed. In developer mode, type into the terminal as you would in any terminal (Ctrl-C works there
too); each key counts as activity. If developer mode turns off during the lap, the terminal stops taking
typing (so nobody else can answer `ON` or `GO`), and Ctrl-C there stops the lap like STOP LAP. The lap
is its own program and owns the CSB1 port; KITT LINK never writes to the CSB1.

- **■ STOP LAP** sends the lap Ctrl-C (SIGINT), whether it was started here or from another
  terminal. The lap then kills its tasks, e-stops, turns track power off and says whether the CSB1
  confirmed it. Only processes whose command line is `lap_scheduler supervised` are signalled. If
  one can't be signalled (another user's lap), the tab says **COULD NOT STOP** and which process.
- The start button is off while a lap is already running, while another program (DecoderPro, a
  throttle, anything else) holds the CSB1 port, and in `--demo` or `--replay`.
- Closing KITT LINK while a lap runs on the tab asks first. "Stop the lap and close" sends it
  Ctrl-C, then keeps the window open on the lap's last lines (power off confirmed or not). Close it
  again once you've read them. If the lap hasn't ended after 30 s, KITT LINK closes anyway, and the
  lap receives SIGHUP when its terminal goes, which runs the same stop sequence.
- If KITT LINK is told to quit (SIGTERM, SIGHUP, Ctrl-C in the terminal it was started from), it
  stops the lap first and quits when the lap has ended (at most 30 s). A second signal quits at once.
- The lap keeps its log and the MUTE setting in KITT LINK's `--data-dir` (by default
  `services/data`, the same files as from a terminal).
- The lap runs in a terminal on the tab (the Vte widget, `gir1.2-vte-2.91`, installed on the Pi
  2026-12-11), dark (Darcula text on a dark background) in JetBrains Mono when installed. Before a lap starts it says where the lap
  will appear; nothing runs in it until you press the button. If the widget is ever missing, the
  button opens the lap in an `lxterminal` window instead, with the same behaviour, and that window
  stays open after the lap ends so its last lines can be read. To check which one KITT LINK will
  use: `python3 -c "import gi; gi.require_version('Vte','2.91'); from gi.repository import Vte"`
  (no error: the terminal on the tab).

**Live readout (bottom right).** The CSB1 link, the Mega link and every sensor, updating as on the
Monitor and Sensors tabs.

### MUTE button

Along the top of every tab. One press mutes the sound of every loco with a checked mute function,
and the next press brings it back. Nothing else changes: route, speed, direction, lights, turnouts
and EX-RAIL tasks carry on.

- **Which locos:** those with `mute = <function>` in `kitt/locos/roster.toml`, set only once it has
  been read from the decoder or its DecoderPro roster entry (6313: F8), and only where a program sends it.
  Today that's the supervised lap, for 6313 only. Beside the button KITT LINK names every other
  loco: **not reached yet** (its mute function is checked, but nothing sends it yet) or
  **skipped** (no checked mute function, including any loco the CSB1 reports that isn't in the
  roster). F8 is never assumed. If the roster's function for 6313 differs from the F8 the lap
  sends, that's shown as a problem.
- **Remembered** in `services/data/mute_state.json` across restarts of KITT LINK, the lap and the CSB1.
- **How it reaches the train:** KITT LINK never writes to the CSB1. While a supervised lap runs,
  the button asks that lap (a datagram to its control socket), and the lap sends `<F 6313 8 1>` or
  `<F 6313 8 0>` through its own allowlist. With no lap running, the setting is only saved: the
  next lap's Mute question starts with it and sends it right after power-on. The line beside the
  button says which of these happened, and its tooltip shows the last mute command seen on the link.
- When the lap applies a press: before power-on, it replaces the Mute answer sent at power-on. After
  that, it's sent once the lap has visibly started, never between `GO` and the start evidence,
  because the CSB1 answers an F8 change with the same kind of line (`<l 6313 …>`) that shows the lap
  started. A press made before the lap's Mute question is answered is replaced by the typed answer.
  Presses are ignored once the stop sequence has begun.
- Not covered yet: when the Throttle window (or later the dispatch service) owns the port, it
  should apply the same saved setting. That comes with those programs.

### Firmware check

The Stable and Dev KITT LINK icons share the one Mega and the one CSB1, so a board flashed for one
may not be what the other expects. KITT LINK checks the firmware from lines it already sees (owner,
2026-12-11). **It never sends anything to ask**: a board that has not said what it runs is "not known
yet", never guessed. `services/pi_services/link_firmware.py` does the check.

| Check | What KITT LINK compares | Expected |
|---|---|---|
| **Mega firmware** | the Mega's `READY <firmware> <version> ...` line, printed when it starts or resets (kitt_mega also answers mega_feed's `?`, sent 3 s after mega_feed opens the port if no READY came; not sent with `--no-lamp`). After the port is opened or closed, or the link goes down, an earlier READY no longer counts. A READY reloaded from the log is shown as what the Mega last said, never as confirmed | `kitt_mega 1` (`MEGA_FIRMWARE`, `MEGA_VERSION`), as in firmware/arduino/kitt_mega's READY line (PR 64) |
| **CSB1 firmware** | the CSB1's `<iDCC-EX ...>` line, printed when it starts or when the program that owns its port sends `<s>`. It names the DCC-EX build, not the EX-RAIL sketch | `DCC-EX V-5.6.6 / ESP32 / EXCSB1 G-master-202609231425Z` (`CSB1_BUILD`), the build in [lap-test.md](lap-test.md) "Flashed build" |
| **CSB1 sketch (routes)** | the CSB1's `<jA ...>` route list, its reply when a program sends `<JA>`. A list seen before the CSB1's last restart no longer counts | the ROUTE and AUTOMATION ids in the flashed sketch file `kitt/ex-csb1/myAutomation.ino` (today 1 2 3 101 10 20 30) |

Where it shows:
- **Sensors tab, Board links** (and the Monitor tab's SENSORS list): one row per check. Green OK when it
  matches; amber when it differs, or when the Mega has not said in time (below); grey "not known yet"
  otherwise. Select a row for the full sentence: what the board said, what was expected, and what it means.
  KITT LINK usually opens while mega_feed already runs, after the Mega said READY, and its log rarely
  still holds that line: the row then says "not known yet: KITT LINK started after the Mega", in grey.
- **System tab:** the CSB1 and Mega boxes list the checks in their facts, and turn amber (not red)
  when a check differs.
- **Top bar,** in amber, only when something needs attention: a different Mega sketch or version; a
  Mega that has not said which firmware it runs 10 s after a READY became due, while its link is alive
  (sending lines); or a CSB1 build or route list that differs. A READY is due only after something
  KITT LINK sees live that makes the Mega speak: mega_feed asking `?` (the old `mega_io` and
  `rfid_reader_mega` sketches don't answer it, so they show here), or mega_feed resetting a silent Mega
  with DTR. A port opening alone makes none due, so with `mega_feed --no-lamp` (which never asks) the
  row stays grey "not known yet". While the Mega link is closed, down or silent, the Mega link row
  shows that and the firmware check stays quiet; a normal mega_feed stop leaves "last said …" in grey.
  A CSB1 that has not been seen saying its build is not shown there: KITT LINK cannot ask it.

What it means: the readings from that board may be wrong or missing (a different sketch may use
other pins or other line formats). It is not an alarm, and it changes nothing on the boards.

Keep the expectations in step: after flashing the Mega with a new READY line, change `MEGA_FIRMWARE` /
`MEGA_VERSION`; after reflashing the CSB1 with a new DCC-EX build, record its `<iDCC-EX ...>` line in
lap-test.md "Flashed build" and change `CSB1_BUILD` (a test checks the two agree). The routes come from
the sketch file itself. A reflash that only changes a route's contents (a lap time, say) does not
change the route list, so the check cannot see it.

### Where the Schedule and Statistics figures come from

`link_schedule.py` and `link_stats.py` only read files and `/proc`; they never import the lap
scheduler or the dispatcher. Every figure says where it came from, and nothing is estimated unless
it says so.

- **Timed lap:** the running `lap_scheduler serve` command line (`--times`, `--live`,
  `--state-file`), else the default times; the last run from `services/data/lap_scheduler_state.json`.
- **Supervised laps:** `services/data/supervised_laps.log`.
- **Beers and leaderboards:** three sources added up per person by `kitt_users.py`, on the
  Statistics tab and the Users & totals tab alike:
  - KITT LINK orders in the order database `services/data/orders.db`: each counts its
    `metadata.beers`; a cancelled order counts only the beers it delivered before it was cancelled
    (`metadata.delivered_beers`, written by the beer queue);
  - the web app's beers, from its leaderboards `webapp/backend/data/leaderboard_all_time.json` and
    (this week) `leaderboard_weekly.json`. The web app's `/order` does not store how many beers were
    ordered, so its orders in `orders.db` add no beers (that would count each one as 1); they are
    counted as web app orders only, and their beers come from the leaderboards, never twice;
  - the admin corrections in `services/data/kitt_adjustments.jsonl`.

  "This week" starts on Monday at 00:00 local time for orders and corrections; the web app's weekly
  board is taken as the web app keeps it. Deleted users are left off the leaderboards but their beers
  stay in the total.
- **People categories** (the owner, 2026-12-12): each saved user is **our organisation**
  (`member`), a **guest**, a **special guest (client)** (`special_guest`), or **not set**. The
  category is an added field (`category`) on each user in `services/data/kitt_users.json`; older
  KITT LINK versions ignore it and keep it when they save. A user saved without one (by an older
  version, while ordering, or from the terminal) is "not set" until an admin picks one; a name only
  on web app orders counts as "not set". The Statistics tab's **Leaderboards show** picker limits
  both leaderboards to one category (the tiles always count everyone), and a line beside it adds up
  each category: people, beers all time and this week.
- **Deliveries, volume and distance:** `services/data/deliveries.jsonl`, one JSON object per
  completed delivery. Nothing writes it yet; the delivery service will. Format:

  ```json
  {"ts": "2026-12-10T17:05:00", "train": "6313", "beers": 2, "volume_ml": 710, "distance_m": 11.6, "for": "Alex"}
  ```

  `volume_ml` and `distance_m` are optional. A beer without a volume counts as 355 mL (a standard
  can), and the tile says so. Until the file exists, the volume is estimated from the leaderboard
  the same way, and the distance shows "not recorded yet".

`--data-dir` and `--webapp-data` point the two tabs at other folders (for example to try them with
sample files).

### Orders tab

For everyone (no admin mode needed). It holds the Order beer box (it used to be on the Statistics
tab, which now has a button that opens this tab), the fridge line, the big-order question and the
live beer queue. The queue's rules are in `services/pi_services/beer_orders.py`; the Console's
`order` command uses the same rules.

**Order beer**

1. Type a name. The box completes saved names (a name, or any word in it, that starts with what you
   typed).
2. Pick the number of beers (1 to 24 per order) and press **Order** (or Enter).
3. A saved name (any capitals) is ordered for at once. A name that is not saved shows "No saved name
   …", buttons with similar saved names ("Did you mean …?", from `difflib`), and **Add <name>…**.
4. **Add** opens a text box with the name as typed, so a last name can be added or the spelling
   fixed, and **Save and order**. The name is saved with the capitals as typed (spaces trimmed). If it
   matches a saved name when capitals are ignored, it is not added: the tab says "<name> is already
   saved as <Saved>. Assign the order to <Saved>?" **Yes** orders for the saved name; **No** goes back
   to the text box.

The order is recorded through the order service (`services/data/orders.db`) with `by` set to
`KITT LINK Orders tab (<Pi user>)`, then put at the back of the queue.

**Special guests first.** The queue shows who each order is for with their category, for example
"Pat Example (special guest, client)". An order for a special guest (a client) goes ahead of every
other open order automatically (shown in gold, noted "served before other orders"); it never goes
ahead of a started order: the one a beer train is on, or one waiting for a restock part-way through. Special guests' orders among themselves are first come,
first served. The category is saved with the queued order when it is placed (`category` in
`beer_queue.json`, and in the log line).

**Fridge rules.** Until the fridge sensors are set up and commissioned, the fridge line says
"fridge level unknown: fridge sensors not set up yet" and orders are accepted with no stock limit
(the order's note says "fridge level unknown"). Once the stock is known:

- beers free = beers in the fridge − beers still to deliver on open orders;
- if nothing is free, a new order may queue only **1** beer (a dialog offers "Order 1 beer");
- if some are free but fewer than asked, a dialog offers a **partial order**: what is free now and
  the rest when the fridge is restocked (or order only what is free);
- a partial restock delivers what it can; an order the fridge runs out on waits for a restock, and
  its beer train goes to the parking siding (PLACEHOLDER: not defined yet) and may be driven.

**Big-order question.** When the order being served needs more beer than the fridge holds and orders
are queued behind it that the stock could serve in full, a box asks whether to pause it after what
it has, serve the orders behind it (as many as the stock allows, in queue order) and then resume it.
Delivery never waits for the answer: until someone answers, orders are served first come, first
served. The box goes away once it no longer applies. The answer is logged.

**Live queue.** One row per open order, in the order they will be served: place, name, beers
ordered, delivered and outstanding, state, train and a note. States: queued, in progress,
dispensing, waiting for restock, partially delivered (paused for the big-order plan), cancel pending,
released mid-order (needs attention). Delivery is not built yet, so orders show "queued: delivery
not built yet". The newest delivered or cancelled orders are listed underneath.

- **Cancel…** (asks first) cancels at once, unless a beer is being dispensed for that order: then
  the order is "cancel pending", the dispense finishes, then it is cancelled and the beer train
  released. A cancelled order still counts the beers it delivered.
- **Beer trains:** the locos with train type beer on the roster (6313 and 3176). An order is served
  by one that nobody is driving; if one is driven by a person the other fills the order; if both
  are, the order waits. One order is served at a time (one fridge, one elevator).
- **Released mid-order:** throttle debug may take a beer train off its order (the Throttle window's
  **Release train from its order**, with a warning and typed CONFIRM; see `docs/throttle-design.md`). The order then shows in red, "check for beer on the train / in the elevator". In
  admin mode, **Put back in queue…** returns it to its place once the train and the elevator were
  checked (an admin change: it goes in the admin audit and counts as admin activity); or cancel it.
  An order that was being cancelled (cancel pending) when its train was released is cancelled
  instead, never put back; RECENTLY FINISHED shows its check-the-train warning in red.

Files (on the Pi, not in git): `services/data/beer_queue.json` (the queue, the fridge state and the
big-order answer, keyed by order id, written whole or not at all) and
`services/data/beer_queue_log.jsonl` (one line per change: when, who, the order, before and after;
a change whose line cannot be written is undone). Each order's status is also kept in `orders.db`
(requested, in_progress, delivered, cancelled, with `delivered_beers`). Orders placed before the queue
existed, and web app orders, are not in the queue.

### Users & totals tab

An admin tab. **Add user…** at the top saves a new name (a dialog; capitals kept as typed; a name
already saved in other capitals is refused with its saved spelling; logged). The left side lists every
user with this week's beers, all-time beers, beers on KITT LINK orders and on the web app's
leaderboard, and corrections. Selecting a user shows only **Edit <name>**; the controls below appear
after it is clicked, and hide again when another name is selected or **Done** is clicked:

- **Rename** them. Orders under the old name still count for them.
- **Delete** them (asks first). They leave the name box and the leaderboards; their orders are kept
  and still count in the grand total. Adding the same name again brings them back.
- **Record a correction**: a number of beers (+ or -) and a reason, which is required. It is stored
  as a correction; orders are never rewritten.
- **Set category**: our organisation, guest, or special guest (client). A special guest's beer
  orders are served before everyone else's. A user who stops being a member loses their
  organisation email (the audit line keeps what it was).
- **Organisation email**: members only; empty removes it. Kept only in `kitt_users.json` on the Pi.

**Add user…** asks for the category too. The **Show** picker above the table limits it to one
category; the line under the totals adds up each category. Only admin mode sets a category (it
sets queue priority); there is no terminal command for it.

A name that only appears on web app orders is listed but cannot be edited here.

The right side lists the backups (newest first) with **Backup now** (an extra backup,
`backups/manual-<time>/`) and **Restore selected…**, which asks first, saves the current state as a
pre-restore backup, then restores. Below that are the newest admin changes from the audit log.

### Cirkitt Designer tab (developer preview)

A developer-mode tab (row X10 of `docs/permission-modes.md`; design in `docs/cirkitt-designer.md`).
The tab appears only when KITT LINK is started with `--cirkitt-preview`, in any mode: KITT LINK
builds its page only then. That flag is a placeholder gate; developer mode (`dev` in the Console,
built 2026-12-12) will show it once the page is always built. The
tab reads `hardware/wiring/kitt-system.toml`, the wiring files it includes, `hardware/parts/` and the
device inventory. It never writes them: edits go to a draft on the Pi (Edit draft, below). Export
patch writes only outside every git working tree (it offers `~/cirkitt-patches/`); Build's Export
writes its lists into the folder you choose. It opens no port and sends nothing.

```bash
python3 -m services.pi_services.link_monitor --gui --cirkitt-preview --tab cirkitt
```

- **Design** draws every placed part with its wired pins, and every wire in its insulation colour
  (grey when not recorded), wider for heavier gauges, dashed while a placeholder. Mouse wheel
  zooms, drag pans, **Fit drawing** resets; click a part or a wire for its details. The wire
  schedule underneath selects the same wire.
- **Design → Devices & pins** shows the device inventory (`hardware/wiring/inventory.toml`, see
  `docs/inventory.md`): every device with its stage (planned, acquired, installed, tested, confirmed
  working), date and evidence, the Mega pin map, and whether everything fits on one Mega. In the
  wiring drawing, each part the inventory knows carries a stage badge.
- **Simulate** lists the gauge and load checks (`cirkitt_checks`), the electrical rules check
  (`cirkitt_erc`) and the inventory cross-checks (`cirkitt_inventory`: a wire on a board pin must
  match the inventory's assignment; a detector commissioned in `occupancy.toml` must be confirmed
  working in the inventory), worst first. Advice only.
- **Build** shows the wire list, the cut list (wire to buy per gauge and colour, with 15% slack),
  the BOM and the netlist, all made from the wiring files. **Export files…** writes
  `wire-list.csv`, `cut-list.csv`, `labels.svg` (a Letter sheet of 3 x 10 labels, one per wire
  end), `bom.csv` and `netlist.txt` into a folder you choose. The same from a terminal:
  `python3 -m services.pi_services.cirkitt_build --out DIR`. While wires are placeholders the lists
  say DRAFT: do not wire from them.
- **Edit draft** (Design → Wiring) edits the wiring as a draft: **Place part…** (from
  `hardware/parts/`), **Add wire…** (from place and pin, to place and pin, net, colour, gauge, length
  in m, cm, ft or in, status, the system link it details), **Edit selected…**, **Delete selected**,
  **Undo** and **Redo**. Every change is checked against the whole model first; a refused change
  says why and changes nothing, and Simulate updates at once. The repository's wiring files are
  never written: **Save draft** keeps the draft on the Pi (`services/data/cirkitt/draft/`, not in
  git; Edit draft resumes it after a restart), **Export patch…** writes a `.patch` to apply in a
  worktree for a pull request, **Discard draft** deletes the saved draft.
- **Per-wire checks** run on every wire, live while editing (`cirkitt_wirechecks`): current against
  the gauge, voltage drop on each conductor (half a circuit's allowance each), terminal gauges a part
  can take (the EX-CSB1's 16-28 AWG), and a note when track power is not red/black. A wire with a
  WARN gets an amber halo in the drawing and a FAIL a red one; the wire schedule's **Checks** column
  and the Simulate list give the details.
- **Reload files** re-reads the files after an edit.

### Roster tab

An admin tab. It is the same roster view as the read-only **Roster window** (see "Locomotives, and
the path ahead"), with edit controls added; everything the window shows is shown here too.

- **Table:** one row per loco in `kitt/locos/roster.toml`: picture, ID, name, model, road, TYPE
  and priority. There is no history column. Types are shown in capitals: the beer type is
  **PRECIOUS CARGO** (its key in the files stays `beer`), then **FREIGHT**, **PASSENGER** and
  **NO TYPE**. Priority is shown as `1 (highest)`, `2`, `3 (lowest)`, with the key
  "Priority: 1 is highest". A beer train with no priority of its own shows its rank off a delivery first,
  then on one: `2 (1 on a delivery)` (owner, 2026-12-12: off a delivery it ranks as freight). A `*` marks a type or a priority changed in admin mode.
- **Side panel:** click a loco to see its picture (with a note when the picture is not confirmed),
  marks, model, road, type, priority and where it comes from, owner, serial number, built, built
  as, later numbers, decoder and notes. The **source** of these facts (a web address) is shown only
  in admin mode, here, in the loco table's tooltip and on the info card.
- **Write-ups:** the road, model, owner and built-as entries are links. Each opens a short
  paragraph under the history: what that railway, leasing fleet or locomotive type is, what trains
  it typically pulled and where it ran. They come from `kitt/locos/writeups.toml`. All of them are
  drafts for now, shown with the marker **Draft: for review** and the facts still to check; the
  owner marks one `status = "reviewed"` once checked. A value with no write-up (for example BN 7124)
  is plain text.
- **Edit controls (admin mode):** **TYPE** with **Change type**; **Own priority** with **Set
  priority** (`none: follow its type`, or 1 to 3); and **Priority of each type** with **Save type
  priorities**. Each change is checked again for admin mode, kept in
  `services/data/roster_overrides.json` and logged (see "Train types and right of way"). In a
  `--snapshot-admin` picture they are shown but cannot be used.

### Users, orders and backups

`kitt_users.py` keeps the one user registry and records beer orders; `kitt_backup.py` backs the data
up. Both only read and write files in `services/data` on the Pi; none of these files is in git.

- **Users:** `services/data/kitt_users.json`. If it does not exist, it starts from the web app's staff
  list (`webapp/backend/data/staff_roster.json`). Names are trimmed, extra spaces are removed, and
  capitals do not make a different name; a new name is saved with the capitals as typed. A rename
  keeps the old name with the time it changed, so older orders still count for the same person. A
  deleted user is hidden from the name box and the leaderboards; their orders are kept and still count
  in the grand total. The leaderboards list every saved user, those with 0 beers too.
- **Orders:** recorded through the order service (`services/data/orders.db`) with the person's saved
  name and `{"beers": n, "source": "KITT LINK", "by": ...}`. 1 to 24 beers. A name that is not saved
  is refused; add it first. KITT LINK's orders then go through the beer queue (see "Orders tab").
- **Corrections:** an admin change to a total is saved as a correction in
  `services/data/kitt_adjustments.jsonl` (amount, reason, who, when). Orders are never changed.
- **Audit log:** every admin change (adding a user on Users & totals, rename, delete, correction,
  bringing back a deleted name, restore) is added to `services/data/admin_audit.jsonl` with who, when, before and after.
- **Backups:** `services/data/backups/YYYY-MM-DD/`, at most one per day, kept 30 days. KITT LINK makes
  it by itself at start and then once a day while it runs, in the background; a failure is shown on
  the Users & totals tab and tried again an hour later, and never stops KITT LINK. **Backup now** adds
  `backups/manual-<time>/` (also kept 30 days). A restore first saves the current state as
  `backups/pre-restore-<time>/`. The audit log is never rolled back. No backup is made for a test
  snapshot (`--snapshot`).

From a terminal on the Pi:

```bash
python3 -m services.pi_services.kitt_users add "Name"     # also: list, suggest text
python3 -m services.pi_services.kitt_backup --now         # also: --list, --restore 2026-12-09
```

## How it works

```
lap_scheduler / supervised lap ──SerialTransport──▶ /dev/ttyUSB0 ──▶ EX-CSB1
          │ copy of each line (link_tap)
          ▼
 Unix datagram socket  ($XDG_RUNTIME_DIR/kitt-link.sock)
          │
          ▼
  link_monitor (read-only window)
```

- `services/pi_services/link_tap.py`: KITT's serial transports send a copy of each line as one small
  JSON datagram to a Unix socket. Each send is a single non-blocking call. Every error is swallowed,
  and if no monitor is listening the datagram is dropped. The tap is called only after each decision
  is made: a sent line after its bytes are written, a refused command after it was refused.
- `services/pi_services/dccex_serial.py`: `SerialTransport` and `SupervisedSerialTransport` take an
  optional `tap=`. With no tap they behave exactly as before. `lap_scheduler` passes a tap at both
  places it builds a transport.
- `services/pi_services/link_decode.py`: plain-English meanings for DCC-EX and RFID lines.
- `services/pi_services/link_layout.py`: what each block and turnout was last seen doing (below).
- `services/pi_services/link_plan.py`: recolours the layout's track-plan SVG from that state.
- `services/pi_services/link_monitor_gui.py`: the graphical window (GTK 3), `--gui`.
- `services/pi_services/link_usbmon.py`: read-only copy of the CSB1's USB traffic from the
  kernel's USB monitor, whoever has the port ([below](#seeing-the-csb1-whoever-has-the-port-usbmon)).
- `services/pi_services/link_monitor.py`: the window. It listens on the socket, never opens a serial
  port, never writes to a board and has no command that changes power or motion.

Only one program can hold a serial port at a time (KITT's transports `flock` it), so the monitor
never opens a port. A hub daemon that owned the ports would put new code between the stop commands
and the train. Instead, once you have run the one-time usbmon setup, the monitor reads a passive
kernel copy of the CSB1's USB traffic, which needs no change to any program that talks to it.

## What it shows

- **Header, "last seen"**: track power (from the CSB1's `<p...>` replies), loco 6313 state (from
  `<l 6313 ...>` broadcasts), the last RFID tag, when a CSB1 restart banner or an e-stop was last
  seen, with how long ago. These are what the board last *said*, not live truth.
  Track power and loco 6313 are shown while the CSB1 link is watched: by usbmon (below), whichever
  program has the port, or else while a tapped KITT program has the port open. Otherwise they read
  **NOT VISIBLE**, with the reason (for example *chromium has the port, not tapped*, or *no program
  has the port open*) and the old value dimmed as *was OFF 2 h ago*. A value from before watching
  began reads **NOT REPORTED YET** until the CSB1 says it again (it does on every power change and
  whenever a program asks for status).
- **Track diagram** (top-left quarter): see [Track diagram](#track-diagram).
- **Two panes** (bottom half): every tapped line with a millisecond timestamp and its meaning.
  - cyan `→` Pi to board, green `←` board to Pi
  - red `✖` a command the transport refused (nothing was written)
  - yellow `◆` port opened, `◇` port closed, `⚠` link down
  - purple: bytes the RFID reader sent the Mega, as forwarded by the Mega (`BYTES: 02 30 ...`)
  - dim: noise such as `<* ... *>` diagnostics and sensor-list replies

  New lines are added at the bottom; the pane is never cleared and redrawn, so it does not jump.
  While you are at the newest line it follows new lines. Scroll up to read back and it stays where
  you are, with *↓ N newer line(s) below* in the corner; scroll back to the bottom to follow again.
  Long lines wrap, indented under the line text.
- **Who holds each port**, under each pane title. Found by reading the `/proc/<pid>/fd` symlinks; the
  device itself is never opened. If DecoderPro (java) holds the port the pane says *traffic not visible*.
  A holder that is not sending tap events is shown as *not tapped, traffic not visible*.
- **Keys**: `p` pause (the panes freeze, the header keeps updating), `f` filter (all → no noise →
  important only), `q` quit. There are no other keys.

Decoded lines include `<p0>`/`<p1 MAIN>` (power), `<0>`/`<1 MAIN>` (power commands),
`<l cab reg speed functions>` (loco state), `<!>` (emergency stop), `</ KILL ALL>`, `</ START n>`,
`</ FREE n>`, `<F loco f s>`, `<H id s>`, `<iDCC-EX ...>` (CSB1 started or restarted), `<X>` (error),
`<* ... *>` (diagnostics), sensor lines, and the Mega's `TAG`, `READY` and `ERR` lines.

### RFID pane: Pi ↔ Mega ↔ reader

The Pi only sees the Mega's USB port, so the right pane can show:

- **Pi → Mega**: the track-power lamp's letters during a supervised lap (each change once; the
  once-a-second repeats are sent but not shown), `?` if the Mega's start-up line was missed, plus port
  open/close. Nothing else is ever sent to the Mega.
- **Mega → Pi**: `READY`, `TAG <id>`, `ERR <reason>`, `OCC` and the lamp's `OK <colour>` /
  `WATCHDOG flash` lines from `firmware/arduino/kitt_mega` (see its README).
- **Reader → Mega**: only what the Mega forwards. The reader talks to the Mega on its own serial
  line (Serial1/Serial2), which the Pi cannot see. A Mega sketch that prints each burst of reader
  bytes as `BYTES: 02 30 41 ... 03` (the format of `rfid_raw_dump.ino`) has them shown in purple
  and decoded: *reader → Mega: tag frame 0A1B2C3D4E, checksum ok* (or *checksum BAD*, or *no
  complete tag frame*). The reader never receives anything from the Mega.

Nothing reaches the pane unless `mega_feed` holds the Mega's port ([below](#rfid-reader-mega)),
and the reader bytes also need the Mega sketch to forward them. The empty pane says so.

## Track diagram

The top half draws the layout from a layout folder, by default `kitt/layouts/oval-4x8/`
(`--layout DIR` to pick another, `--no-layout` to hide it):

- `map.toml`: the dispatch map. Block names, EX-RAIL block IDs and each block's
  `occupancy_sensor` come from here, so the dispatcher and the diagram always agree.
- `track-plan.svg` (named by `plan` in `diagram.toml`): the drawing the graphical window shows.
  Each piece of track carries `data-block`; each turnout leg also carries `data-turnout` and
  `data-leg` (`closed` or `thrown`); labels carry `data-label` or `data-turnout-label`. The
  attributes do not change how the drawing looks anywhere else.
- `diagram.toml`: the plan's file name, the turnout IDs, the RFID settings, and text drawings
  (`[[views]]`) for the terminal window, each with a mask of the same shape saying which block,
  turnout leg, label or insulated gap each character is. Blocks that meet at a gap (`|` in the
  mask) are neighbours.

What it shows, from what the boards said (never from what the Pi sent):

| Seen | Graphical window | Terminal window |
|---|---|---|
| `<Q n>` from the CSB1, `n` = a block's `occupancy_sensor` | block **occupied**: thick solid Flow blue `#0000DD`, name in that blue | heavy red line (`━`) |
| `<q n>` | block **free**: washed blue `#C4C4F4` | normal line |
| no reply since start or since a CSB1 restart | **unknown**: faded, with amber hatching from the occupancy engine | dim dashed line (`┄`) |
| block has no `occupancy_sensor` in `map.toml` | **no detector**: washed blue, listed as *no detector* | dim dashed line |
| a train's next block (see below) | **next block ahead**: mid blue `#7070EA` | not shown |
| turnout closed or thrown | the leg it is set for: as its block; the other leg thin, dashed grey; name in plain text | other leg dim |
| insulated gap between blocks | short black bar across the track | `|` |
| `TAG <hex>` from the reader | train name beside the reader block's label | name in the block list |
| (computed) | each **signal lamp** red, yellow or green | not shown |

**Colours (owner, 2026-12-11).** Every block is one washed-out Flow Engineering blue; colour is kept
for meaning. An occupied block is solid Flow blue (`#0000DD`, from flowengineering.ca); the block a
train will enter next is mid blue. The next block is shown only when nothing is guessed
(`link_locos.next_block`): the train was placed by its RFID tag, the block it came from is known (so
its direction of travel is), and the way in does not depend on a turnout that is unknown or only
assumed closed. On today's test track (no turnout servos, one detector) it therefore rarely shows.
KITT never guesses where a train is: a block it does not know about stays faded and hatched, never
drawn occupied. The picked-loco colours (magenta block, green clear path, amber dashed stop) are
unchanged.

The colour key opens from the Key button above the plan. In the quarter to the right, BLOCKS & TURNOUTS lists every block's
state and age, every turnout's state and where the reader is.

### Occupancy and the HALT banner (occupancy engine)

KITT LINK feeds the occupancy engine (`services/pi_services/occupancy.py`, through
`link_occupancy.py`) with the same tapped lines: detector reports, RFID tags, the locos' speeds and
directions, and the turnouts as reported (a turnout shown *closed (assumed)* counts as UNKNOWN). Its
settings are in the layout folder's `occupancy.toml`: which blocks have a detector and whether each
is commissioned ([commissioning.md](commissioning.md)), the RFID readers and direction pairs,
reversing sections, the IR sensors (placeholders), the beer trains' parking siding (not defined yet)
and the bypass speed limit. CW and CCW are as seen on the track plan from above: CW runs west to east
along the north side.

The engine never guesses. A train that leaves a detected block is somewhere up to the next detector,
and every block it may be in is OCCUPIED; a turnout or direction that is not known counts both ways.
A block is CLEAR only when a commissioned detector says so, or when an admin checked it by eye and
no train can have reached it since. On the plan:

| Mark | Meaning |
|---|---|
| `[S]` after the block's name | its state comes from a detector |
| `[L]`, block red and dashed | logic says a train may be there (its span), no detector shows it |
| `[S+L]` | a detector and logic agree |
| `[?]`, amber hatching | occupancy UNKNOWN: by hand only, with a warning; nothing automatic may use it |

Under the plan: "Occupancy unknown in N blocks" and the engine's other warnings (an unidentified
train, a detector that is not commissioned).

**HALT.** A detector reporting a train where no train can be (or where a train's route says no train
should be), a direction pair reading a train going the other way, or a loco read in two places
latches a HALT: a red banner under the header on every tab, with the reason. The would-be action is
"stop every loco" (`<!>`); track power stays on. Only an admin clears it: in admin mode the banner
has an **Acknowledge halt** button (logged in the admin audit before the latch is cleared; if the
audit line cannot be written, the halt stays). The blocks behind it stay occupied
until their detectors read clear. Throttle debug may override a halt for the locos it drives, with
CONFIRM. Lines reloaded from the log when KITT LINK starts never halt.

**Checked by eye (admin mode).** At the bottom of the Monitor tab's BLOCKS & TURNOUTS panel, admin
mode shows a **Checked by eye…** button. It opens a dialog to record one thing you have just looked
at on the layout:

| Choice | What KITT does | Refused when |
|---|---|---|
| **This block is empty** (a block) | the block may be CLEAR (logic) from now on, until a train can have reached it or its detector reads occupied | a train KITT tracks may be in it, or its detector reads occupied |
| **This loco is in this block** (a loco, a block, CW / CCW / direction not known) | KITT tracks that loco in that block, heading that way (both ways if not known). An unidentified train tracked there (only one) is taken to be this loco | a commissioned detector in that block reads clear |
| **This unidentified train is not on the track** (`?1`, `?2` …) | KITT stops tracking it (a false detection, or a car lifted off) | a detector in a block it may be in still reads occupied; greyed when KITT tracks none |

The loco list is the roster plus any loco the CSB1 reported lately. A placed loco stays in its block
only while the CSB1 has reported it at speed 0: until then KITT counts it as possibly moving, and
every block it could reach stays occupied (the result line says so). A refusal keeps the dialog open
with the reason. Each choice is written to the admin audit log first
(`occupancy_block_confirmed_clear`, `occupancy_train_placed`, `occupancy_unidentified_train_removed`,
with who, the block, the loco and the direction); if that line cannot be written, nothing changes. If
admin mode re-locked while the dialog was open, nothing changes. A refusal, for either reason, is
logged as `admin_action_refused` with the reason. What you record is kept only until
KITT LINK closes (like everything the engine tracks, apart from the HALT latch): after a restart,
check again. Nothing here sends anything to a board.

The latch is kept in `services/data/occupancy_halt.json`, so restarting KITT LINK does not forget it,
and the newest report in `services/data/occupancy_report.json` for the Throttle window. Neither file
is written in `--demo`, `--replay` or a `--snapshot`.

### Locomotives, and the path ahead

Trains run both ways round the oval, so KITT LINK draws **no signal lamps** on its map (removed
2026-12-10 at the owner's request). An occupied block is drawn red and thick. The plan file
still marks where the real block-entrance lamps will stand (`data-signal`), for the README and the
block signal controller.

Beside the plan, **LOCOS** lists every loco the CSB1 has reported or been told about in the
last 30 minutes, with:
- its picture, from `kitt/locos/roster.toml`;
- its TYPE and priority (`PRECIOUS CARGO · 2 (1 on a delivery)`: a beer train ranks as freight off a
  delivery); point at the row to see its model and
  history (the source only in admin mode);
- speed and direction, from the CSB1's `<l …>` reports;
- the automated route driving it: a `</ START n>` of a route that sends that loco out, in the flashed
  sketch. It ends at `</ KILL ALL>`, an e-stop, power off, a CSB1 restart or the lap's length plus 20 s;
- who controls it: automation, manual with the program that last sent it `<t …>` (*another program (name)*
  when a program KITT does not tap has the port), or unknown;
- where it is.

**Where a loco is.** The block an RFID tag last labelled with it, using `tag` in the roster or
`[rfid.tags]` in `diagram.toml`. If it is the only active loco and exactly one block is occupied,
that block, marked *assumed*. Otherwise it is unknown.

**On the plan**, every active loco with a known block shows its **ID** on that block, in its
roster `colour` (magenta when picked). The picture is only in the table. Where the ID sits on each
block is `data-loco-anchor` in `track-plan.svg`.

**Click a loco** to see it on the plan:
- its block is outlined in magenta and its ID turns magenta;
- the clear blocks on its path ahead are green;
- the first block ahead that is not clear (occupied, or no detector) is dashed amber.

The path follows `connections` in `block_signals.toml` through the turnouts as they are set. It
stops at a turnout set against the train or in an unknown position. The direction of travel comes
from the block the loco was last seen in before. Until that is known, both ways are shown. The line
under the table says the same in words. **Double-click** a loco to control it (the Throttle
window). **Esc** clears the pick.

**Click a train on the plan** (its ID) for its **info card**, beside it over the plan: ID, name,
TYPE, priority, model, road, where it is and its speed, with the key "Priority: 1 is highest" (and,
in admin mode only, the source of its history). The click also picks the loco as above. **View
entire roster** on the card, or above the loco table, opens the **Roster window**: the same roster
view as the Roster tab (table, side panel, write-ups), for everyone and view only. Click elsewhere
on the plan, the card's **×**, or **Esc** to close the card.

`kitt/locos/roster.toml` lists KITT's four locos. For each it can give a name, a train type, a
model, a road, a picture (and a note on what the picture does not confirm), an RFID tag and the
prototype's history.

| Loco | Train | Model | Picture |
|---|---|---|---|
| EMDX 6313 | Kokanee beer train 1 | EMD SD40-2 | `sd40-2-emdx-6313.svg` (livery not confirmed) |
| CEFX 3176 | Kokanee beer train 2 | EMD SD40-2 | `sd40-2-cefx-3176.svg` |
| BC Rail 645 | freight | MLW M420W | `m420w-bcr-645.svg` |
| BC Rail 688 | freight | MLW M420B (cabless booster) | `m420b-bcr-688.svg` |

The pictures are original side-view drawings (not copies of photos), nose to the right. Replace one
by changing `picture`. 6313's drawing is the SD40-2 drawing of 3176 in an EMDX-style dark blue with
white "EMDX 6313" lettering; the owner has not confirmed the model's actual livery, and the Roster
says so under the picture (`picture_note`).

**Train types and right of way.** `type` is `beer`, `freight` or `passenger`; KITT LINK shows them
as PRECIOUS CARGO, FREIGHT and PASSENGER (NO TYPE for none). The type sets the loco's priority, by
default PRECIOUS CARGO 1 (highest), FREIGHT 2, PASSENGER 3 (lowest); a loco with no type comes last.
In admin mode the Roster tab can change:

- a loco's **type**;
- the **priority of each type** (1 to 3); setting a type back to its default removes the change;
- a loco's **own priority** (1 to 3), which wins over its type's; `none: follow its type` removes it.

Each change is kept on the Pi in `services/data/roster_overrides.json` (not in git; sections
`types`, `type_priority` and `loco_priority`, written whole and atomically), wins over
`roster.toml`, and is logged to `services/data/admin_audit.jsonl` with who, when, before and after.
If the audit line cannot be written, the change is undone. A priority change applies to the **next**
right-of-way decision: a meet already being resolved keeps its decision until both trains are
clear, and no turnout is thrown because of the change (`right_of_way.py`, `Plan.meets`). The Throttle
window takes each loco's priority from the roster with these changes and reads them again within
2 s of a change.

**History.** `[locos.history]` holds the marks, owner, serial number, build date, the number it was
built as, later numbers, notes, decoder and the source (the rrpicturearchives.net roster page for
each loco; for 6313 https://www.rrpicturearchives.net/locomotives/emdx-6313/45012).
`link_locos.history_lines()` gives it as text: in the roster views' side panel and as the loco
table's tooltip. The source is shown only in admin mode.

### Programming track

The plan draws the programming track: a 1 ft piece at the exact centre of the table, assumed to
run parallel to the straights. Under it, and in the list under BLOCKS, the monitor shows whether a
loco is on it, from what the CSB1 says to any program (with usbmon, whichever has the port):

| Seen | Shown |
|---|---|
| `<r 6313>`, the reply to an address read `<R>` (for example a DecoderPro read) | **6313 on it** (red, thick) |
| `<r -1>`: nothing answered the address read | empty |
| `<* TRACK B NORMAL (after ...) 41mA *>` after power-on, at least `min_ma` (10) | **loco on it** (red; the number is kept if it was read before) |
| the same, below `min_ma` | empty |
| nothing yet, or a CSB1 restart | unknown (faded, `?`) |

The current reading is a hint, not proof: anything that draws current on the PROG output counts,
and the CSB1 only prints it after a power-on alert. An address read is definite. Which output is
the programming track comes from `[prog] track` in `diagram.toml` (B) and follows the CSB1's track
manager replies (`<= B PROG>`). The monitor itself never sends anything.

#### Reading it automatically: prog_reader

Nobody has to type `R`: `services/pi_services/prog_reader.py` asks the CSB1 (`<R>`) by itself, but
only when that is possible and useful:

- once each time the CSB1 port becomes free (no program has it open: not DecoderPro, not a KITT lap, not anything else),
  including at start-up;
- again as soon as the port is free after the CSB1 reported current on the programming track at
  power-on (seen over usbmon while, say, DecoderPro had the port): something may be new on it.

It never reads on a timer: a decoder answers a read by pulsing its motor, so the loco would jolt
every time. A read holds the port for about a second, in exclusive mode, so another program that
opens the port in that second gets "port busy" (try again) instead of silently losing its replies. It
never reads while `lap_scheduler`, `supervised_lap`, the dispatcher or the orchestrator runs, and
after finding the port busy it waits 30 s. `<R>` is the only command it sends; it was added to
`ALLOWED_PATTERNS` on 2026-12-09 at the owner's request (exactly `<R>`; `<R cv ...>` stays refused).

```bash
python3 -m services.pi_services.prog_reader                       # dry run: opens nothing
python3 -m services.pi_services.prog_reader --arm-live --once     # one read now, if the port is free
mkdir -p ~/.config/autostart && cp deploy/link-monitor/kitt-prog-reader.desktop ~/.config/autostart/
```

The autostart entry runs it in the background at login (`--arm-live`), logging to
`services/data/prog_reader.log`. Its reads appear in the CSB1 pane like any tapped command
(`prog_reader`), and the plan shows the loco number on the programming track.

### Turnouts: assumed closed until the servos are fitted

`turnouts_reported = false` in `diagram.toml` (the setting now) means there are no turnout servos:
every turnout is shown **closed (assumed)**, marked `*` on the plan, and the CSB1's `<H id state>`
replies are ignored. That matters today: the sketch flashed on the CSB1 has its own turnouts 1 and
2 for a different track and reports them thrown, which says nothing about this oval.

Once the servos are fitted and the oval's sketch (with real `SERVO_TURNOUT` definitions using these
IDs) is on the CSB1, set `turnouts_reported = true`. Each turnout then starts as unknown (grey `?`)
and follows the CSB1's `<H id 0|1>` replies live, changing colour as it moves.

The train name then follows the occupancy: when a block next to a labelled, occupied block becomes
occupied, the name is copied to it, and when a block goes free its name goes. With one train that
tracks it round the layout. With two trains in neighbouring blocks it is ambiguous, so the name is
dropped rather than guessed. This is display only; the dispatcher does not use it.

The panel subtitle says whether the CSB1 port is open in a tapped program. When it is not, the
drawing is **last seen and may be stale**: between laps nobody holds the port and detector changes
are not seen.

### What to fill in when the hardware arrives

Nothing in the code changes. In the layout folder:

1. **Block detectors (e.g. BD20s).** Wire each detector to a CSB1 sensor input, define the sensor
   in the sketch (`SENSOR_` alias), and set that number as the block's `occupancy_sensor` in
   `map.toml`. The block lights up on the next `<Q n>` / `<q n>`. (This is also what the dispatcher
   needs before it allows a live move through the block.) A BD20 on an Arduino Mega reports instead
   through the rfid link (see *Mega block detector* below).
2. **RFID.** In `diagram.toml`, set `[rfid] block` to the block the reader sits in and list each
   tag under `[rfid.tags]` (`"0A1B2C3D4E" = "6313"`). An unlisted tag is shown by its number. The
   reader's lines reach the monitor while `mega_feed` runs (see *RFID reader (Mega)* below).
3. **Turnouts.** `[turnouts]` IDs must match the sketch. Then set `turnouts_reported = true`
   (above).

`--demo` uses made-up detectors (sensor 100 + block ID), puts the reader in the first block and
names tag `0A1B2C3D4E` as 6313, so the demo shows a train going round. The title says
*DEMO wiring*.

## Seeing the CSB1 whoever has the port (usbmon)

The monitor never opens the CSB1's serial port, and a program that opens it itself (DecoderPro while
programming, a browser, a terminal) bypasses KITT's tap. To see that
traffic anyway, the monitor reads the kernel's USB monitor: `services/pi_services/link_usbmon.py`
opens `/dev/usbmonN` (N = the CSB1 adapter's bus) **read-only**, keeps only the CH340 adapter's
(`1a86:7523`) bulk transfers, and splits them into `<...>` lines: data the CSB1 sent is `←`, data
any program sent to it is `→`. Those lines are marked `usbmon`. It is a passive copy: nothing on
the link changes, and if the monitor falls behind only its own copy is dropped.

While usbmon watches the CSB1 it is the one record of that link, so the tap's copies of the same
lines are dropped; the tap still adds refusals, port open/close and link down. The CSB1 pane's
holder line ends with *traffic seen over USB (usbmon)*, or says why usbmon is not working.

One-time setup, run by you (it changes system settings, so it is never run automatically):

```bash
sudo sh deploy/link-monitor/setup-usbmon.sh
```

It loads `usbmon` at boot and lets your user's group read `/dev/usbmonN`; `--undo` removes both.
The monitor picks it up within a few seconds. **Trade-off:** any program running as your user can
then read all USB traffic on the Pi, including a USB keyboard's. `--no-usbmon` turns the capture
off in the monitor.

## Mega block detector (B1 on the oval)

A BD20 on an Arduino Mega reports through `firmware/arduino/kitt_mega` (pin 24): `OCC B1 OCCUPIED`
or `OCC B1 CLEAR` on each change, and once a second. The monitor takes these from the rfid link, so a
program has to hold the Mega's port and tap its lines. That program is `mega_feed`, started at login by
the user service `kitt-mega-feed.service` (see
[Starting mega_feed automatically](#starting-mega_feed-automatically)). By hand, only while the service
is stopped:

```bash
python3 -m services.pi_services.mega_feed --port /dev/ttyACM0
```

`mega_feed` sends every line the Mega prints (`TAG` and `OCC`) to the monitor. It also writes to the
Mega: the track-power lamp's letters during a supervised lap, and `?` once if the Mega's start-up line
was missed (see [RFID reader (Mega)](#rfid-reader-mega)). It writes nothing until the Mega's `READY`
line has been read after each port opening, so a byte never lands during the bootloader's wait after a
reset. If the Mega falls silent for 3 s (it was reset during lamp traffic and is stuck in its bootloader),
`mega_feed` holds the letters and resets it with a DTR pulse; the RFID pane shows this as LINK DOWN with
the reason. It holds the port exclusively: it is the Mega's one owner. On KITT's Pi HUPCL is off, so opening the port
does not reset the Mega; `mega_feed`'s DTR pulse is the only reset it makes. The block's channel is the `mega` occupancy of `west_curve` in `block_signals.toml`.
A cleared block drops its train label, as a CSB1 report does. The monitor shows the block as occupied,
and a train name only when a tag or an occupied neighbour gives one.

## What it cannot show

- **Another program's traffic, without usbmon.** When another program (DecoderPro, a browser, a
  terminal) holds a port, its traffic does not pass through KITT's
  code. With usbmon set up (above) the CSB1's traffic is still seen; without it the header says
  NOT VISIBLE and names the program. The RFID Mega is not watched over USB.
- **Power the CSB1 has not reported.** usbmon shows what crosses the cable. If power was switched
  before the monitor started and nothing has been said since, it reads NOT REPORTED YET. Only a
  sense circuit on the rails shows the rails themselves.
- **The Arduino/RFID link while `mega_feed` is not running.** `mega_feed` taps the Mega's lines
  while it runs; without it running, nothing from the Mega is seen. Check it with
  `systemctl --user status kitt-mega-feed`.
- **The reader's own serial line**, unless the Mega forwards its bytes (see
  [RFID pane](#rfid-pane-pi--mega--reader)).
- **The real signal lamps.** The plan's lamps are computed from what the CSB1 last reported, with
  the same rules; they do not read the lamps or the controller.
- **Anything while no tapped program has the port open.** Between laps the CSB1 port is closed, so
  a CSB1 restart, a power change made from a throttle, or a short is not seen.
- **Anything while the monitor is closed**, or bytes that are not framed as `<...>` replies.
- Traffic from a program running as another user (the socket lives in that user's runtime dir).
- **Occupancy for blocks without a detector**, or while the CSB1 port is closed (see above).

## Running it

From the repo root:

```bash
python3 -m services.pi_services.link_monitor --gui --demo
```

`--gui` opens the graphical window; without it the monitor runs in the terminal. `--demo` plays scripted fake traffic (clearly labelled DEMO). It needs no hardware and does not
touch the socket or the log.

```bash
python3 -m services.pi_services.link_monitor
```

Live mode. Listens on `$KITT_LINK_SOCKET`, else `$XDG_RUNTIME_DIR/kitt-link.sock`, else
`/run/user/<uid>/kitt-link.sock`, else `/tmp/kitt-link-<uid>.sock` (the tap uses the same rule).
If another monitor is already listening, it shows *NOT LISTENING* and retries every 5 s.

Other options:

- `--gui`: the graphical window (GTK 3, from Raspberry Pi OS: `python3-gi`, `gir1.2-gtk-3.0` and
  the SVG loader in `librsvg2-common`). Keys `p`, `f`, `q` as in the terminal.
- `--compact`: one status line per link, plus one for the layout (terminal only).
- `--layout DIR`, `--no-layout`: the track diagram's layout folder, or no diagram.
- `--replay services/data/link_monitor.jsonl`: show a saved log.
- `--headless`: plain text lines instead of the window (also used when `rich` is missing or the
  output is not a terminal).
- `--no-log`, `--log FILE`, `--socket PATH`, `--csb1-port`, `--rfid-port`, `--duration S`.
- `--data-dir DIR`: the `services/data` folder (users, orders, backups, logs). Use a temporary folder
  with sample files to try the tabs without touching the real data.

**Test snapshots only.** `--snapshot FILE.png` draws the window off screen and saves a picture.
`--snapshot-admin` (only with `--snapshot`) draws it as in admin and developer mode so those tabs can be
checked; it never turns admin mode on, and nothing can be changed. `--console-input LINE`
(repeatable, only with `--snapshot`) types Console commands before the picture; `admin` and `dev` are never
run there. `--pick-sensor KEY` (Monitor tab: the sensor's popover, saved as `<snapshot>-popover.png`;
Sensors tab: the sensor selected and its group open), `--focus-sensor KEY` (the Sensors tab showing only
that sensor), `--where-used` (with a picked sensor: its "Where this sensor is used" window, saved as
`<snapshot>-where-used.png`), `--go-ref N` (then its Go button number N, counting from 0), `--pick-job KEY`
and `--show-code` (the Schedule tab's side panel and its code) are honoured only with `--snapshot`.
`--pick-user NAME` (with `--snapshot`) selects a user on the Users & totals tab, and `--edit-user`
also opens its edit controls (drawn only). For example:

```bash
python3 -m services.pi_services.link_monitor --gui --demo --duration 4 --data-dir /tmp/kitt-sample \
    --tab users --snapshot-admin --snapshot /tmp/users.png
```

For the roster views, also only with `--snapshot`: `--card-loco N` shows loco N's info card on the
Monitor tab, as if its ID were clicked (the demo reaches 6313 sooner with `--demo-speed 3`);
`--roster-window` saves the read-only Roster window instead of the main window; `--pick-roster N`
picks loco N in the roster views; `--writeup KEY` opens that write-up (a `key` in
`kitt/locos/writeups.toml`). For example:

```bash
python3 -m services.pi_services.link_monitor --gui --demo --duration 4 --data-dir /tmp/kitt-sample \
    --roster-window --pick-roster 6313 --writeup emdx --snapshot /tmp/roster.png
```

Live events are appended to `services/data/link_monitor.jsonl` (gitignored, rotated to `.1` at
5 MB). On start the last 200 events are reloaded and shown dimmed.

The window uses `rich`, which is installed on the Pi from Debian (`python3-rich`). It is not in
`requirements.txt`: the services stay stdlib-only and the monitor falls back to plain text without it.

## Permanent window on the Pi desktop

The Pi desktop is Wayland/labwc. `deploy/link-monitor/kitt-link-monitor.desktop` opens the
graphical window (`--gui`) once at login. **Closing it (or `q`) keeps it closed**: nothing reopens it
on top of the window you are using (it used to be restarted by `lwrespawn`, which covered
other windows). Reopen it from the menu (Accessories / Utilities: *KITT Link Monitor*), or it
opens again at the next login. Starting it while it is already open does nothing. Install it, or
update it after a change, with:

```bash
mkdir -p ~/.config/autostart ~/.local/share/applications
cp deploy/link-monitor/kitt-link-monitor.desktop ~/.config/autostart/
cp deploy/link-monitor/kitt-link-monitor.desktop ~/.local/share/applications/
```

It runs `deploy/link-monitor/run-link-monitor.sh`. The `.desktop` file names the repo at
`/home/flowtrain/KITT`; edit the `Exec=` path if the checkout is somewhere else. Notes:

- The window opens at 1800 x 1000 and can be resized; the plan scales to fit the top-left quarter.
- The `.desktop` file keeps the old terminal window as a commented-out `Exec=` line. For that one,
  `lxterminal --no-remote` is needed (without it a second `lxterminal` hands its window to the first
  process and exits at once), and `--geometry=132x40` fits the large text drawing.
- If the monitor exits with an error it stays closed; start it from a terminal
  (`deploy/link-monitor/run-link-monitor.sh --gui`) to see the message.
- To stop it opening at login, delete `~/.config/autostart/kitt-link-monitor.desktop`.

Do not create `~/.config/labwc/autostart` for this; the XDG autostart entry is enough.

### Desktop icon

KITT-LINK's icon is a Sasquatch walking in front of snowy peaks and pines, an original drawing in
the spirit of a West Kootenay beer label (not the brewery's artwork). The source is
`deploy/link-monitor/kitt-link-icon.svg`, with 48, 64 and 128 px PNGs in `deploy/link-monitor/icon/`.
It is installed under the icon name `kitt-link`:

```bash
deploy/link-monitor/install-kitt-link-icon.sh
```

That copies it to `~/.local/share/icons/hicolor/scalable/apps/kitt-link.svg` (and
`hicolor/<n>x<n>/apps/kitt-link.png`) and refreshes the icon cache. Every KITT-LINK `.desktop` file,
including each version icon on the desktop (`~/Desktop/kitt-link-vX.Y.desktop`), uses
`Icon=kitt-link`.

## RFID reader (Mega)

The RFID reader is a Seeed Grove 125 kHz reader on an Arduino Mega running
`firmware/arduino/kitt_mega` (pin map, protocol and flashing are in its README). It prints
`TAG <id>` once per tag read. `mega_feed` reads the Mega's port, with an exclusive lock, and passes
every line to the monitor; no separate RFID program is needed. The service below starts it; by hand,
with the service stopped:

```bash
python3 -m services.pi_services.mega_feed --port /dev/ttyACM0
```

`kitt_mega` runs the BD20 detector, the RFID reader and the track-power lamp at once. `mega_feed` is
the Mega's only owner: the supervised lap's `--lamp` sends its letters to `mega_feed`'s lamp socket
instead of opening the port. `mega_feed --no-lamp` reads only and writes nothing; if the lamp socket
cannot be served (another `mega_feed` holds it, or the path is taken), it carries on the same way.

## Starting mega_feed automatically

`deploy/systemd/user/kitt-mega-feed.service` is a systemd **user** service: it runs `mega_feed` as you,
from the moment you log in to the Pi's desktop (the same login that opens KITT LINK), so the Mega's
`OCC`/`TAG` lines reach KITT LINK and a lap's track-power lamp works without anyone starting it. It runs
in your login's `$XDG_RUNTIME_DIR`, so its tap and lamp sockets are the ones KITT LINK and the lap use.

Why a service and not KITT LINK starting it: KITT LINK is a viewer that never opens a port, and closing
its window must not take the Mega's sensors or a lap's lamp away. systemd also guarantees one copy and
keeps its log (`journalctl --user -u kitt-mega-feed`).

**What it does:**

- Starts `python3 -m services.pi_services.mega_feed --port /dev/ttyACM0` from the checkout it was
  installed from. If the Mega is unplugged, `mega_feed` keeps retrying the port every 2 s (KITT LINK's
  RFID pane says *cannot open*).
- Runs unattended, so `mega_feed`'s own recovery runs unattended too: if a reporting sketch goes silent
  for 3 s, it resets the Mega with a DTR pulse (at most 3 in 60 s, then it gives up and says so; see
  [Mega block detector](#mega-block-detector-b1-on-the-oval)).
- Restarts it only if it fails (crashes), 5 s later, and gives up after 5 failures in 2 minutes. A
  `systemctl --user stop` is never undone by a restart.
- Never starts a second one: if a `mega_feed` started by hand already serves the lamp socket, the service's
  copy exits with status 3 (`mega_feed.EXIT_ALREADY_RUNNING`) and is not restarted. Any other problem
  with the lamp socket does not stop it: it keeps reading the sensors, without the lamp, and KITT LINK
  shows *lamp socket not served*.
- During a lap, a restart is a gap and not a fight: the Mega's 3 s watchdog flashes red, the new
  `mega_feed` opens the port (on KITT's Pi this does not reset the Mega, as HUPCL is off), holds the
  lap's letters until the Mega's `READY` line (it asks with `?` after 3 s), and the lap's lamp
  reconnects on its next 1-second heartbeat as the one lamp client. Still, restart it between laps,
  not during one.

**Owner: enable it** (once; the Mega must be on `/dev/ttyACM0`). Install from the checkout KITT LINK's
menu entry runs, `run-main`, once it has this change; the unit remembers that path:

```bash
~/KITT/.claude/worktrees/run-main/deploy/systemd/user/install-mega-feed.sh
```

```bash
systemctl --user enable --now kitt-mega-feed.service
```

```bash
systemctl --user status kitt-mega-feed
```

The installer only writes `~/.config/systemd/user/kitt-mega-feed.service` and reloads your user systemd;
it enables and starts nothing. `enable --now` starts it now and at every login. Stop any `mega_feed`
running in a terminal first (Ctrl-C), or the service's copy refuses to start.

**Day to day:**

- Logs: `journalctl --user -u kitt-mega-feed -f`
- Before uploading a sketch to the Mega, or running `mega_feed` by hand:
  `systemctl --user stop kitt-mega-feed`; afterwards `systemctl --user start kitt-mega-feed`.
- After the checkout moves to new code (for example `run-main` updated), between laps:
  `systemctl --user restart kitt-mega-feed`.
- To use another checkout, run that checkout's `install-mega-feed.sh`, then restart the service.
- To turn it off for good: `systemctl --user disable --now kitt-mega-feed.service`, then delete
  `~/.config/systemd/user/kitt-mega-feed.service`.

It runs only while you are logged in (no lingering). To run it from boot without a login, the owner would
also run `sudo loginctl enable-linger flowtrain`; not needed while the Pi logs in to the desktop.

## Tests

`tests/unit/test_link_plan.py` checks the plan SVG names every block, turnout leg and signal lamp,
the plan colours for occupancy, each turnout direction and each lamp, that turnouts stay *closed
(assumed)* while `turnouts_reported = false`, that the panes only append new lines (a port-holder
rescan redraws nothing), and renders the `--gui --demo` window off screen (skipped without GTK
or a display, as on CI). `tests/unit/test_link_signals.py` checks the signal rules on the oval
(occupied, set against, unknown, dead end) and the `[signals]` validation. `tests/unit/test_link_layout.py` checks the diagram file against the map and sketch, the
occupancy, turnout and train-label rules, and that the window puts the diagram above the panes at
80 x 24, 132 x 40 and 180 x 50. `tests/unit/test_link_monitor.py` checks that the transports behave identically with no tap, a
broken tap and a real tap; the decoder case table; a static check that `link_monitor`,
`link_decode`, `link_tap`, `link_layout`, `link_plan`, `link_signals`, `link_usbmon`, `link_xref` and `link_monitor_gui` never open `/dev/tty*` or import a write path; and that the viewer runs
headless in `--demo` and live from the socket. No test opens a real serial device (the transport
tests use an `os.openpty()` pair, as `test_dispatch.py` does).

`tests/unit/test_mega_feed_service.py` covers the `kitt-mega-feed.service` template (runs `mega_feed`
with the lamp, restarts only on failure, never into a running feed, started at login as a user
service), its installer (writes the unit for the checkout, refuses a folder without `mega_feed`,
enables and starts nothing; run with `--dest` in a temporary folder) and `mega_feed`'s exit status 3
when another `mega_feed` serves the lamp socket. No device is opened and systemd is not called.

`tests/unit/test_link_xref.py` covers the where-used index: every Sensors tab row has an entry and a
group, each reference points at its own line, comments are skipped, `occupancy.toml` is read when it is
there, Go targets are real devices and Schedule jobs, the code behind a job and its clickable ids, the
`<Q n>` / `<q n>` readings, one row per turnout, and the Monitor, Sensors and Schedule text helpers.

`tests/unit/test_link_admin.py` covers which tabs are shown (admin tabs only in admin mode, Test &
routes only in developer mode or while a lap runs), the number keys, the `--tab` rule, ordering beer (saved, similar and
new names, quantity limits), the Users & totals and Roster text, and that the daily backup never
raises. `tests/unit/test_kitt_admin.py` covers admin mode and the Console with fake password checks
only. `test_link_admin.py` also covers the Console's Markdown-style formatting and font choice.
`tests/unit/test_admin_token.py` covers the proof of admin mode for the Throttle window: made on
entry with mode 0600 and no token in it, refreshed on activity, refused when expired, tampered,
missing, readable by others or written by a KITT LINK that has gone, deleted on leaving and on the
idle re-lock, and throttle debug ending when it goes (always in a temporary folder).
`tests/unit/test_link_roster.py` covers the roster views: exactly the four locos and their
pictures, the write-ups (every road, model and owner has one; all marked as drafts), the table and
info card text with the source only in admin mode, priority changes per type and per loco with their
audit lines, and that edited priorities reach the right-of-way planner while a meet already being
resolved keeps its decision.
`tests/unit/test_beer_orders.py` covers the beer queue: the fridge rules (unknown fridge, the
owner's examples of 13 ordered with 1 in the fridge and 3 + 1 ordered with 2 in the fridge), the
24-beer limit, first come first served, the beer trains, cancel (also during a dispense), release
mid-order with CONFIRM, the big-order question, the log, the Console's `order` rules and the Add
step's name check.

`tests/unit/test_link_debug.py` covers the Test & routes tab and the MUTE button:
- the route list, its names and its start rules (every route in the flashed sketch must have a name);
- the route history and the lap log with and without `mute=`;
- the lap launcher: the one fixed command, SIGINT only to `lap_scheduler supervised` processes, and
  a PID re-checked before the signal;
- pins, and the saved MUTE setting;
- the mute request socket, which accepts only mute on or off;
- a static check that the window starts no program but the lap and the Throttle window, and
  signals nothing but SIGINT from `stop_laps`.

`tests/unit/test_supervised_lap.py` checks that a MUTE request changes only F8: before power-on,
during the lap, never during the stop sequence, and that a broken socket never stops a lap.
