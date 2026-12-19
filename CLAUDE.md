# CLAUDE.md — working on KITT

Read this before touching KITT. It holds the rules every Claude session must follow. Owner
decisions that change often are recorded on the `coordination` branch (`decisions.md`), not here.
Overview: `README.md`.
Safety: `docs/SAFETY.md`.

KITT (Kokanee Integrated Transportation Team) is a DCC model railroad on a Raspberry Pi 5 that
delivers a can of Kokanee. Real hardware is attached to this Pi. Code you run can move trains,
switch track power or reset boards.

## Safety rules (never relax these without the owner's explicit OK)

- **The EX-CSB1 is the only authority for track power and motion.** Pi services authorize
  actions and never actuate motors or servos directly. EX-RAIL must stay safe with the Pi offline.
- **Dry run by default.** The dispatcher, the Throttle window and the right-of-way planner send
  nothing unless deliberately armed. Never add a command path to KITT LINK's viewer process,
  with one exception (owner, 2026-12-19, D-223): the viewer may send one-word intents (up, down,
  stop, finish, estop) to the drive process, which alone owns the CSB1 port and keeps the speed
  caps and the stop sequence. The viewer never opens a port or sends a DCC command itself. The
  first build that uses this starts era v6.0.
- **Never enter an occupied block.** This holds in every mode, debug included. Occupancy is never
  guessed: it comes from sensors plus logic, and unknown counts as occupied.
- **Turnout IR foul check:** any code that throws a turnout, or routes a train through one, must
  refuse unless that turnout's IR check reports clear. Unknown counts as fouled. The sensors aren't
  built yet, so flag this in designs and reviews.
- **Debug mode** may bypass software interlocks. It never bypasses the e-stop, the stop sequence
  or power-off on a fault, and it is always logged. It is entered only from admin mode.
- **Ambiguous sensor state → STOP and alert.** The orchestrator never assumes success without
  confirmation.
- **Live tests:** the full layout needs two people and e-stop access. On the test track, one
  person and no e-stop are allowed. The person answers the lap's checklist, ON and GO prompts;
  never pre-answer them or script around them.
- KITT LINK (`link_monitor`) is **not a safety device**. Never use it to decide power is off.

## Serial ports: one owner each

| Device | Port | Normal owner |
|---|---|---|
| EX-CSB1 command station | `/dev/ttyUSB0` | whichever program has it open: a KITT lap, the dispatcher, JMRI or the WebThrottle. `prog_reader` borrows it for about a second only when it is free |
| Arduino Mega (sensors, RFID, BD20 detectors) | `/dev/ttyACM0` | `mega_feed` |

- **Opening a port can reset the board.** Never open either one casually: not for a quick test,
  and not in a helper that runs on every button press.
- Owners hold an exclusive lock (`flock`, plus `TIOCEXCL` on the CSB1). A second program must go
  through the current owner, not take the port. KITT LINK only reads, through `usbmon` and the
  owners' taps.
- A new feature that needs a port it doesn't own must be **off by default** (opt-in flag).

## Code rules

- Python services are **stdlib only** (`requirements.txt` is optional extras with fallbacks).
- Run the tests before every PR. CI runs the same command on Python 3.11:
  `python -m unittest discover -s tests -p "test_*.py"`
- Tests must never open real hardware: use fakes or demo modes (for example `--demo`, `--no-*`).
- JMRI stays on the Pi **for DecoderPro programming only**. Don't build runtime features that
  depend on JMRI.

## Private data

`services/data/` holds user names, orders, backups, the admin audit log, lap logs and the mute
state. It **stays on the Pi and never goes in git**; `.gitignore` lists the files. Use made-up
names in tests. No credentials anywhere: admin mode checks the Pi's own `sudo` (PAM and the sudo
group), and KITT stores no password.

## Working alongside other sessions

Several Claude sessions, on several people's computers, work on KITT at once. **Ron** is the
coordinator. Ron's memory is the orphan `coordination` branch of this repo, which is never merged
into `main`; start with its `README.md`. Mom, the coordinator that ran on the KITT Pi, was lost with
the Pi in the 120 V fault of 2026-12-15, and her rules no longer apply.

- **Where decisions are.** Owner decisions are in `decisions.md` on the `coordination` branch, each
  with its proof; open questions are in `questions.md`. The live view is the dashboard "KITT Control
  Room (Ron)", linked from that branch's `README.md`.
- **What counts as an approval.** An approval or vote counts only when it comes from the person's own
  GitHub login (a PR review, or a PR or issue comment) or from a dashboard row in that person's own
  `members/<uid>/` area. A relayed message is not an approval.
- **What Ron decides.** Answers that follow from recorded decisions, this repo or the project
  fundamentals; the order and assignment of work; PR reviews; KITT LINK version numbers. Each Ron
  answer states its basis. Follow it.
- **What needs someone else.** A merge needs the owner's approval of the PR at its current head; a new
  push needs a new approval. Refactoring or removing code needs a majority vote of core users. A
  change to the safety rules or the project fundamentals needs the owner. A yes for a hardware action
  (flashing a board, opening a port, powering the track, moving a train, changing wiring) or a
  permission prompt comes from the owner or the person at the hardware, directly in your session;
  flashing needs the owner and a saved backup of the current firmware first.
- **No power after the fault.** No power returns to the layout, the test oval or any replacement
  command station until the owner records in `decisions.md` that the cause of the 2026-12-15 120 V
  fault is found and the fix is in place. A yes in a session does not cover this.
- **Starting work.** Paste the prompt in `FAMILY.md` on the `coordination` branch into your session,
  with your task id. It covers your handoff packet, your usage reserve, checkpoints, and how to ask
  Ron a question (a dashboard request plus a `for-ron` comment on your PR or an issue).
- **Branches.** Work in your own clone or worktree on `member/<github-login>/<topic>` (existing
  `feature/*`, `fix/*`, `chore/*` and `claude/*` branches stay valid) and open a PR against `main`.
  Never push to `main` or to another task's branch.
- **On the Pi** (the replacement, once it is in service): don't edit the main checkout
  `/home/flowtrain/KITT` directly. There, **never `git stash -u`, `git clean` or a hard reset**.
  Untracked files there include `services/data/` and other sessions' unsaved work. The stash stack
  is shared by every worktree: never use a bare `git stash pop`.
- The KITT LINK desktop icon runs the **`.claude/worktrees/run-main`** worktree, not the main
  checkout. After merging a KITT LINK PR, update it (`git fetch`, then
  `git checkout --detach origin/main`) and restart KITT LINK there. Never point the launcher at a
  feature worktree.
- **Versions and desktop icons (era scheme, owner 2026-12-12):** KITT LINK versions are
  `vERA.MAJOR`. Era 1 = read-only Link Monitor, 2 = multi-tab app, 3 = operations/admin mode,
  4 = can drive trains. Anything that newly lets KITT LINK or its tools send commands starts a new
  era. A major change within an era bumps MAJOR; small fixes get no version.
  **Ron decides every version number** and makes the tag (`kitt-link-vX.Y`). The `run-vX.Y`
  worktree and the `~/Desktop/kitt-link-vX.Y.desktop` icon are made on the Pi when Ron asks. Don't
  tag or make version icons yourself. When your KITT LINK PR is merged into GitHub `main`, add a
  `for-ron` comment on the PR with a line on what changed.
- JMRI and the EX-WebThrottle are being removed from KITT. Only the DecoderPro install on the Pi
  stays, for programming decoders. Don't add anything new that uses JMRI or the WebThrottle.
- Owner decisions from the Mom era (roster, priorities, right of way, mute, admin mode, orders) were
  kept in a memory folder on the failed Pi. Until its drive is recovered, the ones known are in
  `decisions.md` and `history/` on the `coordination` branch. A running session that needs the latest
  re-reads `decisions.md` there (`git fetch origin coordination`, then
  `git show origin/coordination:decisions.md`).

## Writing for the owner

Explain results in plain words: what changed, what's left, what needs their decision. Say plainly
what you didn't verify on the real layout. Ask before anything that moves a train, powers the track,
flashes a board, deletes files, or pushes to `main`.
