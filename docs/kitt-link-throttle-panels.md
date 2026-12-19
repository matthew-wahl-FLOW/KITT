# KITT LINK: throttle panels inside KITT LINK (design)

Status: **design only, nothing built.** **Major change**: it is the first time KITT LINK itself causes
commands to a train, so it starts a new KITT LINK era (Mom decides the number, v6.0 expected), and it changes a
CLAUDE.md rule (section 4.4). Nothing is built until the owner approves this plan.

The owner's request (2026-12-12, through Mom): "kitt throttle should when active live in kitt-link and not be
its own window. have a vertical throttle panel underneath the layout for the train. if multiple trains being
controlled at once, throttles side by side. should be able to toggel clicking on a throttle panel to control
or if just hovering over it will take control of that when multiple are active".

Lead: KITT LINK App. With: Testing & Automation (owns `supervised_drive.py`, `drive_guardian.py`,
`throttle_gui.py`, the drive limits and allowlist), who reviewed the drive side (2026-12-12). Safety review:
Mom (2026-12-12, two blockers and twelve should-fixes, all answered in this version).

## 1. What is there today

- **The supervised drive** (`lap_scheduler supervised --drive`, docs/supervised-drive.md) is the only thing
  that sets a person-chosen speed. It runs **in its own terminal** at the layout, holds the CSB1 port alone,
  sends only its allowlisted commands, and is driven by keys (Up/Down a notch, Space/`0` speed 0, Enter
  "still watching", `q` finish, Ctrl-C emergency stop). The person types the checklist, `ON` and `GO`.
- **Its limits** (owner, 2026-12-11; `DRIVE_LIMITS`): 6313 to step 24, 645 to step 60, notches of 4, at
  most one notch faster per second, forward only, test track only, one loco per drive.
- **The drive guardian** (PR 84) shares the drive's open port and sends the stop sequence if the drive is
  killed or crashes. It cannot help if the Pi itself stops (accepted for the test track only).
- **The Throttle window** (`throttle_gui.py`) is a separate window, in dry run: it sends nothing.
- **KITT LINK already reaches a running lap**, never the CSB1: the MUTE button sends a one-word datagram to
  the lap's control socket (`kitt_mute.py`), and the lap applies it through its own allowlist.

## 2. What the owner sees

### 2.1 Where the panels go

While a drive is running, the Monitor tab's left column changes: the track plan stays on top, and a
**strip of throttle panels** sits directly under it, one **vertical** panel per controlled train, side by side.
The CSB1 pane below it gives up that height while the strip is shown (it scrolls as before). When no drive
is running the strip is gone and the tab is as today.

```
┌ LAYOUT (track plan) ───────────────┐┌ BLOCKS & TURNOUTS ┐┌ SENSORS ─┐
│                                     ││                    ││          │
├ THROTTLES   Control: (•) Click ( ) Hover        [■ STOP ALL] ┤          │
│ ┌ 645 ──────────┐ ┌ 6313 ─────────┐ │                    ││          │
│ │ ▶ IN CONTROL  │ │  click to     │ │                    ││          │
│ │  step 28 / 60 │ │  control      │ │                    ││          │
│ │   ▲ faster    │ │  step 0 / 24  │ │                    ││          │
│ │   █ ░ speed   │ │   ▲  █  ▼     │ │                    ││          │
│ │   ▼ slower    │ │               │ │                    ││          │
│ │ Ease to 0     │ │ Ease to 0     │ │                    ││          │
│ │ Watching      │ │ Watching      │ │                    ││          │
│ │ Finish        │ │ Finish        │ │                    ││          │
│ │ ■ STOP ALL    │ │ ■ STOP ALL    │ │                    ││          │
│ └───────────────┘ └───────────────┘ │                    ││          │
├ CSB1 pane (shorter while driving) ──┤ ARDUINO MEGA pane ───────────────┤
```

(Two panels are drawn to show the layout. Phase 1 drives **one** loco: section 6, owner question 5.)

The drive itself still runs **in its own terminal window** at the Pi (section 3.2): that is where the person
types the checklist, `ON` and `GO`, and where Ctrl-C always works, whatever KITT LINK is doing. The throttle
(speed, watching, finish, stop) lives in KITT LINK's panel.

### 2.2 One panel

Top to bottom, for one train:
- **Loco**: number, name, picture, the cap ("forward only · cap 60").
- **Who has control**: a thick Flow blue border and **▶ IN CONTROL** on the panel that takes keys and the
  wheel; the others are thin-bordered and say "click to control" or "hover to control".
- **Speed**: a vertical bar with the step KITT asked for and, beside it, the step the CSB1 last reported, and
  "Waiting for the CSB1" when they differ.
- **▲ faster / ▼ slower** (one notch of 4 steps; faster at most once a second, as on the keyboard).
- **Ease to 0** (`stop`: speed 0, the train eases to a stop through momentum, track power stays on). It is
  **not** an immediate stop: no allowlisted command stops one loco at once. An immediate stop of one loco
  would be a new command for the owner to approve (question 7).
- **Watching** (resets the attention timer), **Finish** (as `q`: speed 0, wait for step 0, stop sequence,
  power off).
- **■ STOP ALL** (in every panel and at the strip's right end): the emergency stop sequence for the drive,
  track power off, as Ctrl-C in the drive's terminal. **The only immediate stop.**
- **Status**: the attention countdown ("ease to 0 in 6 s unless you press Watching or a speed key"), time
  left in the session, the guardian line, the last CSB1 reply, and **drive liveness** (section 3.3).

Ease to 0, Finish and STOP ALL work at every moment, from every panel, whichever panel has control and in
either control mode, also while admin mode is off.

### 2.3 Click to control, or hover to control

A toggle at the left of the strip, **Control: (•) Click ( ) Hover**, remembered by KITT LINK for this user.

| | Click (default, recommended) | Hover |
|---|---|---|
| Which panel takes keys | the last panel clicked | the panel under the pointer, only while it is there |
| The mouse wheel | **only while the pointer is over the panel in control** | the panel under the pointer |
| Pointer over no panel | the clicked panel keeps control of keys; the wheel does nothing | **no panel** has control: keys and the wheel do nothing, and the strip says "move over a throttle to control it" |
| Buttons in a panel | always act on their own panel (and give it control) | always act on their own panel |

Rules in both modes:
- **Moving the mouse never changes a speed.** Taking or losing control changes nothing on the track: only a
  key, a wheel notch or a button press does. Hovering is not "watching" (the attention timer needs a key,
  wheel or button). Pointer moves, hover, entering or leaving a panel never reach the drive.
- Wheel steps follow the same one-notch-per-second limit as keys: extra wheel clicks are dropped, never saved
  up.
- **Throttle keys work only while the strip is visible** (the Monitor tab is shown) **and the keyboard focus
  is not in an editable widget**: a text box, a text view, a terminal, the Cirkitt canvas. Only **STOP ALL**
  works from every tab and every KITT LINK window.

### 2.4 Keys while a drive runs

KITT LINK's own single-key commands clash with the drive's keys (Space pauses the CSB1 readout, `0` and `-`
switch tabs, `q` opens the close question, `p` and `f` pause and filter). While a drive runs, the table below
decides; **a throttle key never falls through to a KITT LINK command**.

| Key | No drive | Drive running, a panel in control | Drive running, no panel in control |
|---|---|---|---|
| Up / `+` / wheel up | as today | that panel: `up` | nothing |
| Down / `-` / wheel down | `-` opens the eleventh tab | that panel: `down` | nothing |
| Space, `0` | Space pauses the readout; `0` opens the tenth tab | that panel: `stop` (ease to 0) | **the running loco: `stop`** (phase 1 drives one loco; with several, every running loco) |
| Enter | as today | that panel: `watching` | nothing |
| `q` | the close question | that panel: `finish` | nothing (never the close question) |
| `p`, `f` | pause, filter | nothing | nothing |
| `1`-`9` | open a tab | open a tab (the strip hides with the Monitor tab; STOP ALL still works) | open a tab |
| Pause, or Ctrl-C outside an editable widget | Ctrl-C: nothing | **STOP ALL** | **STOP ALL** |

STOP ALL's keys are connected on **every** KITT LINK window (the main window, the Roster window, file views),
so a window in front never hides them.

## 3. One port owner: how a panel drives a train

KITT LINK never opens the CSB1 port and never builds a DCC command. A panel sends **intents** (one word each)
to the **drive process**, which owns the port and turns each intent into the same action as its key, through
its own allowlist, cap, notch rate, attention timer and stop sequence.

```
KITT LINK (viewer process, GTK main loop)        drive process (port owner, own terminal)    CSB1
 panel ─▶ throttle_link (intents only) ─▶ Unix socket ─▶ intent = key action ─▶ allowlist ─▶ /dev/ttyUSB0
 panel ◀─ status (seq) ◀──────────────── same socket ◀─ speed, CSB1 report, timers
                                                        drive_guardian (shares the open port; stops the loco
                                                        if the drive dies)
```

### 3.1 The link

- **Socket:** a Unix stream socket the drive makes at start, `$XDG_RUNTIME_DIR/kitt-drive-control.sock`
  (the user's private RAM folder, 0700; the socket 0600). A stream so each side sees the other go away; the
  heartbeat below is the backstop. All sends are **non-blocking**: a send that would block is dropped and
  shown in the panel ("not sent"), never waited for.
- **Who may connect:** one connection at a time, only from the same Pi user (`SO_PEERCRED`), with the
  **admin token** (`admin_token.py`). KITT LINK in admin mode hands the drive the token through a one-time
  file (0600, in `$XDG_RUNTIME_DIR`) that the drive reads and deletes at start, not through the terminal's
  environment (a reused `lxterminal` process could otherwise carry it to other windows). The panel's first
  message carries the token; the drive checks it as the Throttle window does today (file owned by this
  user, not expired, KITT LINK still running, hash matches) on every message. A second connection is refused
  (the refusal sends nothing to the CSB1) and the connected panel keeps control.
- **Panel → drive**, one JSON line each, built only by `throttle_intents.encode()`: `hello` (token, KITT
  LINK's pid), `heartbeat`, and the intents. Each carries the loco number; the drive drops a loco that is not
  the one it drives. **Nothing else:** no speed number, no DCC text. An unknown word is dropped and logged.
  The vocabulary lives in one small stdlib-only module both sides import (`throttle_intents.py`), and a test
  pins it.
- **Each intent is a key the drive already has** (Testing & Automation, 2026-12-12):

  | Intent | Same as the drive's key | What it does | Checked before it is applied |
  |---|---|---|---|
  | `up` | Up | one notch (4 steps) faster, at most one notch per second | token, after `GO`, admin mode (panel side) |
  | `watching` | Enter | sends nothing; resets the attention timer | token, after `GO` |
  | `down` | Down | one notch slower, at once | **never refused** |
  | `stop` | SPACE / `0` | speed 0, eases through momentum, track power stays on | **never refused** |
  | `finish` | `q` | speed 0, wait for step 0, then the stop sequence | **never refused** |
  | `estop` | Ctrl-C | the stop sequence at once, track power off (the drive's SIGINT path, valid in every state) | **never refused** |

  Only `up` and `watching` are checked. The stop-class intents (`down`, `stop`, `finish`, `estop`) are always
  applied, with a bad or expired token, before `GO`, outside admin mode, whatever state the drive is in.
  Before `GO` the train is not moving: `down` and `stop` are taken and change nothing, `finish` cancels the
  drive as its own cancel does, and `estop` is Ctrl-C (Testing & Automation to confirm the pre-`GO` cancel
  path). This replaces "before `GO` only `estop`" from their first review: no stop-class intent is ever
  refused.
- **Two inputs, one drive:** the terminal's keys and the panel feed the same drive. The one-notch-per-second
  limit, the attention timer and the drive's other timers and rules (no speed-up in the last 30 s of the
  session) are **shared**, not one per input.
- **Attention:** only `watching` and the speed intents (`up`, `down`, `stop`) count as "still watching", as
  keys do today. The **heartbeat never does**, nor does hovering.
- **Heartbeat (blocker 1):** the panel sends `heartbeat` **only from KITT LINK's GTK main loop**
  (`GLib.timeout_add`, every 1 s), never from a thread, and each heartbeat carries the **sequence number of
  the last drive status the panel actually drew**. The drive numbers every status it sends and treats a
  heartbeat as live only when the echoed number is from a status it sent less than 2 s ago. So a frozen
  KITT LINK (main loop stuck: STOP buttons dead) can't keep a drive alive: its heartbeats stop or echo an old
  number, and the drive stops the train. `throttle_link.py` has no thread, timer or loop of its own (a static
  test checks it imports no `threading`, `_thread`, `concurrent`, `asyncio` or `sched`).
- **Drive → panel**, twice a second: a sequence number, the loco, the step asked for, the step the CSB1
  reported, the cap, the drive's state (checklist, safe start, waiting for ON, waiting for GO, driving,
  stopping, ended; "safe start" is PR 124's step that stops every roster loco in the CSB1 before ON), the
  attention and session timers, the guardian's state, and the last refusal. KITT LINK also keeps seeing every
  command on the CSB1 link through its tap, as today.

### 3.2 Starting a drive

1. In admin mode, the Test & routes tab gets **Start drive…**: loco 6313 or 645 (the only ones in
   `DRIVE_LIMITS`). It starts `lap_scheduler supervised --drive --loco N` **in its own terminal window**
   (`lxterminal`), not in KITT LINK's embedded terminal, with the one-time token file. So if KITT LINK
   freezes or closes, the drive's terminal and its Ctrl-C keep working (blocker 1).
2. **The person types the checklist, `ON` and `GO` in that terminal**, as now. Nothing is pre-answered and the
   panel cannot answer them (CLAUDE.md). The drive still refuses SSH, mosh, tmux and screen for its terminal.
3. After `GO`, the panel appears under the map and takes speed. The terminal's keys keep working too.
   Admin mode gates KITT LINK's panel, not the drive's own terminal: the person at the Pi typed the gates
   there, as today (KITT LINK's `lap_key` rule is for its embedded lap terminal and does not apply).

### 3.3 When something goes wrong

| What happens | What the drive does | What the owner sees |
|---|---|---|
| No live heartbeat for 2 s (KITT LINK frozen: its main loop stops, so heartbeats stop or echo an old status), or the socket closes | **the stop sequence at once**, as Ctrl-C | the terminal says "KITT LINK panel lost: stop sequence"; driving again means a new drive (checklist, ON, GO) |
| KITT LINK closes while a drive runs | KITT LINK asks first in a **bar inside its window, not a dialog**: "A drive is running: Finish it / Keep KITT LINK open", with STOP ALL beside it. Finish sends `finish` and closes once the drive reports power off confirmed, or after 10 s with the bar saying "power off not confirmed: cut track power by hand". Ignoring the bar changes nothing | the bar, then the window closes |
| KITT LINK crashes or is killed | the socket closes: the stop sequence. The drive's own terminal is unaffected | the drive's terminal line; KITT LINK shows the stop when reopened |
| The drive stops answering (no status for 1.5 s) | (it may be stuck) | the panel's controls grey out and a red line says **"Drive not answering: cut track power by hand"**; STOP ALL stays and still sends `estop` |
| The drive process dies | **the guardian** sends the stop sequence (PR 84) | "Guardian took over for loco 645": **"guardian confirmed track power off"** only when a `<p0` from the guardian is seen on the CSB1 link after its takeover; otherwise red **"STOP NOT CONFIRMED: cut track power by hand"** |
| Admin mode re-locks (15 min idle) or is left, or the token check fails | the panel sends `stop` (speed 0, power on: the drive keeps its own timers; 5 min idle at 0 finishes it) and becomes **stop-only** (Ease to 0, Finish, STOP ALL). The drive's terminal works as before. Typing `sudo` again gives the panel back. (The owner may prefer the stop sequence: question 8.) | "Admin mode is off: this throttle can only stop" |
| The Pi loses power or hangs, the USB is pulled, or both programs are killed | nothing on the CSB1 stops the loco: **unchanged, accepted for the test track only** | the panel repeats the drive's banner: keep a hand on track power |

**No modal dialogs while a drive runs** (should-fix 5): a modal dialog would block every button, STOP ALL
included, while the heartbeat (a main-loop timer) could keep running. While a drive runs, KITT LINK opens no
modal dialog: the close question is the in-window bar above, and other dialogs (an admin edit, Checked by
eye…) are refused with "A drive is running: finish it first". The admin password is typed in the Console,
which is not a dialog.

## 4. Gating, limits and the rules this changes

### 4.1 Admin mode
Admin mode to start a drive and to speed up or mark "watching" from a panel (owner, 2026-12-11: "a future
KITT LINK Drive button goes behind admin mode"). Stopping never needs it. Every panel intent counts as
activity in admin mode (`session.touch()`), like a key.

### 4.2 Limits
**No limit is widened:** same locos, caps, notch, rate, forward only, test track, checklist, attention and
session timers, the guardian. The drive's pinned allowlist test stays as it is. A panel can ask for nothing a
key can't.

### 4.3 "On the Pi's own screen"
The drive's terminal rule stands (no SSH, mosh, tmux, screen). For the panel (owner question 6), proposed:
KITT LINK offers **Start drive…** and live panels only when none of `SSH_CONNECTION`, `SSH_CLIENT`,
`SSH_TTY` is set, its display is the Pi's own (`WAYLAND_DISPLAY` or a local `DISPLAY` such as `:0`, not a
forwarded `localhost:10`), and its login session is local (`loginctl` says `Remote=no`). Any doubt: no live
panel, with the reason.

### 4.4 A CLAUDE.md rule changes (owner decision)
CLAUDE.md says: "Never add a command path to KITT LINK's viewer process." This design adds one, deliberately
narrow: intents to the drive process, never to a board. **This needs the owner's explicit approval** (question
9), and the build PR then rewords the rule to: "KITT LINK's viewer process never opens a port or builds a board
command; its only command path is the throttle panel's intents to the drive process (`throttle_link.py`)."

KITT LINK is **still not a safety device**: never use it to decide that power is off. STOP ALL asks the drive;
the CSB1's own reply (`<p0`) is the confirmation, as today.

## 5. View-only tests: what changes

Today `VIEWER_MODULES` may not open a tty, import a serial or command path, or name a sender. After this:
- `FORBIDDEN_IMPORTS` gains `services.pi_services.supervised_drive`, `services.pi_services.drive_guardian` and
  `services.pi_services.throttle_gui`.
- `throttle_intents.py` (the shared vocabulary and `encode()`) and `throttle_link.py` (the client) are viewer
  modules: they pass every existing check. `throttle_intents.py` is stdlib-only.
- New checks on `throttle_link.py`:
  - it opens only an `AF_UNIX` socket at the drive's path;
  - every message it sends comes from `throttle_intents.encode()` with a member of the intent list (checked
    in the syntax tree: no free text, no number);
  - no string in it looks like a DCC command (`<t `, `<1`, `<!`, `</ `…);
  - it imports no `threading`, `_thread`, `concurrent`, `asyncio` or `sched` (the heartbeat comes from the
    GTK main loop).
- The panel code in `link_monitor_gui.py` acts on a train only through `throttle_link`'s intent functions.
- A **subprocess test** imports `link_monitor_gui` in a fresh Python and checks that `sys.modules` holds none
  of `serial`, `services.pi_services.supervised_lap`, `supervised_drive`, `drive_guardian`, `throttle_gui`.
- The drive side (Testing & Automation): tests that every intent maps to its key action; that `down`, `stop`,
  `finish` and `estop` are applied with a bad token, before `GO` and in every state; that an unknown intent,
  a wrong loco, or `up`/`watching` without a good token or before `GO` is dropped; that **a heartbeat missing
  for 2 s, echoing a status older than 2 s, or a socket end runs the stop sequence**; that the heartbeat never
  resets the attention timer; that the notch rate is shared between the terminal and the panel; that a second
  connection is refused; and that the allowlist test is unchanged.

## 6. Build plan (small PRs; each needs Mom's review; v6.0 when the first live one merges)

1. **This design.**
2. **Drive side** (Testing & Automation; their notes: `embedded-throttle-command-side.md` in the shared
   notes): the socket, the one-time token file, intents as key actions, stop-class intents never refused,
   status with sequence numbers, the echo-checked heartbeat, socket end = stop sequence. In `--simulate`
   first.
3. **Panel, one loco** (KITT LINK App): `throttle_intents.py`, `throttle_link.py`, the strip and panel,
   Click/Hover, the key table, STOP ALL on every window, no modals during a drive, the close bar, stop-only
   outside admin mode, the liveness line, the static and subprocess tests, the CLAUDE.md rewording. Tried
   against `--simulate` (nothing moves).
4. **Start drive… in Test & routes** (KITT LINK App with Testing & Automation): the drive in its own
   terminal with the one-time token file.
5. **Oval session** (owner present, hand on track power): the panel drives 645 and 6313 within their caps;
   Ease to 0, STOP ALL, a frozen KITT LINK (`kill -STOP`), a killed KITT LINK and a killed drive each stop the
   loco.
6. Later, each with its own owner approval: **several trains at once** (today one drive owns the port and
   drives one loco; two live panels need the drive to run two locos, a widening); a per-loco immediate stop
   (question 7); the Throttle window's dry-run modes moving into panels, and retiring the separate window.

## 7. Questions for the owner

1. **Default control mode:** Click (recommended: nothing changes hands by accident) or Hover?
2. **STOP ALL key:** the Pause key, plus Ctrl-C when no text box or terminal has the keyboard (recommended)?
3. **Panel lost** (no live heartbeat for 2 s, or the socket closed): the full stop sequence at once
   (recommended, Testing & Automation's proposal), or speed 0 first and Finish after 20 s?
4. **Checklist, ON and GO** stay typed in the drive's own terminal (recommended)?
5. **Several trains at once** ("throttles side by side") needs a new approval of the drive limits, because
   today one drive drives one loco. Build the side-by-side strip now with one live panel, and approve more
   than one train after the one-loco panel has run on the oval (recommended)?
6. **"On the Pi's own screen"** (section 4.3): no SSH, a local display and a local login session. Enough?
7. **Per-loco immediate stop:** the panel's own stop is "Ease to 0" (momentum). Should a loco-only emergency
   stop be added later as a new allowlisted command, or is STOP ALL (track power off) the only immediate stop
   (recommended for now)?
8. **Admin re-lock during a drive:** ease to 0 and keep power on (recommended, the drive's own timers finish
   it), or the stop sequence at once?
9. **CLAUDE.md:** approve changing "never add a command path to KITT LINK's viewer process" to allow only the
   throttle panel's intents to the drive process (section 4.4)?
