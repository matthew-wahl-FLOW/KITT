# Safe start after power loss (design)

Status: **partly built.** Step 2 of the order of work (speed 0 first, the four `<t LOCO 0 1>` strings) is
built and merged in PR #124 (`eb7c37e`). The other steps are still design. Question 1 is answered (M-09,
below). Questions 2, 3, 4 and 5 are open (section "Questions for the owner"). Every new CSB1 command string
listed here still needs the owner's approval in its own PR before it is sent. No live step runs before D-215
is met (see "What happens today").

The owner asked, on 2026-12-12: "does anything currently remember the status of all sensors and locations
of trains when power is lost? when restarting trains should be on speed 0 first with a manual confirmation
before trains resume"

Short answer: no single place remembers it today. Track power never comes back on by itself. One gap could
move a parked train once a person types `ON`; step 2 (PR #124) closed it for roster locos (see "The gap that
step 2 closed"). What the design still adds is the last-known snapshot and the `CHECKED` gate (sections 3
and 4).

## What happens today (main at 187c13b)

### Since 2026-12-15

- A 120 V fault on 2026-12-15 destroyed the command station (EX-CSB1) and the Raspberry Pi (D-206). The
  Pi's `services/data/` files listed below were on the failed Pi; whether any can be recovered is not known.
- The replacement Pi and CSB1 are not chosen yet (H3). The new CSB1 will also forget every loco when it
  restarts, as described below, but this has not been checked on it.
- **No power returns** to the layout, the test oval or a replacement command station until the H6 checks
  have passed and the owner has decided Q-011 (D-215). Every live step in this design (a lap, a drive, the
  four `<t LOCO 0 1>` strings on a real CSB1, a decoder read) waits for that. Nothing here is a hardware
  action.
- **Loco 6313 was on the track during the fault and has not been tested since** (D-206). It is not offered
  in any lap or drive until it is inspected and its decoder is tested in H6 (R-20).
- The decoder findings below were read from files on the failed Pi. Re-check them when the drive is
  recovered or the decoders are read again.

### When the CSB1 loses power or restarts

Checked in the CommandStation-EX 5.6.6 source (docs/lap-test.md, "Serial port and track power"):

- Every track output starts with power **OFF**. Nothing in start-up turns it on.
- EX-RAIL starts fresh: no lap task, no reserved block. `AUTOSTART` is empty.
- The CSB1 **forgets every loco**: its table of locos and speeds starts empty.

### What can turn track power on

Only a person typing `ON` in a supervised lap or a supervised drive, at the layout, once power is allowed
again. Power returns only when the conditions of D-215 are recorded as met (the H6 checks passed and Q-011
decided), and each power-on still needs a yes from the person at the hardware in that session. Nothing else
can turn it on:

| Program | Can it power the track? |
|---|---|
| Supervised lap, supervised drive | Only after `ON` is typed by the person at the layout, in that run. |
| Throttle window | No: dry run only (`DRY_RUN = True`). |
| Scheduled laps (`lap_scheduler serve --live`) | No: refused until the dispatcher's persistence store and a main-loop occupancy sensor exist. Not started at login. |
| `prog_reader` | No: it borrows the port for about a second to read decoders. |
| KITT LINK | No: it never sends anything. |

The login autostart runs only KITT LINK and `prog_reader`.

### What the Pi kept after a restart (the failed Pi; the same files are planned for the replacement)

| Kept | Where | Notes |
|---|---|---|
| Occupancy HALT latch | `services/data/occupancy_halt.json` | A halt nobody acknowledged survives a restart. |
| Newest occupancy report | `services/data/occupancy_report.json` | Rewritten every 2 s by KITT LINK. When KITT LINK starts again it is overwritten, and it was never marked "from before". |
| KITT LINK's event log | `services/data/link_monitor.jsonl` | KITT LINK reloads the **last 200 events** when it starts and shows them as "last seen". This is partial: older turnout or detector reports may have scrolled out. |
| Mute setting | `services/data/mute_state.json` | |
| Lap and drive logs | `supervised_laps.log`, `supervised_drives.log` | How each run ended, including "stop not confirmed" and guardian takeovers. |
| Scheduled-lap slot | the scheduler's state file (fsynced) | A power cut cannot repeat a slot. |
| Dispatcher requests | `dispatcher.reconcile_after_restart` | Requests left unfinished are marked failed (`unknown_after_restart`), and KITT halts. |

### What is lost

- Where each train is (placed or identified).
- Every detector reading.
- Turnout positions, except those still in KITT LINK's last 200 events.
- Loco speeds and directions.

After a restart all of these are UNKNOWN until a sensor or the CSB1 reports them again. That is correct:
occupancy is never guessed.

### The gap that step 2 closed: a parked loco with speed memory can move when power comes on

This section describes the gap as it was before PR #124. Step 2 (section 1 below) is built in the lap and
the drive: with power off, `<t LOCO 0 1>` puts every roster loco in the CSB1's table at speed 0 before `<!>`
(`docs/lap-test.md`, "clear" step, on `main`). The gap remains for a loco that is not in the roster
(question 5). It is untested on real hardware since the fault.

Some decoders remember their last speed through a power loss. Once track power returns, they run at that
speed until the command station sends them a speed.

**The lap's or drive's own loco is covered.** The clear step, with power still off, sends `<m LOCO 0 0>`.
In the CommandStation-EX 5.6.6 source that command creates the loco's entry in the CSB1's table
(`DCC::setMomentum` → `LocoSlot::getSlot(locoId, true)`). A new entry starts at speed 0, forward
(`LocoSlot::prepare`: `speedCode=128`). The CSB1 keeps sending speed to every entry
(`DCC::issueReminders`), so from power-on that loco gets speed 0.

**Before step 2, every other loco on the track was not covered.** For example, 6313 parked on a bypass while 645 runs:

1. The CSB1 restarts and forgets every loco.
2. The clear step's `<!>` (stop all) reaches only locos in the CSB1's table, and after a restart there are
   none. `<m LOCO 0 0>` adds only the run's own loco.
3. The person types `ON`. Power comes on.
4. A parked loco whose decoder remembers its speed runs at that speed. The CSB1 sends it nothing.

The person is watching and can cut power (Ctrl-C), but the lap does not expect it, and the checklist says
only that the main loop is clear.

### Decoder findings (read only, from DecoderPro files that were on the failed Pi)

No decoder was read for this. These come from saved DecoderPro roster files and from JMRI's decoder
definitions in `~/Desktop/JMRI/JMRI/xml/decoders`.

**645: ESU LokPilot 5 DCC.**
- JMRI's ESU definition (`esu/v5standardCVs.xml`) has **CV122 bit 1, "Remember Current Speed"**, with
  default **Yes**, and bit 0, "Remember Current Function States", also default Yes.
- 645's saved roster entry has CV122 = 3, so both are on.
- That entry comes from a DecoderPro roster in the Trash (`My_JMRI_Railroad.2.jmri`, saved 2026-08-07),
  and it has CV7 = 0. So these may be JMRI's defaults rather than values read from the decoder.
- It also has CV29 = 46. Bit 2 of CV29 (NMRA "power source conversion") is on.

**6313: SoundTraxx Tsunami2 (TSU-21PNEM8).**
- JMRI's Tsunami2 definition has no setting labelled as remembering speed through a power loss.
- That does not prove the decoder has none: the SoundTraxx manual should be checked.
- Its saved CV29 = 38 (bit 2 on). The owner already approved CV29 = 34, which turns bit 2 off, but it has
  not been written yet.

**3176 and 688:** no decoder was recorded on the failed Pi.

CV29 bit 2 lets a decoder run on DC. It does nothing while the CSB1 sends DCC, so it is noted here only for
completeness.

## Design

### 1. Speed 0 first, every time the CSB1's owner starts (built, PR #124)

In the clear step of the supervised lap and the supervised drive, track power is still OFF. The program sends
`<t LOCO 0 1>` for **every roster loco** (6313, 3176, 645 and 688) **before** the `<!>` (as `docs/lap-test.md`
step 4 and `docs/supervised-drive.md` on `main` document it).

- **Why `<t>` and not only `<!>`.** `<t LOCO 0 1>` puts each roster loco in the CSB1's table at speed 0.
  From the moment power comes on, the CSB1 keeps sending speed 0 to it, which overrides a decoder's
  remembered speed. `<!>` alone reaches only locos already in the table, and after a restart there are
  none. After the `<t>` strings, the `<!>` sets every loco in the table to e-stop and reports each one.
- **The `<t>` strings print nothing.** The CSB1 has just added a loco at forward step 0, so there is no change
  to report (it does not answer a speed that does not change).
- **Each loco is checked after the `<!>`.** Its last report must be forward e-stop (`<l LOCO x 129 y>`), or the
  run stops before `ON` with track power still off.
- **It is reported:** "Every roster loco is stopped in the CSB1 (6313, 3176, 645, 688). Track power is still
  off."
- **Direction.** DCC-EX's `<t>` needs a direction, so forward (`1`) is used. On a stopped loco this can
  only change which headlight is lit. Answered (question 1): the owner approved all four strings on
  2026-12-12 (M-09; `docs/lap-test.md:98-104` on `main`).
- **Locos not in the roster** are not covered. The checklist gets the item "Only roster locos are on the
  track" (question 5).
- **A CSB1 restart during a run** already stops the run (stop sequence, power off), and nothing restarts
  it. Unchanged.
- **The dispatcher (later)** does the same step before any power-on, and never powers the track
  automatically after a restart.

Command strings. The owner approved all four on 2026-12-12 (M-09) and they are built in PR #124. The table
shows what each change was:

| String | Today | Change |
|---|---|---|
| `<t 6313 0 1>` | in the drive's allowlist | add to the lap's |
| `<t 645 0 1>` | in the drive's allowlist (645 drive only) | add to the lap's, and to the 6313 drive's |
| `<t 3176 0 1>` | nowhere | add to the lap's and the drive's |
| `<t 688 0 1>` | nowhere | add to the lap's and the drive's |

Every lap and drive would send all four, whichever loco it runs. No other new string is needed.

### 2. Track power stays off until a person confirms

This is already true, and it becomes a written rule with a test:

- No program sends `<1 ...>` without a person at the layout typing `ON` in that same run.
- No program started at login or by a timer ever powers the track.

The test fails if a new program puts `<1 MAIN>` in an allowlist without such a gate.

### 3. A person confirms before trains run again

**Nothing resumes by itself today, and that stays so:**
- Laps and drives run once and end.
- Scheduled laps skip a missed slot and are not started at login.
- The dispatcher fails unfinished requests after a restart.

**New "after a power loss" gate.** When a lap or drive starts, it looks for signs that the last session did
not end cleanly:
- the last-known snapshot (section 4) says track power was on, or a loco was moving;
- the last lap or drive log line ended "stop not confirmed", or the guardian took over;
- the Pi restarted since the snapshot was saved while power was on;
- the CSB1 printed its start-up banner when the port opened.

If any of these is true, the program shows the last-known snapshot and asks the person to type `CHECKED`
("I have looked at every train and the track") before the usual checklist. Nothing is pre-typed. `ON` and
`GO` stay as they are. Question 2 asks whether to ask for `CHECKED` every time instead.

### 4. The last-known snapshot

A file, `services/data/last_known.json` (not in git), holding what KITT last knew. Each item carries its own
time:

- track power (from `<p...>`);
- each loco's last reported speed step and direction (`<l ...>`), and which program sent the last speed;
- each detector's last reading (CSB1 `<Q>`/`<q>`, Mega `OCC ...`);
- each turnout's last reported position (`<H ...>`);
- trains placed or identified, with their blocks (from the occupancy engine);
- the HALT state;
- when it was saved, the Pi's boot id (`/proc/sys/kernel/random/boot_id`), and which program wrote it.

**Who writes it.** KITT LINK writes it. It already sees every tapped link and already writes the occupancy
report, and it stays view only: writing a file in `services/data` sends nothing to a board.

**When.**
- On every change, at most once a second, and every 30 s otherwise.
- Each write goes to a temporary file, is fsynced, then renamed into place. A power cut leaves either the
  old file or the new one, never half of one.
- The SD card sees about one small write a second, and only while things change.

**How it is shown after a restart.**
- KITT LINK shows a separate panel: "LAST KNOWN BEFORE POWER WAS LOST (saved 14:03:21, 2 h ago). Not
  current." It shows that panel when the boot id differs, or when the snapshot is older than KITT LINK's
  own start.
- The lap and drive print a short summary of it at the `CHECKED` gate.

**Never trusted as live.**
- The snapshot is never fed into the occupancy engine, the throttle, the lap or any decision. Every block
  stays UNKNOWN until its sensor reports again. It exists only so a person can review it and confirm.
- If KITT LINK was closed when power was lost, the snapshot is from when it closed, and its time says so.

This needs the KITT LINK App session (writer and display) and the Train Detection session (which occupancy
facts to include, and the rule that the engine never reads the snapshot).

### 5. Decoders (owner actions; read first, write only with a yes)

1. **645:** in DecoderPro, read CV7, CV8, CV29 and CV122 on the programming track. If CV122 bit 1
   ("Remember Current Speed") is on, I recommend turning it off. That changes only bit 1 (for example
   3 becomes 1). Writing it needs your yes.
2. **6313:** read it in DecoderPro and save, which is still open for the CV29 = 34 change. Check the
   SoundTraxx Tsunami2 manual for any power-loss speed memory.
3. **3176 and 688:** read CV7 and CV8 to identify the decoders, then check them the same way.

With step 1 in place, speed memory matters much less, because the CSB1 sends speed 0 as soon as power is
on. It still matters if the track is ever powered by something else.

## Order of work

1. This design (this PR).
2. Speed 0 first in the lap and the drive: the four `<t LOCO 0 1>` strings and their tests. **Built and
   merged, PR #124 (`eb7c37e`).** Not run on real hardware since the fault; no run before D-215.
3. The written power-on rule and its test (section 2).
4. The last-known snapshot: the writer and the KITT LINK panel, with the KITT LINK App and Train Detection
   sessions.
5. The `CHECKED` gate in the lap and the drive.
6. The dispatcher, when it is built.

## Questions for the owner

1. **Answered.** The four strings `<t 6313 0 1>`, `<t 3176 0 1>`, `<t 645 0 1>` and `<t 688 0 1>`, sent with
   track power off in every lap's and drive's clear step, with forward as the direction: approved 2026-12-12
   (M-09), built in PR #124.

Open (owner questions, no Q-id yet):

2. Ask for `CHECKED` only after signs of an unclean end, or before every lap and drive?
3. Is KITT LINK the right writer of the snapshot, knowing that if it was closed when power was lost, the
   snapshot is older (and shows its time)?
4. 645: will you read CV122 in DecoderPro and, if "Remember Current Speed" is on, turn it off? This needs a
   powered programming track, so it waits for D-215 (R-24 is Ron's recommendation, not an owner decision: do it once a programming track is powered again, with the yes of the person at the hardware).
5. Add "Only roster locos are on the track" to the lap's and drive's checklists? (R-23 records Ron's answer
   yes; the owner has not decided it.)
