# Throttle test lap (design)

Status: **design only, for the owner's decisions.** Nothing is built. The questions are at the end.

The owner asked, on 2026-12-12: "have someone create a test lap that uses the throttle. (run for 5 min)".

## What it is

A supervised test run on the test oval in which **KITT itself sets the loco's speed** with the supervised
drive's throttle commands, on a fixed timetable, for about 5 minutes, then stops. Today's test lap is
different: the Pi only starts the CSB1's EX-RAIL `SEQUENCE(201)`, which drives the loco for 45 s. Today's
supervised drive is different too: a person sets every speed with the keys.

It would run as a new mode of the supervised drive:

```bash
python3 -m services.pi_services.lap_scheduler supervised --throttle-lap --loco 6313 --simulate   # practise
python3 -m services.pi_services.lap_scheduler supervised --throttle-lap --loco 6313 --port /dev/ttyUSB0
```

## The owner's limits for the throttle lap (2026-12-12)

Asked "which loco and target speed?", the owner answered: **"any loco in roster. 60"**. That widens the limits
**for the throttle lap only**:

- **Any roster loco:** 6313, 3176, 645 or 688, one at a time.
- **Target step 60**, in notches of 4 (step 60 is speed byte 61, about half of the 126 steps).
- Forward only, test track only (`--layout full` refused), no route, no turnout command, at most one notch
  faster per second.
- **Developer mode** (PR 137): the throttle lap refuses to start unless it is handed the developer token record.

The manual supervised drive is **not** changed: 6313 up to step 24, 645 up to step 60, as approved on 2026-12-11.

### The exact command strings (to be pinned)

The throttle lap gets its own allowlist per loco. These strings are new for it (some already exist in the drive
or the lap; listed in full so the test pins exactly this set). The owner's approval of the code PR's merge is the
sign-off on exactly these strings; the allowlist test records 2026-12-12 and the owner's words.

For each LOCO in 6313, 3176, 645, 688:
- `<t LOCO N 1>` for N = 0, 4, 8, 12, 16, 20, 24, 28, 32, 36, 40, 44, 48, 52, 56, 60 (16 strings per loco,
  64 in all);
- `<m LOCO 120 56>` (gentle speed changes, the lap's own momentum) and `<m LOCO 0 0>` (momentum back to none,
  in the clear and stop sequences);
- the lap's clear, power and stop commands for that loco (`<0>`, `</ KILL ALL>`, `<!>`, `</ FREE 1>`,
  `<1 MAIN>`, `<F LOCO 1 0>`, `<F LOCO 0 0>`, `<F LOCO 2 0>`), and 6313's mute pair `<F 6313 8 1>` /
  `<F 6313 8 0>`;
- the safe start's four `<t 6313 0 1>`, `<t 3176 0 1>`, `<t 645 0 1>`, `<t 688 0 1>` (PR 124).

Nothing else: no `</ START>`, no `</ RESERVE>`, no turnout command, no reverse, nothing above step 60.

### Per loco: what makes step 60 a risk

No loco has ever run at step 60 on the test track. The test lap runs at step 24. **The real speed at step 60 is
not known for any loco**: there is no calibration yet. The first runs should climb in stages over separate runs
(24, then 36, then 48, then 60), timing a lap each time, with the owner watching the curves.

| Loco | Decoder (from DecoderPro files on the Pi) | At step 60 |
|---|---|---|
| 6313 | SoundTraxx Tsunami2 (read 2026-12-09); decoder momentum CV3/CV4 = 0 | Never above step 24. CV29 still 38 in the roster (34 approved, not written yet). |
| 645 | ESU LokPilot 5 (older roster in the Trash, 2026-08-07, CV7 = 0 so possibly defaults) | Saved **CV3 = CV4 = 11**: decoder momentum on top of the CSB1's, so gentle stops take longer than 6313's. CV122 "Remember Current Speed" on (the safe start covers it). |
| 3176 | ESU LokSound Select (same older roster, possibly defaults) | Saved **CV3 = 16, CV4 = 12**: decoder momentum, longer gentle stops. Its function map and mute are unknown. Never run on the oval. |
| 688 | ESU LokPilot 5 (same older roster, possibly defaults) | A **cabless booster** (MLW M420B). Whether it has a motor and runs on its own at all is **not known**: check it at a low step first. Saved CV3 = CV4 = 11. Lights and horn may do nothing. |

For every loco: read the decoder in DecoderPro first (CV3, CV4, CV5, CV29, CV122), because the saved values may
be defaults. Decoder momentum delays the gentle stops (ease-down, SPACE, `q`, the attention timer). The
emergency stop `<!>` in the stop sequence is meant to stop at once regardless of momentum (NMRA). That is on the
bench test list and has not been checked on these decoders.

**The curves:** the oval's curve radius and the speed a train can take them at are not measured. Watch the first
runs at each stage for wheels lifting, and stop at once if a train rocks.

**The B5/B6 shorts:** B5 shorts with T3/T4 closed and B6 with T3/T4 thrown (owner, not fixed yet). A train at
step 60 that reaches a shorting block makes a hard short. The throttle lap stops at the first fault, with no
grace period. The turnouts must be set so the path round the loop does not short (checklist, by eye).

## What stays exactly as it is

The throttle lap is the supervised drive with its keys replaced by a timetable. Apart from the limits above,
everything is the drive's, unchanged:

- **The same gates:** run from a terminal at the layout (SSH, tmux and screen refused); the typed checklist,
  one item at a time; the safe start with track power off (PR 124, merged); `ON` and `GO` typed in full.
- **The same protection:** every `<t>` must be answered within 1 s by the matching `<l LOCO ...>`, a report
  above the speed sent stops it, any track fault stops it at once (no grace), a CSB1 restart or `<p0` stops
  it, the stall watchdog, the drive guardian (PR 84) if the program dies, and the stop sequence on every
  exit path (Ctrl-C, KITT LINK's ■ STOP LAP, closing the window, SIGTERM).
- **The accepted gap**, as for the drive: if the Pi itself loses power or hangs, or the USB cable is pulled,
  the loco keeps its last speed (up to step 60) until track power is cut. A person stays within reach of
  track power.

## The timetable (proposed; question 2)

From `GO`, to the target step 60 (a lower target for the first staged runs):

| Time from GO | KITT sends | Speed |
|---|---|---|
| 0:00 | `<t LOCO 0 1>` (GO, as the drive) | 0 |
| 0:02 to 0:16 | one notch a second: 4, 8, ..., 60 | climbs to 60 |
| 0:16 to 4:40 | nothing new; KITT checks every report stays at or below the target | 60 |
| 4:40 to 4:54 | one notch down a second: 56, 52, ..., 0 | eases to 0 |
| until step 0 is reported, plus 1 s | nothing | 0 |
| then | the stop sequence: track power off, confirmed by `<p0` | off |

About 5 minutes plus the stop. With the momentum `<m LOCO 120 56>` each change is gentle. For a loco with
decoder momentum (645, 3176, 688 as saved), the ease-down may take longer than 14 s: KITT waits for step 0 to be
reported, up to the drive's limit, before the stop sequence.

## Supervision for 5 minutes (question 5)

The drive's attention timer expects a key that changes the speed, or Enter, at least every 15 s, and eases
the loco to 0 at 20 s. In the throttle lap KITT changes the speed, so those changes must **not** count as a
person watching. Two choices:

- **A. Keep the attention timer (recommended).** The person presses Enter at least every 15 s for the whole
  run. The terminal beeps at 15 s, KITT eases the loco to 0 at 20 s and then runs the stop sequence. This
  is the only proof on the test track that someone is still watching, because there are no detectors.
- **B. No attention timer.** The person watches; the guardian, the stop paths and the 10 min session limit
  remain. Simpler for 5 minutes, but nothing notices a person who has walked away.

The person can always: Ctrl-C or ■ STOP LAP (stop sequence at once), SPACE (ease to 0 now and finish).
Up and Down are ignored in the throttle lap, so a person cannot change KITT's timetable.

## The lamp

While the loco is known running (KITT has sent a step above 0 and the CSB1 reported it), the track-power
lamp blinks green, as in today's lap with `--lamp` (letters `B`, `G`, `R`, `F` through `mega_feed`; no new
write path). After the stop sequence it shows unknown. For the throttle lap the lamp link is **always on**, not
an option: if `mega_feed` is not reachable, the run says so before `ON` (whether it then refuses is the same
owner question as for the LIVE TEST light). The LIVE TEST light (PR 135) is not optional either: it is told by
the CSB1 link itself, so the throttle lap shows on it whatever the lamp does.

## What ends it early (question 4)

Proposed, all running the stop sequence: Ctrl-C, ■ STOP LAP, SPACE (after easing to 0), a track fault, a
`<p0`, a CSB1 restart, a missing or wrong speed reply, a report above the cap or above the speed sent, the
attention timer (if kept), the program stalling, a lost terminal. The test track has no working block
detector yet (the B1 BD20 reads occupied with no loco), so no occupancy or RFID reading can end it today.

## Logs

One line per run in `services/data/supervised_drives.log` with `mode=throttle-lap` (or
`mode=throttle-lap-simulate`): loco, target, top step reported, how long it ran, how it ended, power off
confirmed. Kept apart from the lap log, so lap statistics are unchanged.

## Build plan (after the owner's answers)

1. A timetable "key source" for the drive (in place of the terminal keys), with `--throttle-lap`, its own
   pinned allowlist per loco (the strings above), the developer-mode check, `--simulate` first; tests against
   the drive's fake CSB1 (no device), including every stop path and that KITT's own speed changes never count
   as watching.
2. The lamp: always on for the throttle lap (as `--lamp` in the lap).
3. Docs: `docs/supervised-drive.md`.
4. Bench runs with the owner's yes in the session: DecoderPro reads first, then staged targets (24, 36, 48, 60)
   per loco, timing a lap each time.

## Questions for the owner

Answered 2026-12-12: **which loco and target**: "any loco in roster. 60" (above).

2. **The speed profile:** climb a notch a second to the target, hold, ease down a notch a second, as in the
   table? And the staged first runs (24, 36, 48, 60)?
3. **5:00 exactly, or about 5 minutes?** Proposed: the ease-down starts at 4:40, then the stop sequence once
   step 0 is reported.
4. **What ends it early:** the list above. Anything to add or remove?
5. **The attention timer:** A (Enter at least every 15 s, recommended) or B (no attention timer)?
6. Does it run only by hand (supervised), never on the schedule? Proposed: by hand only.
