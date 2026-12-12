# Safe start after power loss (design)

Status: **design only, for the owner's decisions.** Nothing here is built yet. The questions are at the
end. Every new CSB1 command string listed here needs the owner's approval in its own PR before it is sent.

The owner asked, on 2026-12-12: "does anything currently remember the status of all sensors and locations
of trains when power is lost? when restarting trains should be on speed 0 first with a manual confirmation
before trains resume"

Short answer: no single place remembers it today. Track power never comes back on by itself. But one gap
can move a parked train once a person types `ON`, and it should be closed first (see "A gap today").

## What happens today (main at f00509c)

### When the CSB1 loses power or restarts

Checked in the CommandStation-EX 5.6.6 source (docs/lap-test.md, "Serial port and track power"):

- Every track output starts with power **OFF**. Nothing in start-up turns it on.
- EX-RAIL starts fresh: no lap task, no reserved block. `AUTOSTART` is empty.
- The CSB1 **forgets every loco**: its table of locos and speeds starts empty.

### What can turn track power on

Only a person typing `ON` in a supervised lap or a supervised drive, at the layout. Nothing else:

| Program | Can it power the track? |
|---|---|
| Supervised lap, supervised drive | Only after `ON` is typed by the person at the layout, in that run. |
| Throttle window | No: dry run only (`DRY_RUN = True`). |
| Scheduled laps (`lap_scheduler serve --live`) | No: refused until the dispatcher's persistence store and a main-loop occupancy sensor exist. Not started at login. |
| `prog_reader` | No: it borrows the port for about a second to read decoders. |
| KITT LINK | No: it never sends anything. |

The login autostart runs only KITT LINK and `prog_reader`.

### What the Pi keeps after a restart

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

### A gap today: a parked loco with speed memory can move when power comes on

Some decoders remember their last speed through a power loss. Once track power returns, they run at that
speed until the command station sends them a speed.

**The lap's or drive's own loco is covered.** The clear step, with power still off, sends `<m LOCO 0 0>`.
In the CommandStation-EX 5.6.6 source that command creates the loco's entry in the CSB1's table
(`DCC::setMomentum` → `LocoSlot::getSlot(locoId, true)`). A new entry starts at speed 0, forward
(`LocoSlot::prepare`: `speedCode=128`). The CSB1 keeps sending speed to every entry
(`DCC::issueReminders`), so from power-on that loco gets speed 0.

**Every other loco on the track is not covered.** For example, 6313 parked on a bypass while 645 runs:

1. The CSB1 restarts and forgets every loco.
2. The clear step's `<!>` (stop all) reaches only locos in the CSB1's table, and after a restart there are
   none. `<m LOCO 0 0>` adds only the run's own loco.
3. The person types `ON`. Power comes on.
4. A parked loco whose decoder remembers its speed runs at that speed. The CSB1 sends it nothing.

The person is watching and can cut power (Ctrl-C), but the lap does not expect it, and the checklist says
only that the main loop is clear.

### Decoder findings (read only, from the DecoderPro files on the Pi)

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

**3176 and 688:** no decoder is recorded on the Pi.

CV29 bit 2 lets a decoder run on DC. It does nothing while the CSB1 sends DCC, so it is noted here only for
completeness.

## Design

### 1. Speed 0 first, every time the CSB1's owner starts

In the clear step of the supervised lap and the supervised drive, track power is still OFF. After
`</ KILL ALL>`, `<!>`, the momentum reset and `</ FREE 1>`, the program sends `<t LOCO 0 1>` for **every
roster loco**: 6313, 3176, 645 and 688.

- **Why `<t>` and not only `<!>`.** `<t LOCO 0 1>` puts each roster loco in the CSB1's table at speed 0.
  From the moment power comes on, the CSB1 keeps sending speed 0 to it, which overrides a decoder's
  remembered speed. `<!>` alone reaches only locos already in the table, and after a restart there are
  none. `<m LOCO 0 0>` for every loco would also create the entries, but the CSB1 does not answer it, so
  it could not be checked. `<t>` is answered with `<l LOCO ...>`.
- **Each one is checked.** It must be answered by `<l LOCO ...>` at speed 0 within 1 s, or the run stops
  before `ON` with nothing powered.
- **It is reported:** "Speed 0 set for 6313, 3176, 645, 688. Track power is still off."
- **Direction.** DCC-EX's `<t>` needs a direction, so forward (`1`) is used. On a stopped loco this can
  only change which headlight is lit. See question 1.
- **Locos not in the roster** are not covered. The checklist gets the item "Only roster locos are on the
  track" (question 5).
- **A CSB1 restart during a run** already stops the run (stop sequence, power off), and nothing restarts
  it. Unchanged.
- **The dispatcher (later)** does the same step before any power-on, and never powers the track
  automatically after a restart.

New command strings, for the owner's approval:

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
2. Speed 0 first in the lap and the drive: the four `<t LOCO 0 1>` strings and their tests. This closes the
   gap above, so it comes first.
3. The written power-on rule and its test (section 2).
4. The last-known snapshot: the writer and the KITT LINK panel, with the KITT LINK App and Train Detection
   sessions.
5. The `CHECKED` gate in the lap and the drive.
6. The dispatcher, when it is built.

## Questions for the owner

1. Approve the four strings `<t 6313 0 1>`, `<t 3176 0 1>`, `<t 645 0 1>` and `<t 688 0 1>`, sent with
   track power off in every lap's and drive's clear step? Is forward OK as the direction?
2. Ask for `CHECKED` only after signs of an unclean end, or before every lap and drive?
3. Is KITT LINK the right writer of the snapshot, knowing that if it was closed when power was lost, the
   snapshot is older (and shows its time)?
4. 645: will you read CV122 in DecoderPro and, if "Remember Current Speed" is on, turn it off?
5. Add "Only roster locos are on the track" to the lap's and drive's checklists?
