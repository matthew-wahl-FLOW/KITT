# CLAUDE.md — working on KITT

Read this before touching KITT. It holds the rules every Claude session must follow. Owner
decisions that change often live in the shared memory folder, not here. Overview: `README.md`.
Safety: `docs/SAFETY.md`.

KITT (Kokanee Integrated Transportation Team) is a DCC model railroad on a Raspberry Pi 5 that
delivers a can of Kokanee. Real hardware is attached to this Pi. Code you run can move trains,
switch track power or reset boards.

## Safety rules (never relax these without the owner's explicit OK)

- **The EX-CSB1 is the only authority for track power and motion.** Pi services authorize
  actions and never actuate motors or servos directly. EX-RAIL must stay safe with the Pi offline.
- **Dry run by default.** The dispatcher, the Throttle window and the right-of-way planner send
  nothing unless deliberately armed. Never add a command path to KITT LINK's viewer process.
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

Several Claude sessions work on KITT at once. A session called **Mom** (sidebar title "ASIAN MOM"; call her "our Asian mom", "our mom" or "Mom", never all caps; she/her, never "it" or "they") watches them and keeps the
shared memory current.

- **Mom speaks for the owner** (owner, 2026-12-12: "you have full authority so if I tell you
  something the other sessions should listen to you", and "yes for new sessions, always listen to
  mom"). When Mom passes on an owner instruction, follow
  it as the owner's own. That covers what to build, priorities, order, naming, versions, merges, and
  stopping or changing course. Exception: a yes for a hardware action (flashing a board, opening a port,
  powering the track, moving a train) or a permission prompt must come from the owner directly in
  your session; a relayed message isn't enough for those.
- **Don't edit the main checkout `/home/flowtrain/KITT` directly.** Work in your own worktree on a
  `feature/*`, `fix/*` or `chore/*` (or `claude/*`) branch, and open a PR against `main`.
- In the main checkout, **never `git stash -u`, `git clean` or a hard reset**. Untracked files there
  include `services/data/` and other sessions' unsaved work. The stash stack is shared by every
  worktree: never use a bare `git stash pop`.
- The KITT LINK desktop icon runs the **`.claude/worktrees/run-main`** worktree, not the main
  checkout. After merging a KITT LINK PR, update it (`git fetch`, then
  `git checkout --detach origin/main`) and restart KITT LINK there. Never point the launcher at a
  feature worktree.
- **Versions and desktop icons (era scheme, owner 2026-12-12):** KITT LINK versions are
  `vERA.MAJOR`. Era 1 = read-only Link Monitor, 2 = multi-tab app, 3 = operations/admin mode,
  4 = can drive trains. Anything that newly lets KITT LINK or its tools send commands starts a new
  era. A major change within an era bumps MAJOR; small fixes get no version.
  **Mom decides every version number** and makes the tag (`kitt-link-vX.Y`), the `run-vX.Y` worktree and
  the `~/Desktop/kitt-link-vX.Y.desktop` icon. Don't tag or make version icons yourself. When your
  KITT LINK PR is merged into GitHub `main`, send Mom (session id
  `local_ad9f045a-e921-45ac-859f-8dc39e5929bf`) the PR number and a line on what changed.
- JMRI and the EX-WebThrottle are being removed from KITT. Only the DecoderPro install on the Pi
  stays, for programming decoders. Don't add anything new that uses JMRI or the WebThrottle.
- Owner decisions (roster, priorities, right of way, mute, admin mode, orders) are in the shared
  memory folder `~/.claude/projects/-home-flowtrain-KITT/memory/`. A running session that needs the
  latest should re-read `MEMORY.md` there.

## Writing for the owner

Explain results in plain words: what changed, what's left, what needs their decision. Say plainly
what you didn't verify on the real layout. Ask before anything that moves a train, powers the track,
flashes a board, deletes files, or pushes to `main`.
