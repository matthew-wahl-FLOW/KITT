# Permission modes: ADMIN and DEVELOPER (design for review)

Status: **design approved 2026-12-11 (PR 55).** Step 2 of section 7 is built (PR 65). On 2026-12-12
the owner changed the Console words: `admin` enters admin mode and `dev` enters developer mode (see
"Owner answers (2026-12-12)"). The rest is built in the PRs of section 7.

The owner's request (2026-12-11): *"figure out how we can split the permission of admin / debug
into an admin mode and developer mode. admin should be able to change certain things, while
developer should have full reign and ability to turn off essentially all safe guards etc."*

## Owner answers (2026-12-11)

| Q | Question | Answer | What it changes here |
|---|---|---|---|
| 1 | Keep the e-stop, stop sequence, power-off on a fault, deadman and audit on in developer mode? | "I trust your judgement" | Kept: N1-N5 stay on in every mode |
| 2 | May developer mode drive into a block known to be occupied? | "yes but by default no. requires a password if user trying to do that. only ask once per session" | New developer switch X13, ON by default; switching it off asks the Pi password (D2) |
| 3 | May developer mode throw points without the IR foul check? | "same as 2" | New developer switch X14, same rule (D6) |
| 4 | May developer mode widen the allowlists or the drive limits? | "yes but make this its own PR if you think thats better"; asked which "yes" meant: "Yes, in its own PR" | Developer mode may widen them (N6, N7, D8, D11). Built in its own PR, designed and approved on its own (section 7) |
| 5 | How is developer mode entered? | "dev then password. same as admin." | `dev`, then the Pi password, with the same check as admin (PAM `sudo` + the `sudo` group). No `kitt-dev` group, no required reason (4.2) |
| 6 | Developer motion switches on the test track only? | "both. only test track exists but allow for full track" | Allowed on both. The full layout keeps its two-person and e-stop checklist (D7, N12) |
| 7 | Release a beer train from its order: admin? | "elaborate please"; after the explanation: "Developer" | Stays with throttle debug, now developer mode (A7 → X15, D12) |
| 8 | Full control also needs the `sudo` group? | "yes. that fine regarding the password comment." | A10, D13 decided. The second password at `dev` (reversing "no second password" for debug) is accepted (D9) |
| 9 | Commissioning recorded in developer mode? | "elaborate on this please"; after the explanation: "detector commissioning in developer mode" | Developer, with a strict audit line (X12, D15) |

**One password per developer session for the two hard switches (Q2, Q3).** Read as: the first
time in a developer session that someone switches off X13 or X14, the Pi password is asked; after
that, both may be switched off and on again until developer mode ends without asking again. Each
flip is still logged. A new developer session asks again. This is separate from the password typed
at `dev`. Rows of sections 3 and 6 that the nine questions did not cover keep the recommendation
unless the owner marks them.

## Owner answers (2026-12-12): the Console words

Passed on by Mom: *"if it hasn't been done, instead of sudo in the console revise to 'dev'. permissions
etc remain the same."* Asked which word enters which mode, the owner answered:

- *"admin for admin, dev for sudo mode. admin mode we just want to be able to make light changes. dev
  allows for bigger permissions - essentially free reign."*
- *"admin enters admin. dev enter developer mode. can access dev from console while in admin mode or
  regular mode."*

So:

- **`admin`** enters admin mode. It replaces `sudo` (now an unknown command). The password, PAM
  service `sudo`, the `sudo` group check, the lock and the audit are unchanged. Built in the PR that
  made this change.
- **`dev`** enters developer mode, typed in normal mode or in admin mode, then the Pi password (4.2).
  (A first developer mode was built the same day, with the Test & routes move below; before that, `dev`
  only said it was not built yet.)
- This replaces Q5's "`dev` typed from admin mode": developer mode no longer needs admin mode first.

**The Test & routes tab moves to developer mode** (owner, 2026-12-12, passed on by Mom: *"have someone
start making admin mode lose the test lap tab. shoudl only be in dev mode"*). The Test & routes tab and
everything on it that starts or answers a lap (Run supervised test lap, Run this route, the lap's
terminal, pins) are shown and usable only in developer mode; the future Drive button (A4) goes there
too. STOP LAP is never hidden: while a lap runs the tab stays shown in every mode, and after the lap
ends it stays until the person leaves the tab. This needed a first, minimal developer mode, built in
the same PR: `dev` and the password (4.2), the banner, `exit`, the 10 min idle and 60 min limits and
the audit lines. It turns on no developer switch. Throttle debug still opens from admin mode until
step 5. The other lap work that assumes developer mode (PR 134, a throttle test lap; PR 135, the LIVE
TEST light; section 8, several laps at once) builds on this.

## In short

- **Three levels, each adding to the one below.** Normal (everyone at KITT LINK), Admin, Developer.
  Nothing visible at a lower level disappears at a higher one (owner, 2026-12-11).
- **Admin runs KITT.** It edits records (users, totals, roster, backups), runs the approved lap and
  drive, clears a HALT and sorts out orders. **Admin bypasses no safeguard.**
- **Developer is admin plus switches.** It is today's throttle debug and a few more items. Developer
  mode turns nothing off by itself: it shows a switch for each software safeguard it may lift. Each
  switch starts ON, each flip is logged before it takes effect, and every switch goes back ON when
  developer mode ends.
- **A short list stays on in every mode** (section 5): the e-stop, the stop sequence, power-off on a
  fault and no power-on after one without a fresh start, the deadman, the audit log, the raw commands
  outside the throttle's explicit list, and "nothing automatic on UNKNOWN or into an occupied block".
  The transport allowlists and the approved drive limits stay as they are until the PR that lets a
  developer widen them (Q4) is designed and approved.
- **Two hard switches** (owner, 2026-12-11): developer mode may drive a loco by hand into a block known
  to be occupied (X13) and throw points with no IR foul check (X14). Both are ON by default; switching
  either off asks the Pi password once per developer session. Neither ever applies to anything
  automatic.
- **Before developer mode exists, the raw-command box must be tightened** (gaps 12-15): today any
  command it does not recognise can be sent after CONFIRM, and several of those defeat the "never"
  list. That is the first build step (section 7).

**What the modes can and cannot protect against.** Every mode check lives in KITT LINK and the
Throttle window. Anyone with a shell on the Pi as the same user can run `lap_scheduler supervised`
directly, edit a file in `services/data`, or change the code. So the modes protect against mistakes
and casual use at the KITT LINK screen, and they leave a record of deliberate choices. They are not
a security boundary; the Pi login is. That is why the "never" list must live in code (constants with
pinned tests), not behind a mode check.

## 1. Words used here

- **Safeguard:** a software or hardware check that stops KITT from doing something unsafe.
- **Bypass:** a deliberate, logged switch that lifts one safeguard for a limited time and scope.
- **Live / dry run:** live sends commands to the CSB1. Dry run only records what would be sent.
  Today the **only live sender is the supervised lap**. The Throttle window, the dispatcher, the
  right-of-way engine and the occupancy HALT are dry run or advisory. The supervised drive is armed
  on branch `feature/supervised-drive-arm` (d2dadce, not merged), which makes it the second live
  sender once merged.
- References are `file:line` on origin/main 692b840, under `services/pi_services/` unless another
  folder is named. The supervised drive is on branch `feature/supervised-drive-arm` (not merged);
  it is still changing, so it is cited by constant names with line numbers from d2dadce.

## 2. Inventory: what exists today

### 2.1 How admin mode works today

| Part | Where | Today |
|---|---|---|
| Enter: `sudo` typed in the Console (not in `help`); `admin` since 2026-12-12 | `kitt_admin.py:561-570`; hidden from help `:317-327` | Group checked first (`:130-132`); a user outside it is refused without a password prompt |
| Authentication | `kitt_admin.py:71-85`; `PAM_SERVICE="sudo"` `:52`, `ADMIN_GROUP="sudo"` `:53`; `throttle_auth.py:67-97` (PAM), `:104-118` (group) | The Pi decides. KITT stores no password |
| Wrong passwords | `throttle_auth.py:25-26`, `Gate` `:121-149` | 3 wrong, then locked 60 s. In memory only: a KITT LINK restart clears it |
| Idle re-lock | `IDLE_S` `kitt_admin.py:54`; `check_idle` `:139-147`; polled from the GUI tick `link_monitor_gui.py:3929` | 15 min without activity |
| Leave | `exit`/`leave` `kitt_admin.py:572-575`; Leave button `link_monitor_gui.py:3364-3372`; closing KITT LINK `:4155` | All go through `AdminSession.leave` `kitt_admin.py:195-202` |
| On screen | purple banner `link_admin.py:98-103`, widget `link_monitor_gui.py:1416-1432`; prompt `kitt#` `kitt_admin.py:343-344` | `ADMIN MODE · user · re-locks after 15 min idle (N min left)` |
| Admin tabs | `link_admin.py:37`, `:48-51` | Test & routes, Users & totals, Roster. Test & routes stays shown while a lap runs (`link_monitor_gui.py:3286-3290`) |
| Proof for the Throttle window | `admin_token.py` (hash in `$XDG_RUNTIME_DIR/kitt-admin-token.json`, 0600, pid and expiry checked `:130-150`); passed in `KITT_ADMIN_TOKEN` `link_monitor_gui.py:1795-1798` | Re-checked every 2 s (`CHECK_S` `admin_token.py:43`) and before each debug action |
| SSH | (none) | **Nothing refuses SSH or X forwarding** for admin mode |
| Audit | `services/data/admin_audit.jsonl` (`kitt_admin.py:51`, `:242-257`) | `admin_on`, `admin_off` (with reason), `admin_refused`, `admin_wrong_password`, and every admin change. Secret-looking keys dropped |

### 2.2 Privileged actions and who can use them today

| # | Action | Where | Who today | Logged |
|---|---|---|---|---|
| P1 | Add user (Users & totals) | `link_monitor_gui.py:3169-3171`, dialog `:1125-1157` | Admin | admin audit, change undone if the line can't be written (`kitt_users.py:205-213`) |
| P2 | Rename, delete, correction | `link_monitor_gui.py:3067-3110` | Admin (behind Edit, re-checked after each question) | admin audit, strict |
| P3 | Backup now, restore | `link_monitor_gui.py:3112-3145` | Admin | admin audit (`kitt_backup.py:209`, `:283`, `:300`) |
| P4 | Roster: type, own priority, type priorities | `link_monitor_gui.py:3248-3268`; `link_locos.py:334`, `:413`, `:445` | Admin | admin audit, undone on failure (`link_locos.py:392-401`) |
| P5 | Start the supervised lap (any roster loco) | `link_monitor_gui.py:3448-3489`, check `:3451`; command line `link_debug.py:52-68` | Admin | lap log only; **no admin audit line** |
| P6 | Type into the lap's terminal (checklist, ON, GO) | `link_admin.py:57-65`; `link_monitor_gui.py:3311`, `:4064-4073` | Admin | not logged (the lap logs its own answers) |
| P7 | Pin / unpin routes | `link_monitor_gui.py:3423-3437` | Admin | not logged |
| P8 | Acknowledge a HALT | `link_monitor_gui.py:3332`, `:3347-3360`; `occupancy.py:1161-1181` | Admin | admin audit, written first (strict) |
| P9 | Put a released order back in the queue | `link_monitor_gui.py:1013-1038` | Admin | admin audit first (strict) |
| P10 | Throttle debug (and everything in 2.3 marked "debug") | `throttle_modes.py:71-77`; `throttle_gui.py:613-642` | Admin + typed CONFIRM | `throttle_audit.jsonl` (best effort) |
| P11 | Release a beer train from its order | `throttle_gui.py:275-295`; `beer_orders.py:661-688` | Throttle debug + CONFIRM | queue log (strict), throttle audit (best effort) |
| P12 | Full control in the Throttle window | `throttle_auth.py:24` (PAM service `login`); `throttle_modes.py:95` | **Any Pi user with their own password: no group check** | throttle audit |
| P13 | Turnout interlock off in full control | `throttle_gui.py:743-755` | Full control + password again | throttle audit ("interlock off") |
| P14 | STOP LAP | `link_monitor_gui.py:3518-3529`; `link_debug.py:131-149` | Everyone, on purpose | not logged by KITT LINK (the lap logs its stop) |
| P15 | MUTE | `link_monitor_gui.py:3552-3564`; `kitt_mute.py:36`, `:66`, `:119` | Everyone | `mute_state.json`; not audited |
| P16 | Order, cancel an order, big-order answer | `link_monitor_gui.py:1000-1011`, `:1040-1044`; `beer_orders.py:586-606` | Everyone | queue log, change undone if the line can't be written (`beer_orders.py:427-438`) |
| P17 | Semi-auto | `throttle_modes.py:87-94`, `:116-120` | Everyone, no password | throttle audit |
| P18 | Lap from a terminal, incl. `--checked` | `lap_scheduler.py:627-690`, `:770` | **Anyone with a terminal at the Pi** (only a tty is required, `:628-629`) | lap log |
| P19 | `kitt_backup --restore` / `--now` from a terminal | `kitt_backup.py:309-338` | Anyone with a terminal | admin audit as `terminal (<user>)` |
| P20 | Dispatcher `resume()` after its own HALT | `dispatcher.py:383-395` | Any caller: no user parameter | Python log and in-memory events only |
| P21 | Occupancy: confirm a block clear by eye, place or drop a train | `occupancy.py:1214-1278` | Admin by design, **but no UI calls them yet** | returns an audit record |

### 2.3 Safeguards and who can bypass them today

| # | Safeguard | Protects against | Where | Live? | Bypass today | Logged |
|---|---|---|---|---|---|---|
| S1 | Hardware e-stop / pulling track power | everything | layout wiring; procedure `docs/lap-test.md:381-396` (marked unverified) | hardware | nobody (required on the full layout only, `docs/SAFETY.md`, `CONTRIBUTING.md:17-18`) | n/a |
| S2 | Transport allowlist `ALLOWED_PATTERNS` (`</ START n>`, `<Q>`, `<S>`, `<R>`) | any command not approved | `dccex_serial.py:35-40`, refusal `:84-87`, `:246-264` | live | nobody at runtime; code change + pinned test (`tests/unit/test_link_monitor.py:305-324`) | refusals to the link tap |
| S3 | Transport arming `arm_live=False` | sending by accident | `dccex_serial.py:171`, `:199-203`, `:253-255` | live | any caller passing `arm_live=True`; the supervised lap hard-codes it (`lap_scheduler.py:680-682`) | n/a |
| S4 | Lap's exact command set (`SupervisedSerialTransport`) | anything outside the lap's plan | `dccex_serial.py:341-357`; `supervised_lap.py:124-146`, `:162` | live | nobody at runtime; pinned tests (`tests/unit/test_supervised_lap.py:634-787`) | link tap |
| S5 | Supervised drive limits: 6313 only, forward, cap 24, test track, no SSH, no `--checked` | widening the 2026-12-11 approval | branch `feature/supervised-drive-arm` (d2dadce): `supervised_drive.py` `APPROVED`, `DRIVE_LOCO`, `SPEED_CAP` (`:94-97`), `refusal` (`:220`), remote-parent walk for sshd/tmux/screen/mosh (`:186-200`) | armed on that branch (`arm_live=True, exclusive=True`, `:1010`) | nobody; pinned test `tests/unit/test_supervised_drive.py:165` | `supervised_drives.log` |
| S6 | Lap preflight: test/full layout, second person + e-stop on full, checklist | running without the people and checks | `supervised_lap.py:428-476` | live | `--checked` answers the test-track checklist (refused on full, `:445-446`); anyone at a terminal | lap log |
| S7 | ON and GO typed gates | power or motion without a person's go-ahead | `supervised_lap.py:723-759` | live | nobody; KITT LINK lets only admin type them | lap log |
| S8 | Stop sequence (`</ KILL ALL>`, `<!>`, `</ PAUSE>`, `<0>`, `</ FREE 1>`, `<m cab 0 0>`, lights off), power-off confirmed by `<p0` | leaving a loco moving or track live | `supervised_lap.py:143`, run `:617-664`; signals `:479-507` | live | nobody | lap log, "STOP NOT CONFIRMED" `:641` |
| S9 | FaultWatch: OVERLOAD/FAULT/ALERT not cleared in 5 s, or a CSB1 restart, aborts and powers off | running on with a short or overload | `supervised_lap.py:178-238`, used `:766-779` | live | nobody | lap log |
| S10 | Throttle e-stop button (`<!>` then `<0>`); deadman 2 s; stop on fault | loco running away from a dead window | e-stop button `throttle_gui.py:838-844`, `throttle_modes.py:197`. **Deadman and stop on fault are designed only** (`docs/throttle-design.md`, "Always on"); no code exists | e-stop: dry run; deadman, stop on fault: **not built** | nobody | throttle audit |
| S11 | Drive stall watchdog 2 s, attention timer (15/20/25 s), 10 min cap | runaway on a hung program | `supervised_drive.py` `STALL_LIMIT_S` `:113`, `ATTENTION_*` `:105-107`, `SESSION_LIMIT_S` `:109` (d2dadce) | armed on the branch | nobody | drive log |
| S12 | Never into a block known to be occupied | collisions | `throttle_modes.py:367-387`; `right_of_way.py:400-412`, `:732-734` | dry run | **nobody, every mode** (owner 2026-12-10) | refusal shown; not audited |
| S13 | UNKNOWN only by hand, with a warning; automation needs KNOWN clear | guessing | `throttle_modes.py:384-386`, `:409-413`; `occupancy.py:1283-1293` | dry run | nobody (but no live program calls `refuse_automatic` yet) | warning shown |
| S14 | Occupancy HALT on an unaccounted detection | a train KITT doesn't know about | `occupancy.py:845-965`; latch `link_occupancy.py:157-159`, `:321-327` | dry run (would send `<!>`) | admin clears it (P8); throttle debug overrides it for its own locos with CONFIRM (`occupancy.py:1194-1211`; `throttle_gui.py:474-499`) | admin audit (clear); throttle audit (override, best effort) |
| S15 | Right-of-way rules: give way, no overtaking | head-on meets | `right_of_way.py:373-398`, `:597-603` | dry run | throttle debug, per loco driven there (`throttle_gui.py:443-445`, `:808-823`) | throttle audit |
| S16 | Turnout IR foul check (no reading = fouled) | throwing points under a train | `throttle_modes.py:396-398`; `right_of_way.py:747-751` | dry run | nobody, every mode. No sensors fitted, so every KITT throw is refused | refusal shown |
| S17 | Turnout interlock (turnout's block must be free) | throwing under a train | `throttle_modes.py:399-405` | dry run | throttle debug (always off there); full control with the password again | throttle audit |
| S18 | Semi-auto speed zones (`automation.toml`) | speed where it is locked | `throttle_modes.py:116-120`; `kitt/layouts/oval-4x8/automation.toml:12-19` | dry run | debug ignores zones (`throttle_modes.py:124`) | n/a |
| S19 | Raw-command tiers: allowed / CONFIRM / blocked | dangerous CSB1 commands | `throttle_modes.py:207-237`, `classify_raw` `:303-323`. **Anything not recognised goes to CONFIRM** (`:323`), not to blocked | dry run | throttle debug for allowed and CONFIRM tiers; blocked tier: nobody (but see gap 12) | throttle audit |
| S20 | Dispatcher permanent and transient refusals (P1-P7, T1-T7), live sign-off | unsafe dispatch | `dispatcher.py:207-262`, `:278-310` | live refused (no store yet) | nobody (live dispatch cannot run today) | Python log |
| S21 | One program owns the CSB1 port | two programs talking at once | `prog_reader.py:250-252` (`exclusive=True`); lap start refused while held `link_debug.py:152-160` | live | **partly enforced:** the lap does not set `TIOCEXCL` (`lap_scheduler.py:680-682`); `flock` is advisory (`dccex_serial.py:219-223`), so a non-KITT program can share the port | n/a |
| S22 | Order limits: max 24, fridge rules, never a driven beer train | wrong orders | `beer_orders.py:62`, `:255-275`, `:324-328`, `:517-548` | live (records) | nobody | queue log |
| S23 | "Logged or not done" for admin changes | changes nobody can trace | `kitt_admin.py:242-257` (`strict`); `kitt_users.py:205-213` | n/a | nobody | n/a |

### 2.4 Gaps found while taking the inventory

None of these is fixed by this design. Each is a candidate follow-up (section 7 says where).

1. **Raw `</ START 6313 201>` in throttle debug drives a loco with no checks.** It matches the
   allowed tier (`throttle_modes.py:225`). Sequence 201 sets no turnouts, so `refuse_start` lets it
   through (`throttle_gui.py:803-805`), and the loco then runs FWD with no block protection, HALT or
   right-of-way check. Dry run today, but it must be closed before debug goes live.
2. **The lap runs from any terminal without admin mode** (P18), and `--checked` skips the typed
   checklist on the test track. KITT LINK's admin gate is the only gate.
3. **Route 101 closes turnouts 1 and 2 with no IR foul check** (`kitt/ex-csb1/myAutomation.ino:104-107`),
   approved before the IR rule existed (`docs/routes.md:49-50`). The live lap also ignores the
   occupancy HALT (`supervised_lap.py` does not read it).
4. **Block protection is checked only when speeding up** (`throttle_gui.py:699`): a loco already
   running is not stopped when the block ahead becomes occupied or a HALT latches.
5. **The throttle audit swallows write errors** (`throttle_gui.py:862-863`), unlike the admin audit.
   A bypass can happen with no record.
6. **Full control needs only the user's own login password**, with no group check (P12).
7. **The admin token stays readable in `/proc/<pid>/environ`** of the Throttle window after it is
   popped from `os.environ` (same user only).
8. **Two HALT latches:** the occupancy engine's and the dispatcher's (`dispatcher.py:383-395`), whose
   `resume()` takes no user and writes no audit.
9. **Assumed turnout positions:** the Throttle window takes "closed (assumed)" as known
   (`throttle_gui.py:501-504`); KITT LINK's occupancy treats it as UNKNOWN (`link_occupancy.py:255`).
   Right of way then plans no throw and skips the IR check.
10. **Not audited:** lap starts, pins, MUTE, adding a user through an order, the token handover, and
    most throttle refusals.
11. **Docs out of date:** `docs/routes.md:47`, `:57` and `docs/link-monitor.md:225-226` say debug
    needs the Pi password (it needs admin mode + CONFIRM); `docs/throttle-design.md:160` says the
    interlock covers a reserved route (the code checks only the turnout's block); `docs/SAFETY.md`
    "ambiguous sensor state defaults to STOP" disagrees with UNKNOWN by hand (owner 2026-12-11).
12. **The raw-command CONFIRM tier defeats the "never" list.** Anything `classify_raw` does not
    recognise goes to CONFIRM (`throttle_modes.py:323`). Checked against the CSB1 firmware source
    (DCC-EX 5.6.6, `DCCEXParser.cpp`), these then go out after typed CONFIRM:
    - `<z 100>` (lowercase: the block `^<Z \d` is case-sensitive) drives a CSB1 pin directly;
    - `<D SERVO …>`, `<D ANOUT …>` move servos, i.e. points, with no IR check;
    - `<A addr val>` sends an accessory packet; `<M reg bytes>` sends any raw DCC packet, so it can
      drive any loco or throw any accessory with no block protection or IR check;
    - `</ FREEALL>` (the `FREE\b` block misses it) frees every reservation;
    - `<= A DC_INV 3>` (the `DCX?\b` block misses it) puts DC on the rails; BOOST and EXT modes too;
    - `<T 1 DCC 101 0>` rebinds turnout 1 to turnout 2's address, so the IR check reads one turnout
      and moves the other; `<S n pin pullup>` remaps a CSB1 sensor, so a block can read clear while
      occupied (occupancy comes from the CSB1's `<Q n>`, `link_layout.py:9`);
    - CV writes `<w cab 29 …>`, `<w cab 1 …>`, CV5 or the speed table change direction, address or
      what "step 24" means on the next drive. CVs are permanent;
    - `<m cab 255>` makes every speed-0 stop (deadman, STOP, leaving) coast.
    The reboot command is `<C RESET>` in 5.6.6, not the `<D RESET>` the CONFIRM list names
    (`throttle_modes.py:233`); `<C RESET>` falls to unknown-CONFIRM.
13. **Power-on is in the allowed tier.** `<1>`, `<1 MAIN>`, `<1 PROG>` go out without CONFIRM
    (`throttle_modes.py:227`), straight after the window's own E-STOP or a fault.
14. **Leaving throttle debug stops only the locos the window tracks** (`_drop_debug` →
    `_driven_cabs`, `throttle_gui.py:238`, `:405-406`). A raw `<t 645 30 1>` for a loco never added is
    not tracked (`_raw_refusal` restores `wanted` in its `finally`, `:790-793`), and neither is a loco
    running a sequence started with raw `</ START cab n>`.
15. **`</ RESERVE n>` is allowed, but the `</ FREE n>` that undoes it is blocked.** A raw reservation
    stays until a CSB1 restart, and the lap's route waits on it.

## 3. Proposed split (mark this up)

Mark each row in the last column: **OK**, or the level you want instead, or a note. Levels:
**Everyone** (no mode), **Admin**, **Developer**, **Nobody** (stays on in every mode; see section 5).
"Switch" means developer mode shows a switch that starts ON and lifts the safeguard only while it
is OFF.

### 3.1 Everyone (unchanged)

| # | Item | Proposed | Note | Owner |
|---|---|---|---|---|
| E1 | View every tab that is not an admin tab | Everyone | unchanged | |
| E2 | Order beer, cancel an order, big-order answer | Everyone | unchanged | |
| E3 | MUTE | Everyone | unchanged; add an audit line (gap 10) | |
| E4 | STOP LAP, the Throttle window's STOP and EMERGENCY STOP | Everyone | a stop must never need a mode | |
| E5 | Semi-auto (speed only, every interlock on) | Everyone | unchanged | |

### 3.2 Admin: runs KITT, bypasses nothing

| # | Item | Proposed | Note | Owner |
|---|---|---|---|---|
| A1 | Users & totals: add, rename, delete, correction, backup, restore | Admin | unchanged | |
| A2 | Roster: types and priorities | Admin | unchanged | |
| A3 | Start the supervised lap; answer its checklist, ON and GO; pins | **Developer** (owner, 2026-12-12) | moved with the Test & routes tab; STOP LAP stays for everyone; add an audit line for a lap start (gap 10) | decided 2026-12-12 |
| A4 | Start the supervised drive from KITT LINK (future Drive button) | **Developer** (with the Test & routes tab, 2026-12-12) | within the approved limits only | decided 2026-12-12 |
| A5 | Acknowledge a HALT | Admin | unchanged | |
| A6 | Put a released order back in the queue, or cancel it | Admin | unchanged | |
| A7 | ~~Release a beer train from its order~~ | moved to developer (X15) | owner chose developer, 2026-12-11 (Q7). Putting the order back in the queue or cancelling it afterwards stays admin (A6) | decided (Q7) |
| A8 | Confirm a block clear by eye, place or drop a train (occupancy) | Admin | as already designed (`occupancy.py:1214-1278`); UI not built | |
| A9 | Resume the dispatcher after its own HALT | Admin | today any caller (gap 8) | |
| A10 | Full control in the Throttle window | **Pi login password + `sudo` group** | today any user's own password (gap 6). The earlier decision stands; this only adds the group (D13) | |
| A11 | Turnout interlock off in full control (password again) | unchanged | today's decision; see D5 for whether it should move to developer | |

### 3.3 Developer: admin plus switches

Developer mode is today's throttle debug, made explicit. Each row is a switch, ON by default, in
the Throttle window (or KITT LINK where noted). It applies only to the locos driven in that window.
No switch ever applies to anything automatic (scheduled runs, right-of-way diverts, beer runs, the
lap, the drive): those keep every rule (N11). Switches that affect motion work on the test track and
on the full layout; on the full layout the first one switched off in a developer session asks the
full-layout checklist (N12).

| # | Switch / item | Proposed | Today | Owner |
|---|---|---|---|---|
| X1 | Throttle debug itself: several locos, raw-command box | **Developer** | admin + CONFIRM (D9) | |
| X2 | Raw commands, allowed tier (`<t>`, `<F>` for locos added to the window; `<T>` with the IR check; `</ START>` of routes that set no turnouts and drive no loco; `<!>`; power off; reads) | Developer | debug; power on is allowed today (gap 13) | |
| X3 | Raw commands, CONFIRM tier, **as an explicit list**: `<C RESET>`, CV writes to CVs that do not change address, direction, speed curve or momentum, `<= x MAIN/PROG/NONE>`, track power on (only with no e-stop or fault latched; see N3). Anything not on a list is blocked | Developer, CONFIRM per command | debug; unknown commands go to CONFIRM today (gap 12) | |
| X4 | Right-of-way rules off for the locos driven here | Developer, switch | debug | |
| X5 | Turnout interlock off | Developer, switch | debug skips it always | |
| X6 | Signals off (stop before a red) | Developer, switch | debug | |
| X7 | Semi-auto speed zones ignored | Developer, switch | debug ignores them always | |
| X8 | Override the occupancy HALT for the locos driven here (CONFIRM) | Developer | debug + CONFIRM (D3) | |
| X9 | Edit layout settings from KITT LINK (speed zones and other `kitt/layouts/*` settings) | Developer, when built | not built; done by editing files today | |
| X10 | See the Cirkitt Designer tab (wiring IDE, branch `docs/cirkitt-designer`) | Developer | not built. It commands no hardware | |
| X11 | Edit the wiring model (`hardware/wiring/*.toml`, `hardware/parts/*.toml`), saved as a draft for a PR | Developer | not built | |
| X12 | Record passive commissioning results: `verified = <date>` on a wire; `commissioned` and its date on a detector in `occupancy.toml` | Developer, logged strict | not built (`docs/commissioning.md` today). Not a bypass, but a commissioned detector is trusted for CLEAR, which lets automation use a block (N11), so it needs the higher level and a record | decided 2026-12-11 (Q9) |
| X13 | **Enter a block known to be occupied**, for locos driven by hand in this window | Developer, switch ON by default; switching it off asks the Pi password once per developer session | refused in every mode (N9 before 2026-12-11) | decided 2026-12-11 (Q2) |
| X14 | **Throw a turnout with no IR foul check** (hand throws from this window, the throw button and raw `<T id 0/1>`) | Developer, same as X13 | refused in every mode; no sensors fitted, so every KITT throw is refused (N10 before 2026-12-11) | decided 2026-12-11 (Q3) |
| X15 | **Release a beer train from its order**, with the warning and typed CONFIRM (the order shows "released mid-order" in red) | Developer | throttle debug + CONFIRM (today) | decided 2026-12-11 (Q7) |
| X16 | **Several supervised laps at once** (section 8) | Developer. **OFF by default** (one lap at a time); turning it on asks the Pi password once per developer session and is logged | one lap at a time in every mode | decided 2026-12-12: test track only, trains kept apart by timing (L1) |

### 3.4 Nobody: stays on in every mode (recommended; section 5 says why)

| # | Safeguard | Today | Owner |
|---|---|---|---|
| N1 | Hardware e-stop; pulling track power by hand | hardware | Keep (Q1) |
| N2 | Stop sequence, with power-off confirmed (lap, drive, throttle) | nobody | Keep (Q1) |
| N3 | Power-off on a fault (FaultWatch; the throttle's stop on fault), and **no power-on after an e-stop or a fault without a fresh start**: the fault reading cleared, then a typed `ON`, as the lap asks | FaultWatch: nobody. Throttle: not built, and `<1>` is allowed today (gap 13) | Keep (Q1) |
| N4 | Deadman and stall watchdogs (2 s) | nobody | Keep (Q1) |
| N5 | Audit: every bypass logged, and "logged or not done" | admin audit strict; throttle audit best effort (gap 5) | Keep (Q1) |
| N6 | Transport allowlists and exact command sets: changed only by a PR with a pinned test and an owner approval date | nobody at runtime | **changed (Q4):** developer may widen them, through its own PR (section 7) |
| N7 | Supervised drive limits: 6313, forward, step 24, test track, no SSH | nobody | **changed (Q4):** developer may widen them, through its own PR |
| N8 | **Raw commands outside the throttle's explicit allowed and CONFIRM lists are blocked.** Always blocked, by name: `<e>`, `<E>`, any DC/DC_INV/BOOST/EXT track mode, `<1 JOIN>`, `<a>`, `<A>`, `<M>`, `<P>`, `<Z>`/`<z>`, `<D SERVO/ANOUT/HAL …>`, `</ RESUME>`, `</ FREE…>` incl. `FREEALL`, `</ LATCH>`, `</ UNLATCH>`, `</ RESERVE>`, `<+`, turnout and sensor definitions for ids on the layout, CV writes to CV 1-6, 17-19, 29, 67-94, momentum, unparseable forms. A pinned test lists every DCC-EX 5.6.6 command letter with its tier | today unknown commands go to CONFIRM (gap 12) | |
| N9 | Never into a block known to be occupied: **now for everything automatic, and by default by hand**; a developer may switch it off by hand (X13) | nobody (owner 2026-12-10) | changed 2026-12-11 (Q2) |
| N10 | Turnout IR foul check (no reading = fouled): **for everything automatic, and by default by hand**; a developer may switch it off by hand (X14) | nobody (owner 2026-12-10) | changed 2026-12-11 (Q3) |
| N11 | Anything automatic needs every block KNOWN clear and no HALT | nobody (owner 2026-12-11) | **one exception (owner, 2026-12-12):** developer-mode laps on the test track may rely on timing (X16, section 8) |
| N12 | Full layout: second person and e-stop in the checklist (the lap's preflight; for developer switches, asked the first time one affecting motion is switched off on the full layout in a session) | nobody | motion switches allowed on the full layout (Q6) |
| N13 | One program owns the CSB1 port | partly enforced (S21) | |
| N14 | Developer mode only at the Pi's own screen: not over SSH, tmux/screen/mosh, or a known screen-sharing session | new; best effort (4.2) | |

## 4. Entering and leaving each mode

### 4.1 Admin (as today, two additions)

- **Enter:** `admin` in the Console (`sudo` until 2026-12-12), then `[admin] password for <user>:`.
  PAM service `sudo` + membership of the Pi's `sudo` group. KITT stores no password. 3 wrong tries
  lock for 60 s.
- **Leave:** Leave button, `exit`/`leave`, 15 min idle, closing KITT LINK.
- **On screen:** the purple banner and the `kitt#` prompt, as today.
- **Additions:** (a) a lap start goes in the admin audit; (b) a refused HALT acknowledgement,
  requeue or release is logged as refused.

### 4.2 Developer (new)

- **From normal or admin mode (owner, 2026-12-12).** Type `dev` in the Console. Like `admin`, it is
  not listed in `help`. Developer mode includes everything admin mode allows, so entering it from
  normal mode turns admin on with it.
- **Password, the same check as admin (owner, Q5):** `dev`, then `[dev] password for <user>:`. PAM
  service `sudo` must accept it and the user must be in the Pi's `sudo` group, exactly as for
  `admin`. The same 3-tries, 60 s lock. KITT stores nothing. It is asked even when admin mode is
  already on: admin mode can be left on unattended for up to 15 min, and developer mode should need
  the person to be there now. (This reverses "throttle debug needs admin mode, not a second
  password"; the owner accepted that, Q8.) No separate `kitt-dev` group.
- **At the layout only, best effort:** refused when KITT LINK's environment shows SSH
  (`SSH_CONNECTION`, `SSH_TTY`), when a parent process is sshd, tmux, screen or mosh (reusing the
  supervised drive's parent walk, `supervised_drive.py:186-200` on d2dadce), or when a known
  screen-sharing server (wayvnc, Raspberry Pi Connect) is running. KITT LINK normally starts from the
  desktop icon, so its own environment never shows a remote viewer; screen sharing can only be
  detected by looking for those servers, and a new one would not be caught. The person who lifts a
  safeguard must be within reach of track power.
- **A reason, optional:** `dev testing ROW off with 645` records the words after `dev` as the
  session's reason, in the audit with every bypass made in that session. `dev` alone works too.
- **The two hard switches (X13, X14)** ask the Pi password again the first time either is switched off
  in a developer session (Q2, Q3); see "Owner answers".
- **Then a screen that lists** what developer mode lets you switch off and what stays on (section 3.4),
  with **Enter developer mode** and **Cancel**.
- **Timeouts:** 10 min idle, and 60 min in all, whichever comes first (today throttle debug times out
  after 15 min, `throttle_modes.py:49`). After 60 min the password is asked again. Admin mode's own
  idle re-lock also ends developer mode. **Developer idle counts only the developer's own activity:**
  Console input, the banner, and a heartbeat each Throttle window in developer mode writes to the
  token record while a person uses it. A key typed in KITT LINK's Orders tab (anyone at the screen)
  keeps admin mode on today (`link_monitor_gui.py:4074-4075`) but does not keep developer mode on.
- **Leaving:** `exit` in the Console (back to the mode `dev` was typed in: admin, or normal), the
  banner's **Leave developer mode** button, a timeout, leaving admin mode, or closing KITT LINK. On
  leaving:
  1. every switch goes back ON;
  2. every loco the session addressed is stopped (speed 0): the window's own, the added ones, and any
     loco a raw `<t>` or `<F>` named. If a raw `</ START>` was sent, `</ KILL ALL>` then `<!>` (the CSB1
     e-stops a sequence's loco when its task is killed). Today only tracked locos are stopped
     (gap 14). Simpler still, and recommended: raw `<t>`/`<F>` are refused for a loco not added to the
     window, and raw `</ START>` of a sequence that drives a loco is blocked (gap 1);
  3. a HALT override made in developer mode ends;
  4. the Throttle window drops to full control only if the password unlocked full control in that
     window, else to no mode (as today);
  5. one summary line goes in the audit: how long, which switches were OFF and for how long, how
     many raw commands were sent.
- **No switch is remembered.** No switch is ever saved to disk. A restart of KITT LINK, the Throttle
  window or the Pi comes back with every safeguard ON and developer mode off.
- **What does outlast developer mode,** and how it is handled:
  - decoder CVs written with CONFIRM are permanent. Only CVs that do not change address, direction,
    speed curve or momentum may be written (N8);
  - CSB1 state changed with CONFIRM (a track output mode, a reboot) lasts until the CSB1 restarts.
    Leaving developer mode records "CSB1 state changed" if any such command was sent, and the lap and
    drive preflights then say so and refuse until a CSB1 restart has been seen (a later PR in the
    drive's files, section 7 step 7);
  - commissioning results and wiring edits (X11, X12) are meant to last: they are records, written
    with a strict audit line, not switches.
- **Proof for the Throttle window:** the existing token record gets a `level` field (`admin` or
  `developer`) and its own shorter expiry. The Throttle window shows DEBUG only for `developer`.
  Old records without `level` count as `admin`.
- **On screen:** a banner in its own colour (the KITT LINK restyle session picks the exact shade),
  `DEVELOPER MODE · <user> · <reason, if given> · N safeguards off · re-locks in M min`, naming each switch that
  is OFF. The switches live in each Throttle window's own process, so each window writes its switch
  state (and its heartbeat) to a small file next to the token record in `$XDG_RUNTIME_DIR`, which KITT
  LINK reads every 2 s; a window that stops writing it counts as gone and its switches as unknown. The Console prompt becomes `kitt!`. In the Throttle window each OFF switch shows as a red
  label beside the controls, and each loco driven with a switch OFF is marked on the plan. Every
  switch that is OFF is also listed in the Console's `status`.

### 4.3 Audit, for every mode

- **One record per bypass and per mode entry, before it takes effect.** If the line cannot be
  written, the switch does not flip (or the mode is not entered) and the window says so. This makes
  those throttle audit lines strict, like the admin audit (gap 5).
- **A stop is never held up by the audit.** E-STOP, STOP, the stops on leaving a mode and the stop
  sequence always go out first; their audit line is written afterwards, best effort, and the window
  shows **NOT LOGGED** if it fails.
- Records carry `level` (`normal`, `admin`, `developer`), the developer session's reason and an id
  that ties every record of one developer session together.
- Mode changes and switches go to `services/data/admin_audit.jsonl`; throttle actions and raw
  commands stay in `services/data/throttle_audit.jsonl`. No mode can turn logging off, delete a log
  or edit one from KITT LINK. A restore never rolls the audit back (as today, `kitt_backup.py:51`).
- The Users & totals tab's "newest admin changes" also shows the developer sessions (start, reason,
  summary).

## 5. What nothing should bypass, and why (recommendation)

The owner asked for developer mode to turn off "essentially all safeguards". The recommendation is
to keep the items below on even in developer mode. They fall into three groups.

**Stopping (N1-N4).** The e-stop, the stop sequence, power-off on a fault and the deadman are what
make it acceptable to switch everything else off. The Throttle window's deadman and stop on fault are
not built yet (S10), so **no developer switch that affects motion may go live before a deadman runs
outside the Throttle window's own process** (a window that crashes or hangs cannot stop itself). Turning them off gains a developer nothing: no
one is ever forced to press STOP, and a fault cutting power is the CSB1 protecting itself and the
loco. Hardware overrides software (`docs/SAFETY.md`), so the hardware e-stop is out of software's
reach anyway; the software stops must not undo it either (for example, nothing may turn track power
back on after a fault without a fresh start).

**Records and approvals (N5-N8).** The audit is what makes a bypass a deliberate, traceable act;
without it developer mode is just "safeguards off". The allowlists, the exact command sets and the
drive's limits are approvals the owner gave for a specific set of commands, with a date in a pinned
test. A mode that widened them at runtime would make every one of those approvals meaningless. The
blocked raw commands can do things no one can undo from the layout (`<e>` erases the CSB1's
settings, `<E>` makes a mistake permanent, DC mode runs every loco uncontrolled, `<a>`, `<A>`, `<M>`,
`<z>` and `<D SERVO>` move points or locos with no check, sensor and turnout redefinitions make the
checks read the wrong thing, and some CV writes change what the drive's approved limits mean). Those
belong at a laptop with the CSB1 off the layout, done on purpose. The raw box must therefore be an
explicit list: anything not on it is blocked, never "CONFIRM and hope" (gap 12).

**Collisions and points (N9-N13).** On 2026-12-11 the owner chose to let a developer, by hand, drive
into a block known to be occupied and throw points with no IR foul check: switches X13 and X14, ON by
default, behind the Pi password once per developer session. What stays absolute is everything
automatic: no scheduled run, right-of-way divert, beer run, lap or drive ever enters an occupied or
UNKNOWN block or throws unchecked points, in any mode (N11). The full-layout checklist and the single
port owner are procedural or practical rules that a mode cannot change in the real world.

## 6. Conflicts with earlier decisions: for the owner to decide

Each item gives the earlier decision, what "turn off essentially all safeguards" would change, and a
recommendation. Mark each **Keep**, **Change** or a note.

| # | Earlier decision | The new request would... | Recommendation | Owner |
|---|---|---|---|---|
| D1 | Throttle debug bypasses software interlocks but **never** the e-stop, the stop sequence or power-off on a fault, and is always logged (2026-12-10) | let developer mode turn these off | **Keep.** These are N1-N5. They cost a developer nothing and are what make the other switches safe | Keep (Q1) |
| D2 | **Never enter a block known to be occupied**, every mode, debug included (2026-12-10) | let developer drive into an occupied block | **Keep for now.** If coupling or shunting onto stock is ever needed, design a separate "coupling move" (crawl speed, one block, CONFIRM per move) and approve it on its own | **Changed (Q2):** developer switch X13, ON by default, Pi password once per developer session |
| D3 | Debug may override the occupancy HALT **only with typed CONFIRM**, for the locos it drives (2026-12-11) | let developer ignore the HALT | **Keep, move to developer** (X8). Never for anything automatic. Clearing the HALT stays an admin action | |
| D4 | **Hardware safety overrides software.** The e-stop is hardware (`docs/SAFETY.md`) | (no change possible: software cannot reach it) | **Keep**, and add: no software path turns power back on after a fault or e-stop without a fresh start | |
| D5 | Turnout interlock off in **full control** needs the password again (2026-12-10) | (unaffected, but the split invites moving it) | **Keep in full control as decided.** The IR foul check still applies under it (N10) | |
| D6 | **Every turnout throw needs its IR foul sensor clear**, every mode, debug included (2026-12-10) | let developer throw unchecked points | **Keep.** With no sensors fitted, no KITT throw happens at all; throw by hand. Revisit when servos are fitted before the IR sensors | **Changed (Q3):** developer switch X14, same as X13 |
| D7 | **Full layout needs two people and e-stop access** for live tests (`docs/SAFETY.md`) | let developer run on the full layout alone | **Keep.** Also: developer switches that affect motion (X2, X4-X8) work on the **test track only** until the full layout has commissioned detectors. The test track is known from the layout KITT LINK loaded: its `layout.toml` gets `test_track = true` (oval-4x8 only), passed to the Throttle window with the layout folder. (Owner chose both layouts; the flag is then used to ask the full-layout checklist instead) | **Both layouts (Q6).** Full layout keeps the two-person and e-stop checklist |
| D8 | **Supervised drive:** 6313, forward, step 24, test track; not widened without a new approval (2026-12-11) | let developer raise the cap, reverse, add locos | **Keep.** A mode never widens an approval; a new approval comes with its own PR and pinned test | **Changed (Q4):** developer may widen it, in its own PR |
| D9 | **Throttle debug only from admin mode;** one `sudo` (now `admin`, 2026-12-12) covers it, then CONFIRM; "throttle debug needs admin mode, not a second password"; 15 min timeout (2026-12-11) | (this split changes it) | **Change:** debug needs developer mode: `dev`, the Pi password again, `kitt-dev` group, a reason; 10 min idle, 60 min in all. Alternative if a second password is unwanted: `dev` + reason + CONFIRM with no password, and admin's idle re-lock shortened to 5 min while developer mode is on | **Change (Q5, Q8):** `dev` then password, same check as admin |
| D10 | **Nothing automatic on UNKNOWN; never guess** (2026-12-11) | let developer run automation on unknown blocks | **Keep.** A developer drives UNKNOWN blocks by hand with a warning, as today | |
| D11 | **Transport allowlists** change only with an owner approval date (pinned tests, 2026-12-09/10/11) | let developer send anything | **Keep.** Developer's raw box has its own tiers (X2, X3, N8); arming that box live is itself a future allowlist change for the owner to approve | **Changed (Q4):** developer may widen it, in its own PR |
| D12 | **Debug may release a beer train mid-order** with a warning and CONFIRM (2026-12-11) | (this split changes it) | **Change:** move it to admin (A7). It ends KITT's control of an order; it lifts no safety rule. The warning and CONFIRM stay | **Keep (Q7):** stays in developer mode (X15) |
| D13 | **Full control password = the Pi's own login password** (2026-12-10); any Pi user today | (A10 adds a group) | **Change:** also require the Pi's `sudo` group, so a non-admin Pi account cannot drive in full control | **Change (Q8)** |
| D14 | Debug overrides **block reservations and the dispatcher's checks** (2026-12-10) | (the split has to place them) | Raw commands never pass through the dispatcher, so its checks do not apply to the Throttle window at all; the dispatcher's own refusals stay on (nobody). Raw `</ RESERVE>` is blocked (gap 15), so there is no raw reservation to override. The Throttle window's own block protection is N9 | |
| D15 | Commissioning is a written procedure; an **admin** wizard was planned (`docs/commissioning.md`) | (Cirkitt Designer asks for developer) | **Developer** (X12): a commissioned detector is trusted for CLEAR, which lets automation use its block, so recording it needs the higher bar and a strict audit line. Alternative: admin with a checklist | **Developer (Q9)** |

## 7. Build plan (small PRs, each ending in a pull request)

Steps 2-6 touch none of `supervised_lap.py`, `lap_scheduler.py`, `dccex_serial.py` or
`supervised_drive.py` (the supervised drive build owns them), and every PR keeps the Throttle window
in dry run. Each PR updates the docs it changes (`docs/link-monitor.md`, `docs/throttle-design.md`).
Any step that edits `link_monitor_gui.py` (4, 6, and the plan marking in 5) waits for the KITT LINK
restyle session to merge. **Mom assigns the version** (owner, 2026-12-12): when a step's PR is merged
to GitHub main, the session that built it sends Mom the PR number and one line on what changed, and
she makes the `kitt-link-vERA.MAJOR` tag, the `run-vERA.MAJOR` worktree and the desktop icon. Build
sessions make none of these themselves. Steps 2-6 keep the Throttle window in dry run, so they stay in
era 4 (can drive trains); arming the Throttle window (after step 8) and the widening of step 9 newly
let KITT LINK send commands, so each starts a new era. No mode or permission here involves JMRI or the EX-WebThrottle, which are being removed
from KITT (only DecoderPro stays on the Pi, for programming decoders).

1. **This document** (design only).
2. **Raw-command hardening, first, so developer mode never exists on today's tiers.** In
   `throttle_modes.py` / `throttle_gui.py`: unknown commands BLOCKED; the CONFIRM tier an explicit list;
   the always-blocked list of N8 (with a pinned test of every DCC-EX 5.6.6 command letter and its tier);
   `<C RESET>` instead of `<D RESET>`; power-on refused while an e-stop or fault is latched (gap 13);
   raw `<t>`/`<F>` only for locos added to the window and raw `</ START>` of a driving sequence blocked
   (gaps 1, 14); `</ RESERVE>` blocked (gap 15). Stops are never held up by the audit (4.3).
3. **Mode model, no UI change.** `kitt_modes.py`: the levels, a registry of safeguards with the
   lowest level that may switch each off (or `NEVER`), and a strict audit helper for bypasses and mode
   entry. A pinned test lists the `NEVER` safeguards (section 3.4) so changing that list needs an
   edited test. `admin_token.py` gets the `level` field and the heartbeat/switch-state file. Bypass
   lines in the throttle audit become strict (gap 5).
4. **Developer mode in KITT LINK.** *First part built 2026-12-12 with the Test & routes move: `dev`
   and the password, the banner and prompt, `exit`, the 10/60 min limits, the audit, and the `level`
   field in the admin proof (`admin_token.check(..., level="developer")`; step 3's part).* Still to
   build: `dev` in the Console from normal or admin mode, then the password (same check as admin), SSH
   refusal, optional reason, the confirm screen, banner, timeouts, leaving, audit summary. Developer mode
   unlocks nothing yet. Waits for the KITT LINK restyle session (Console look, banner) to merge, as
   both touch the Console and the banner.
5. **Throttle window on the new levels.** DEBUG needs `developer`; each debug bypass becomes a switch
   (X4-X8), and the two hard switches X13, X14 with the password once per developer session; the
   full-layout checklist for motion switches (D7, N12); release from an order needs developer mode
   (X15);
   full control adds the `sudo` group check (A10). Closes gap 1 (raw `</ START cab n>` of a sequence
   that drives a loco is refused, or goes through block protection), gap 4 (block protection checked
   every tick, not only on speed-up) and gap 9 (assumed turnouts count as UNKNOWN). The test-track
   flag in `layout.toml`, used to tell the full layout from the test track (D7).
6. **Admin gaps in KITT LINK.** Lap starts, pins and MUTE in the audit; refused admin actions
   logged; the docs fixes in gap 11.
7. **Later, after the supervised drive merges, each needing its own owner approval:** the lap's own
   check that it was started from admin mode or a local terminal (gap 2), the dispatcher's `resume()`
   behind admin (gap 8), the occupancy HALT reaching the live lap **and the live drive** (gap 3), the
   preflights refusing after "CSB1 state changed" (4.2), and `TIOCEXCL` for the lap (S21).
8. **Before any developer motion switch goes live** (separate from all of the above, and with the
   owner's approval of arming the Throttle window): a deadman outside the Throttle window's process
   (S10).

9. **Developer widening of the allowlists and drive limits (owner, Q4: "Yes, in its own PR").** It
   gets its own design and PR after step 5, approved by the owner before it is built. Starting points
   for that design, all to be confirmed there:
   - one switch per widening (extra commands, more locos, a higher cap, reverse, the full layout).
     Each one is ON by default, meaning the approved limit holds, and switching it off asks the Pi
     password once per developer session, like X13 and X14;
   - only for locos driven by hand, never for anything automatic;
   - every widened command is logged;
   - everything goes back to the approved limits when developer mode ends;
   - the stopping items N1-N5 do not change;
   - the pinned tests keep pinning the approved sets, and the widened path gets its own tests;
   - whether the always-blocked raw commands (N8) are included is decided there.

Steps 1-8 widen no allowlist, arm nothing and leave the drive's limits as they are. The Cirkitt
Designer tab (X10-X12) is built by its own session against the levels from step 3.

## 8. Developer gate: several laps at once (design, 2026-12-12; L1 decided, build not approved yet)

Owner request (2026-12-12, passed on by Mom): *"have someone work on making dev mode allow multiple
test laps simultaneously"*. Testing & Automation designs the lap side: how several locos run laps
at once, the sketch and the lap program. This section is only the developer-mode gate around it.
It widens a limit, so nothing is built until the owner approves it (Q4: widenings get their own
design and PR).

### 8.1 What keeps it to one lap today

- **KITT LINK** greys **Run supervised test lap** while any `lap_scheduler supervised` process runs
  (`link_debug.start_check`, `services/pi_services/link_debug.py:158`, via `running_laps` `:123`).
- **The lap owns the CSB1 port** for the whole run, so a second lap program can't talk to the
  CSB1 (the port is only partly exclusive: S21).
- **The sketch keeps the main loop to one train.** Route 101 takes block 1 with `IFRESERVE(BLOCK_MAIN_LOOP)`
  and drops the start if it is held (`kitt/ex-csb1/myAutomation.ino:104-110`). A lap with another loco
  forces `</ RESERVE 1>` (`supervised_lap.py:91`, `:703-709`).
- **Laps are timed, not detected.** Sequence 201 runs `FWD(LAP_SPEED)`, waits `LAP_TIME_MS`, then stops
  (`myAutomation.ino:115-149`). On the test track only B1 has a detector, so KITT can't tell where a
  second train is.

### 8.2 The gate

| # | Item | Proposed | Owner |
|---|---|---|---|
| G1 | **Where:** a switch on KITT LINK's Test & routes tab, **Several laps at once**, shown only in developer mode | **OFF by default**: one lap at a time until a person turns it on in this developer session. Normal and admin mode never show it, and the one-lap rule holds there unchanged | |
| G2 | **Password:** turning it on asks the Pi password once per developer session, the same rule as X13 and X14; the turn-on is logged before it takes effect | as X13/X14 | |
| G3 | **The lap program checks for itself.** The several-lap run is one `lap_scheduler supervised` run driving several locos, so there is one port owner and one stop sequence. That program refuses more than one loco unless it is handed proof of developer mode with this switch off (the admin token record with `level = developer`, as for the Throttle window, passed in its environment, never on the command line). No command-line flag alone unlocks it, so a terminal can't bypass the gate (gap 2) | | |
| G4 | **How many:** at most **2** locos at once, on the test track. More locos, or the full layout, is a new approval | cap 2 | |
| G5 | **Stopping:** STOP LAP, Ctrl-C, a fault (FaultWatch) or a CSB1 restart stops **every** train in the run: one stop sequence for all (`</ KILL ALL>`, `<!>`, `<0>` and each loco's own clear-down). One train stopping always stops the other. **Leaving developer mode, or its timeout, during a run stops everything**, as STOP LAP does. A run starts only if developer mode has at least the run-length cap plus 2 minutes left, and nothing extends developer mode during the run (Testing & Automation, PR 141). The e-stop and the stop sequence stay non-bypassable (N1-N4) | | |
| G6 | **Typed gates stay:** the test-track checklist (with one item per extra loco: placed, facing forward, spacing checked by eye), `ON` and `GO`, answered by a person in the lap's terminal. The full layout keeps its two-person and e-stop checklist (N12) | | |
| G7 | **Logging, before anything moves:** the switch turned on (strict admin-audit line: user, `level = developer`, the session's reason); the run's start, as a **strict admin-audit line** (user, `level = developer`, the developer session id, the locos and their steps): if it cannot be written, the run does not start. Then **one log, the drive log** `services/data/supervised_drives.log`: a start line and an end line with `mode=two-trains`, the developer session id, both locos, their steps, the calibration used, the run-length cap, how it ended and whether power-off was confirmed. Two-train runs stay out of the lap log, so lap statistics are unchanged (PR 141) | | |
| G8 | **Back to one lap:** when developer mode ends, the switch goes back OFF. A restart of KITT LINK or the Pi comes back with one lap at a time | | |
| G9 | **Said plainly, every time** (owner's decision, L1): next to the switch, in the lap's checklist and on the lap terminal while a run with several locos goes: *"Several laps at once: the trains are kept apart by timing only. KITT cannot see where they are. Watch the track, with a hand on track power."* The checklist asks the person to type that they are watching, with a hand on track power, before ON | | |

### 8.3 Conflicts with earlier decisions (owner to decide)

| # | Earlier decision | What several laps would change | Recommendation | Owner |
|---|---|---|---|---|
| L1 | **Nothing automatic enters a block known to be occupied, or one whose occupancy is UNKNOWN** (N11, D10, 2026-12-10/11). The 2026-12-11 developer switch (X13) covers driving by hand only | A lap is automatic. Two laps on one loop put a second automatic train into the block the first one holds | Recommended: allow it only once each block the laps use has a commissioned detector and the sketch separates trains by block (RESERVE per block, wait if held), not by timing. Alternative: on the test track, let developer mode lift N11 for laps, with the trains kept apart by timing and the spacing checked by eye | **Owner, 2026-12-12 (passed on by Mom from the Control Room): "Developer mode may rely on timing on the test track".** N11 is lifted for developer-mode laps on the test track only, with the switch off by default and G9's warning. N11 stays for everything else, the full layout included |
| L2 | **The sketch reserves the whole main loop** for one lap (route 101) | A second lap needs the loop split into blocks, or a second route | For Testing & Automation's design. The gate needs only that the separation lives on the CSB1 (RESERVE/FREE), so it still works if the Pi stops | |
| L3 | **If the Pi dies mid-lap, sequence 201 stops its loco after `LAP_TIME_MS`, but track power stays on** (accepted for one train on the test track) | With two trains, an unplanned stop of one could leave the other running into it until its own timer ends | Test track only, cap 2, and the guardian process (supervised drive approval, item 3) before the cap is raised or the full layout is allowed | |
| L4 | **One program owns the CSB1 port** (N13) | (unchanged if the run is one program, G3) | Keep: one run, one port owner, never two lap programs | |
| L5 | **Widenings get their own design and PR** (Q4) | This is one | This section is that design; the build is its own PR after developer mode exists (section 7, steps 3-4) | |

**The owner's decision on L1 (2026-12-12):** developer-mode laps may rely on timing on the test
track. So the lap program, in a developer-mode run with several locos, does not refuse the second loco
for want of detectors; it keeps everything in G1-G9, refuses the full layout, and says on screen that
the trains are kept apart by timing only (G9). The person watching, with a hand on track power, is the
separation. Testing & Automation designs the lap side to match.

**Before the decision, the lap side's view on L1** (Testing & Automation, 2026-12-12), quoted: the oval is "one loop
with two bypass pairs; only B1 has a detector, and its BD20 reads OCCUPIED with no loco". Timing
alone means "an automatic train enters a block it can't see is clear (N11). Not acceptable." A
second loco parked in a bypass "isn't simultaneous", and the B5/B6 shorts with T3/T4 and the missing
turnout huts and IR foul sensors leave no turnouts to route with. Their sketch design will therefore
be: RESERVE per block with commissioned detectors on every block a lap uses; trains spaced by an
EX-RAIL block hand-off (`AT` a detector, then `RESERVE` the next block and `FREE` the last), never by
time; and until that hardware exists, the lap program refuses a second loco and says why. (That
remains the plan once the detectors exist; the owner's decision lets developer mode run on timing
on the test track before then.)

