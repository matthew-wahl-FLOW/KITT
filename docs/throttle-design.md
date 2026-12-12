# KITT throttle: design for review

Status: **design agreed 2026-12-10, updated 2026-12-11 (throttle debug only from admin mode). The
Throttle window is built in DRY RUN: it sends nothing.** KITT LINK itself stays view only.

## The Throttle window (dry run)

Double-click a loco in KITT LINK's loco table, or run:

```bash
python3 -m services.pi_services.throttle_gui --loco 6313
```

- **Left half:** the loco (picture, what the CSB1 last said, where it is, any automation), the three
  modes, speed and direction, sound and functions, turnouts and the interlock, debug's raw commands
  and extra locos, warnings, the EMERGENCY STOP, and a list of what would be sent.
- **Right half:** the layout, as on KITT LINK's Monitor tab, with this loco and its path ahead. It is
  read from KITT LINK's live log, so KITT LINK must be running.
- **Modes the loco can't use are greyed, with the reason.** On an automated route that's full
  control. Full control is also greyed if the password check isn't available, and DEBUG unless the
  window was opened from KITT LINK in admin mode. Every control
  stays locked until a mode is chosen; STOP and EMERGENCY STOP always work.
- **Semi-auto, for any loco** (2026-12-10): a loco on an automated route, or one running free on no
  schedule. Speed and sound only: the loco keeps its direction, and KITT keeps the turnouts and every
  safety rule. No password.
- **Semi-auto speed zones:** `automation.toml` in the layout folder lists, for each automated run, the
  blocks where speed is free. Every other block is locked, for example approaching the beer sidings.
  A free-running loco has no zones: its speed is free wherever KITT knows it is. Where a loco is
  isn't known yet (no RFID tags mapped), so its speed stays locked: the safe side.
- **YIELDING banner:** the window plans right of way from the live state (below). When the plan
  says this loco gives way, a red banner "YIELDING RIGHT OF WAY to 688 (freight): control returns
  when it has passed" appears. The only move then allowed is the one the plan gives it: into the
  bypass it is sent to, when the turnouts are already set for it (nothing sets turnouts from the
  window yet). There it holds. Slowing down and STOP always work.
- **Right of way for every move:** speeding up, starting or changing direction is refused when the
  plan does not let the loco go (giving way, no overtaking, both holding), with the plan's reason.
  Off only for the locos driven in debug with the rules switched off.
- **Reversing:** block protection checks the block the loco would actually enter. Asked to run
  against the way it is heading, the block behind it is checked. When KITT does not know which
  decoder direction is which way (no direction reported), the blocks at both ends must be clear
  (or UNKNOWN, with a warning).
- **UNKNOWN occupancy (2026-12-11):** a block with no detector, or no reading yet, may be entered
  in any throttle mode, because a person is driving. The window warns ("... whose occupancy is
  UNKNOWN ... drive at caution") in the reply and the warning list. A block known to be occupied is
  still refused in every mode.
- **HALT (2026-12-11):** when a detector reports a train where no train is accounted for (or where
  a route says no train should be, or a direction pair contradicts a train's direction), a red
  HALT banner appears and every speed-up is refused in every mode, debug with the rules off
  included. Stopping always works. Throttle debug alone may override it for the locos it drives:
  type CONFIRM and press "Override HALT for the locos driven here". The halted blocks are then
  treated as occupied, the banner stays (KITT is still halted), the override is logged and it ends
  when debug ends or a new reason halts again. Clearing the halt needs an admin: the Acknowledge
  halt button on KITT LINK's red banner, shown only in admin mode, logged in the admin audit.
- **Occupancy engine (2026-12-11):** KITT LINK runs `occupancy.py` and shares its report and the
  HALT latch in `services/data/occupancy_report.json`; the Throttle window reads it every tick
  (`--data-dir`, which KITT LINK passes). The block ahead takes its state from that report: KNOWN
  occupied (by a detector, or by logic: a train's possible span) is refused in every mode;
  UNKNOWN is allowed by hand with a warning. Without a report (KITT LINK not running) the
  right-of-way plan's own check of unaccounted detections stands in; a report older than 10 s
  counts every block as UNKNOWN and keeps its HALT. `throttle_modes.refuse_automation` is the
  check for anything automatic: every block it uses must be KNOWN clear. See
  [commissioning.md](commissioning.md) for what makes a detector trusted.
- **Release a beer train from its order (throttle debug, 2026-12-11):** when the loco is a beer train
  working on an order in the beer queue (`beer_orders.py`), throttle debug shows the warning "This beer
  train is on an order. Releasing it ends KITT's control of the order: there may be beer on the train
  or in the elevator." with a CONFIRM box and **Release train from its order**. With CONFIRM typed the
  order becomes "released mid-order" (shown in red on KITT LINK's Orders tab, "check for beer on the
  train / in the elevator") and the train is free to drive. An order someone has cancelled during a
  dispense (cancel pending) becomes cancelled instead, with the same warning: it is never put back
  in the queue. The release is logged in the beer queue's
  log and in `throttle_audit.jsonl`. In admin mode the Orders tab can then put the order back in the
  queue or cancel it. The window reads the queue (`services/data/beer_queue.json`) at most every 2 s;
  it changes only that one order. Outside throttle debug the button is not shown.
- **Semi-auto direction:** the loco runs in the direction it last reported. Until it has reported
  one, semi-auto cannot start it.
- **Debug:** extra locos can be added, and a warning appears when any moving loco heads into a block
  that is occupied, not known to be clear, or holds another driven loco. Debug alone shows a
  "Right-of-way rules" switch.
- **Password:** full control asks for the Pi login password, checked by PAM (`throttle_auth.py`,
  service `login`). After 3 wrong tries the check locks for 60 s. The password is never logged.
- **Throttle debug opens only from KITT LINK in admin mode (2026-12-11),** with typed CONFIRM and no
  password. Opened any other way (from a terminal, or from KITT LINK outside admin mode), the DEBUG
  button is greyed: "Throttle debug opens only from KITT LINK in admin mode". See "Throttle debug
  and admin mode" below.
- **Dry run:** `throttle_gui.DRY_RUN` is True. A test checks the throttle code imports no serial
  code and names no transport. Every would-be command goes to `services/data/throttle_audit.jsonl`
  marked `dry_run`. Arming is a separate change: the throttle's commands added to the allowlist,
  then the bench test below.


The goal: click a loco on KITT LINK's track plan, take control of it and drive it, in one of
three modes. This page says how, and what stays protected in every mode.

## Decisions already made (owner, 2026-12-10)

- **Debug mode overrides the software safeties**: turnout interlocks, signals, block reservations,
  the dispatcher's checks and (if switched off) the right-of-way rules. It never overrides the
  e-stop, the stop sequence or power-off on a fault. Every debug action is logged.
- **Changed 2026-12-10: no mode enters an occupied block, debug included.** Before, debug also
  overrode block protection. Now the throttle refuses speed into a block known to be occupied in
  every mode, and so do debug's raw `<t …>` speed commands. Stopping is always allowed. A loco
  whose location is not known still cannot be sped up.
- **Changed 2026-12-11: UNKNOWN occupancy.** A block whose occupancy is UNKNOWN may be entered by
  hand (semi-auto, full control, throttle debug) with a clear warning. Anything automatic
  (scheduled runs, right-of-way diverts, beer runs) needs known occupancy for every block it uses.
  A block counts as known occupied when KITT LINK's occupancy report says so OR this window's own
  newest detector reading says OCCUPIED: an old or incomplete report (every block UNKNOWN) never
  lets a train into a block a detector shows occupied.
- **New 2026-12-11: a detection no train accounts for halts everything** (see HALT above). The
  would-be action is "stop every loco" (`<!>`); track power stays on.
- **New 2026-12-10: every turnout throw needs the turnout's IR foul sensor to say it is clear**, in
  every mode, debug and raw `<T id 0|1>` commands included, and with the interlock off. The sensors
  are not fitted yet. No reading counts as fouled, so every throw is refused for now.
- **Right of way (2026-12-10):** see below. Only debug may switch the rules off.
- **Password = the Pi's own login password** (the one the terminal and `sudo` ask for). KITT keeps
  no password of its own.
- **Changed 2026-12-11: throttle debug needs admin mode, not a second password.** Typing `sudo` in
  KITT LINK's Console (admin mode) covers it; the Throttle window then asks only for typed CONFIRM.
  Full control still asks for the Pi login password.
- **Semi-auto needs no password.** It changes only the speed of a train on a set route, with every
  interlock on.
- **Switching the turnout interlock off (full control) asks for the password again.**
- **Debug's raw commands come in three tiers** (below): allowed, allowed after a second typed
  confirmation, and blocked even in debug. **Changed 2026-12-11:** anything not on the first two lists
  is blocked, and a stop latches track power off until the person types ON.
- **Testing goes bench first, then the oval** (the oval is the test track: one person), mode by
  mode, then the full layout with two people and the e-stop (below).

## Shape

```
KITT LINK (view only)  --click a loco-->  starts the Throttle window (its own process)
                                                 |
                                                 v
                                   throttle service  --SerialTransport (exclusive)-->  CSB1
                                   (checks the mode's rules, logs, deadman)
```

- **KITT LINK never writes.** Clicking a loco only starts the Throttle window with that loco
  selected. The static tests that keep the viewer write-free stay as they are.
- **One program owns the CSB1 port while driving.** The throttle service opens it through
  `SerialTransport` with `exclusive=True`, as prog_reader does. If another program (DecoderPro, a
  lap, anything else) has the port, it says who and refuses to start. Later the Pi dispatch service becomes the one
  permanent owner, and the throttle sends through it.
- **Allowlist.** Driving needs new commands in `ALLOWED_PATTERNS`: speed `<t cab speed dir>`,
  functions `<F cab fn state>`, turnouts `<T id 0|1>` and routes `</ START id>`. Each one is added
  explicitly, with a test, when you approve that mode. Debug mode adds a raw-command box that goes
  through a separate, logged path.

## Modes

| | Semi-auto | Full control | Debug |
|---|---|---|---|
| Password | none | Pi login password | none: opened from KITT LINK in admin mode, then typed CONFIRM (2026-12-11) |
| Which locos | any loco: on an automated route, or running free | a loco not on an automated route | any, several at once |
| Speed | yes (zones on an automated route) | yes | yes |
| Direction | no: the loco keeps its direction | yes | yes |
| Functions (lights, bell, horn) | yes | yes | yes |
| Route / turnouts | KITT keeps them | throw by hand | throw by hand |
| IR foul sensor must confirm a turnout clear before it moves | **always** | **always** | **always** |
| Turnout interlock (no throw under an occupied or reserved route) | on | on; off only after the password again | off |
| Block protection (never into a block known to be occupied; UNKNOWN only with a warning) | **always** | **always** | **always** (changed 2026-12-10, 2026-12-11) |
| HALT on a detection no train accounts for | **always** | **always** | **always**; may be overridden with CONFIRM for the locos driven here |
| Right-of-way rules (give way, no overtaking) | on | on | on; may be switched off |
| Signals (stop before a red) | on | on | off |
| Raw DCC-EX commands | no | no | only commands on the lists below, logged; anything else blocked; speed, turnout and route-start commands still checked |
| Times out | when you hand back | 10 min idle | 15 min, then back to full control if the Pi login password unlocked it in this window, else no mode; the same at once when admin mode ends in KITT LINK |
| E-stop button, deadman, stop on fault | **always** | **always** | **always** |

**Always on, in every mode:**
- **E-stop button:** sends `<!>`, then turns track power off. Power then stays off until the person types `ON` (Clear stop).
- **Deadman:** if the Throttle window closes, hangs or stops sending its heartbeat for 2 s, the
  service stops that loco.
- **Stop on fault:** any CSB1 track fault or overload stops driving and needs a fresh start.
- **Audit log:** each mode change, command and refusal goes to `services/data/throttle_audit.jsonl`
  with the time and the Pi user. The password itself is never logged.

## Right of way (2026-12-10, planned only)

`services/pi_services/right_of_way.py` works out, from where each train is, which way it is
heading and its train type, what each train may do next. It plans and simulates only: it sends
nothing and throws nothing. The Throttle window uses it for the YIELDING banner.

- **Priority by train type:** by default beer (shown as PRECIOUS CARGO) 1 (highest), freight 2,
  passenger 3; a loco with no type is lowest. **A beer train has beer priority only while it is on a
  delivery** (owner, 2026-12-12: "beer trains when not on assignment should revert back to freight level
  priority"). Off a delivery it ranks at the lower of the beer and freight priorities, with an admin's
  changes: normally freight's, and if an admin demotes beer below freight, beer's. A loco's own priority
  set by an admin still wins. "On a delivery" means the train is working on an open
  beer order (`beer_orders`: in progress, dispensing or cancel pending). A train sent to the parking siding
  to wait for a restock, or released mid-order, is not on one. This definition is for the owner to confirm.
  Delivery runs are not built yet, so today no beer train is on a delivery and both rank as freight. If the
  beer queue cannot be read, beer trains rank as freight (they yield rather than claim right of way). The type comes from the roster. In KITT LINK's admin
  mode (Roster tab) an admin can give a type another priority, or one loco its own priority
  (`services/data/roster_overrides.json`, audited). The Throttle window takes each loco's priority
  from the roster with those changes (`link_locos.row_priority`) and reads them again within 2 s of
  a change (2026-12-11). The change applies to the next decision; a meet already being resolved keeps
  its decision (see below).
- **Head-on:** the lower-priority train turns into the nearest free bypass between the two trains
  and holds there until the other has passed. With equal priority, the one closer to a free
  passing place gives way; if both are as close, or it can't be worked out, the lower loco number
  gives way. No free passing place between them: both hold.
- **Same direction:** no overtaking. The follower waits behind.
- **Never into an occupied block**, in every mode and with the rules off. A block whose occupancy
  is UNKNOWN may be entered only by a train driven by hand (`Train.manual`), and its plan carries a
  warning (`TrainPlan.warning`). Automatic moves, and every passing place used for giving way, need
  blocks known to be clear (2026-12-11).
- **HALT on a detection no train accounts for (2026-12-11).** A block reporting OCCUPIED that no
  train accounts for halts the plan: every train holds, nothing is thrown, and `Plan.halt` gives
  the red-banner text ("Would stop every loco (`<!>`); track power stays on"). A train accounts
  for its own block and, while it moves on, the block directly behind it through the turnouts as
  set (its tail). A train KITT has lost may explain one group of neighbouring detections; more
  groups than lost trains halt too. Blocks an admin has acknowledged are passed in `acknowledged`
  and are then plain obstacles. The admin acknowledgement itself is not built yet (placeholder).
- **A turnout moves only when its IR foul sensor confirms it clear.** Unknown counts as fouled: the
  plan then holds the train that needed the throw and says why.
- **A train KITT can't place, or whose direction it doesn't know,** blocks both ways: the others
  keep out of its block and the blocks next to it.
- **Rules off (debug only):** the locos driven in debug don't give way and may pass others, but still
  never enter a block that is not clear. Every other loco keeps its rules.
- **A stopped train is an obstacle, not a meeting:** it makes no other train give way, is given no
  next block and needs no turnout thrown. A train behind it still waits (no overtaking).
- **Passed:** two trains on the two tracks of one passing place are passing each other. Once they
  have left it, a meeting round the far side of the loop is planned as a new one.
- **A meet keeps its decision (2026-12-11).** Every plan returns the meets it is resolving
  (`Plan.meets`); the caller passes them into the next `plan()` (the simulator and the Throttle
  window do). Until both trains are clear of each other, the same train gives way on the same
  track, whatever the priorities are now, so a priority change never flips a yield or re-throws a
  turnout. The new priorities apply from the next meet, and the plan notes it. A meet is over once
  the two trains have passed each other (seen together in the passing place heading opposite ways,
  or the gap between them has grown), even while the train that gave way still stands in the bypass.
  A train whose location or heading is unknown for a moment does not end a meet: it is carried
  unchanged until both trains are placed again.
- Speed zones in `automation.toml` still apply.

With today's layout (one detector, no RFID tags, no IR sensors) nothing is known well enough for
any automatic move, so those plans hold; a loco driven by hand may go into the UNKNOWN blocks with a
warning, and no turnout can be thrown. Run a scenario on the oval without hardware:

```python
from services.pi_services import link_layout as lay, right_of_way as rw
track = lay.load_layout("kitt/layouts/oval-4x8").signals
trains = [rw.Train(6313, 1, "west_curve", "A", kind="beer"), rw.Train(688, 2, "east_curve", "A", kind="freight")]
for step in rw.simulate(track, trains, {b: rw.CLEAR for b in track.blocks},
                        {t: rw.STRAIGHT for t in ("T1", "T2", "T3", "T4")}, {t: True for t in ("T1", "T2", "T3", "T4")}):
    print(step.blocks, rw.describe(step.plan))
```

## Throttle debug and admin mode (2026-12-11)

Owner decision: throttle debug is reachable only from KITT LINK's admin mode. One `sudo` in the
Console covers it; the Throttle window then asks only for typed CONFIRM, never a second password.
Full control keeps the Pi login password. How the Throttle window (its own program) knows KITT LINK
is in admin mode, without any password being passed (`services/pi_services/admin_token.py`):

- **On entering admin mode** KITT LINK makes a random token. It writes only the token's SHA-256
  hash, the Pi user, KITT LINK's process id and an expiry to `$XDG_RUNTIME_DIR/kitt-admin-token.json`
  (`/run/user/<uid>`, a RAM folder only this user can open). The file has mode 0600 and is replaced
  in one step. The token itself is never written, logged or shown.
- **Activity** in admin mode moves the expiry on (at most every 30 s). **Leaving** admin mode (the
  Leave button, `exit`), the **15 min idle re-lock** and **closing KITT LINK** delete the file.
- **Opening the Throttle window** from KITT LINK in admin mode passes the token in the window's
  environment (`KITT_ADMIN_TOKEN`), never on the command line (other users can read command lines
  with `ps`). The Throttle window takes it out of its environment at once.
- **The Throttle window checks** the token when DEBUG is chosen, before each debug-only action (raw
  command, adding a loco, switching the right-of-way rules off, overriding a HALT, releasing a beer
  train from its order, a speed-up) and
  every 2 s. It accepts it only if the file is a plain file of this user that nobody else can read,
  names this user, has not expired, the KITT LINK process that wrote it still runs, and the hash
  matches. A tampered, missing or old token is refused.
- **When admin mode ends** while the window is in throttle debug: it logs speed 0 for every loco
  driven there (a would-be command in dry run), and says why: "Throttle debug ended: admin mode is
  not on in KITT LINK. Every loco driven here was stopped (speed 0); ...". It drops to full control
  only if the Pi login password unlocked full control in this window (and it has not been handed
  back or timed out since); otherwise to no mode, "the controls are locked. Full control needs the
  Pi login password." (Debug itself asks no password, so leaving it must not hand anyone full
  control.) A HALT override made in debug ends with it: the next debug session needs its own
  CONFIRM. The audit log gets `debug ended`.
- **No valid token** (opened from a terminal, from KITT LINK outside admin mode, or after admin mode
  ended): the DEBUG button is greyed with "Throttle debug opens only from KITT LINK in admin mode".
- Admin mode's 15 min idle timer counts activity in KITT LINK only. Driving in the Throttle window
  does not keep admin mode on, so a long throttle debug session ends when KITT LINK re-locks
  (touch KITT LINK, for example type `status` in the Console, to keep it on).

## Password check

The service asks PAM (the Pi's own login system) to check the password of the user who is logged
in on the Pi desktop. It uses `libpam` through Python's standard `ctypes`, so nothing is
installed. Wrong passwords: after 3 failures the prompt locks for 60 s. A successful unlock lasts
until the mode times out (above) or the window closes.

## Semi-auto: taking over a scheduled train

The scheduled route keeps the turnouts; you control only the speed. How the handover works depends
on who drives the route:

- **A route the Pi drives (dispatcher or orchestrator):** the Pi stops sending speed for that train
  while you hold it, and resumes from your speed when you hand back. Clean, per train.
- **An EX-RAIL sequence on the CSB1 (the lap test today):** EX-RAIL's `</ PAUSE>` stops every
  loco and every sequence, not just one. A per-train handover needs the sequence itself to check a
  "manual" latch. I'd add that to the beer delivery sequence when it is written.

## Debug: raw DCC-EX commands

**Hardened 2026-12-11** (`docs/permission-modes.md`, gaps 1 and 12-15): the box sends only commands
on the lists below. **Anything else is blocked**, never "confirm and hope". The lists were checked
against CommandStation-EX 5.6.6, the CSB1's firmware, and `tests/unit/test_throttle_raw.py` pins the
tier of every command letter it understands. Reflashing cannot happen through a DCC-EX command (it
goes through the USB bootloader with a separate tool). Every command, refused or sent, goes in the
audit log.

The CSB1 reads a command as its letter and then the parameters split on any run of spaces, so
`<t  6313 50 1 >` is the same command as `<t 6313 50 1>`, and `<!R>` the same as `<! R>`. The window
checks every command in that form and sends that form. Only plain ASCII is accepted: Python would read
other scripts' digits as numbers, the CSB1 would not.

**Allowed (logged):**
- driving and functions: `<t …>` and `<F cab fn 0|1>`, **only for a loco driven in this window** (the
  window's own or one added with "Also drive this loco"), so leaving debug stops it. Stopping any
  loco (`<t cab 0 dir>`) always works. Speed still goes through block protection, the HALT and right of way;
- stop: `<!>`;
- turnouts: `<T id 0|1|T|C|X>`, refused unless the turnout's IR foul sensor confirms it clear;
- routes: `</ START id>`, refused when the route sets turnouts (every route in today's sketch does),
  sends a loco out (SENDLOCO), or is not in the flashed sketch; `</ PAUSE>`, `</ KILL ALL>`, `</ KILL n>`;
- track power off: `<0>`, `<0 MAIN>`, `<0 PROG>`, `<0 A-H>`;
- reads: `<s>`, `<R>`, `<V cv value>`, `<Q>`, `<c>`, `<#>`, `<=>`, `<T>`, `<S>`, `<Z>`, `</>`, `<J x>`,
  `<D CABS>`, `<t cab>`, `<! Q>`.

**Allowed after a second typed confirmation** (the window shows what the command does and asks you
to type CONFIRM):

| Command | What it does |
|---|---|
| `<1>`, `<1 MAIN>`, `<1 PROG>`, `<1 A-H>` | Track power on. **Refused while a stop is latched** (below) |
| `<! P>` | Locks the CSB1's e-stop: every loco stops, but the CSB1 keeps each loco's speed and resumes it when the lock is released, which only `<! R>` from a laptop does. So the window sends `<!>` right after it, which sets every stored speed to stop |
| `<C RESET>` | Reboots the CSB1: power drops, every sequence stops |
| `<= X MAIN>`, `<= X PROG>`, `<= X OFF>`, `<= X NONE>` | Changes what a track output is |
| `<w cab cv val>`, `<b cab cv bit val>`, `<W cv val>`, `<B cv bit val>` | Writes a decoder CV, **except** the protected CVs below. On the main (`w`, `b`) only for a loco driven in this window (cab 1-10239: the CSB1 does no check, so cab 0 would write every loco and a negative or wrapped cab another decoder's CV). CV 1-1024, value 0-255 (0 or 1 for a bit), bit 0-7; anything else is blocked, because the CSB1 takes a CV above 1023 modulo 1024 (CV 1025 would write CV1) and a number can equal a keyword's hash (`<W -25345 3>` is `<W CONSIST 3>`) |

**Blocked, even in debug:** do these deliberately from a laptop or DecoderPro, not from a throttle window.

| Command | Why |
|---|---|
| `<e>`, `<E>` | Erases the CSB1's stored settings; saves current definitions permanently |
| `<= X DC …>`, `DCX`, `DC_INV`, `BOOST…`, `EXT`, `AUTO`, `INV`, `MAIN_INV`, `MAIN_AUTO` | Any track mode other than MAIN, PROG or off: DC runs every loco uncontrolled |
| `<1 JOIN>` | Joins the programming track to the main: PROG goes live at full power |
| `<! R>` | Releases the CSB1's e-stop lock |
| `<a …>`, `<A …>`, `<M …>`, `<P …>` | Accessory or raw DCC packets: they can drive any loco or move any points with no check |
| `<z …>`, `<Z n …>`, `<D SERVO/ANOUT/HAL/TT …>`, `<o …>`, `<I …>` | Drive pins, servos, outputs or a turntable directly: points can move with no IR foul check |
| `<T id>`, `<T id …definition…>`, `<S id …>` | Delete or define turnouts and sensors: the IR check or a block's detector would then read the wrong thing |
| CV writes to CV 1-8, 17-25, 29, 65-95; `<W addr>` | Address, consist address and functions (CV20 extends the consist address: a loco in a consist ignores its own speed packets), direction, speed steps and speed table, trims, momentum, decoder reset |
| `<m …>` | Changes a loco's momentum: a stop could then coast |
| `<- …>`, `<^ …>` | Forget a loco (its speed stops being refreshed); make or break a consist |
| `</ START cab id>` | Starts a sequence driving a loco with no block protection, HALT or right-of-way check |
| `</ RESUME>`, `</ FREE n>`, `</ FREEALL>`, `</ LATCH n>`, `</ UNLATCH n>`, `</ RESERVE n>` | Let waiting EX-RAIL sequences go on (they can throw turnouts with no IR foul check), or reserve a block only a blocked FREE could release |
| `</ RED/AMBER/GREEN n>` | Sets a signal by hand |
| `<+ …>` | WiFi/AT passthrough to the radio module |
| `<t …>`, `<T id x>`, `</ START …>`, CV writes in a form the throttle cannot parse | Cannot be checked |
| anything else | Not on the throttle's list of commands it can check |

**A stop latches the power off.** The EMERGENCY STOP button, or a raw `<!>` or `<! P>`, stops every
loco and turns track power off (`<0>` follows, as from the button), and latches a stop in the window:
no speed above 0 (slider or raw) and no raw power-on is sent until the person types `ON` under
EMERGENCY STOP and presses **Clear stop** (a fresh start). Stopping always works. After a `<! P>` the
window also asks for no speed while the CSB1's e-stop lock may be on (the lock keeps any speed asked
for and resumes it on `<! R>`), until it is released from a laptop and the window is opened again.
**Known limit:** the window keeps the stop latch and the e-stop lock only while it is open. A new
window starts without them, so check the layout (and send `<! R>` from a laptop if `<! P>` was used)
before driving from a reopened window. Keeping them across windows comes with the deadman, which
runs outside the window (`docs/permission-modes.md`, step 8). The latch and its clearing go in the audit. The stop on
a CSB1 fault, when it is built, will set the same latch.

## Testing

The oval is the test track, so one person may run these tests on it (`docs/SAFETY.md`). Each
step is written down with its expected result, like `docs/lap-test.md`, and a step is passed only
when the result matches.

1. **Bench, track power off.** The throttle opens the port and sends commands, but nothing can
   move. Checks: the CSB1 accepts each allowed command; the confirmation tier asks; the blocked tier
   is refused before anything is sent; the audit log has every line; a wrong password locks after 3.
2. **The oval, one person, one mode at a time:**
   - **Semi-auto:** start a lap, take it over, slow down, stop, hand back.
   - **Full control:** drive 6313, use lights, bell and horn; try a turnout throw the interlock
     refuses; switch the interlock off (password again) once real turnouts are fitted.
   - **Debug:** opened from a terminal, DEBUG is greyed; opened from KITT LINK in admin mode it needs
     only CONFIRM; a blocked command is refused; a confirmed one needs CONFIRM; the 15 min timeout
     returns to full control (only if full control was unlocked with the password in this window
     first; otherwise no mode); leaving admin mode in KITT LINK (Leave button) stops the locos driven
     in debug within 2 s, with the same fall-back.
3. **In every mode, before it counts as working:**
   - the e-stop button stops the loco and turns track power off;
   - closing (or killing) the Throttle window stops the loco within 2 s (the deadman);
   - a track fault stops driving and needs a fresh start.
4. **Full-size layout:** two people and an e-stop within reach, only after the oval passes.
