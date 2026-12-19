# Two laps at once in developer mode, separated by timing (design)

Status: **design only, for the owner's decisions.** Nothing is built. The questions are at the end.

The owner asked, on 2026-12-12: "have someone work on making dev mode allow multiple test laps
simultaneously", and answered the separation question (PR 137, L1): **"Developer mode may rely on timing on
the test track"**. So on the test track, in developer mode only, two trains may run on the main loop at the
same time **with nothing but timing keeping them apart**. No detector, no block reservation and no turnout
protects them. This design makes timing as safe as timing can be. It does not make it as safe as detection.

## Limits (unchanged except where the owner widened them)

- **Developer mode only**, with the "Several laps at once" switch (PR 137 section 8: G1 the switch, OFF by
  default; G3 the program's own check; G8 back to one lap when developer mode ends). Normal and admin modes stay
  one lap at a time. The program refuses a second loco unless it is handed the developer token record; no
  command-line flag alone unlocks it.
- **Exactly these two locos, pinned by number: 6313 and 645**, each at or below its manual-drive cap (6313 step
  24, 645 step 60), forward only, test track only (`--layout full` refused). The list is fixed in the code and
  its test, not taken from `DRIVE_LIMITS` or the throttle lap's wider set (PR 134), so a loco added there later
  does not qualify here without a new approval.
- **One program owns the CSB1:** one `lap_scheduler supervised` run drives both locos. Never two lap programs.
- **One guardian for both (a change to PR 84).** Today the guardian takes one loco's stop sequence. For this
  run it takes the combined one: `</ KILL ALL>`, `<!>`, `<0>`, `</ FREE 1>`, then each loco's momentum reset and
  function-off commands. Power off stops both either way.
- No new command strings: both locos' drive allowlists (`<t LOCO N 1>` notches, `<m LOCO 120 56>`), the
  clear and stop sequences, and the safe start (PR 124).

## How the trains are kept apart

### Driven by KITT's throttle, not by EX-RAIL

Each train runs the throttle test lap's timetable (PR 134): KITT sets its speed with `<t LOCO N 1>`. Not
EX-RAIL `SEQUENCE(201)`: two copies of the 45 s sequence cannot be started or stopped together exactly, they
reserve and free the same block, and their speed (25) cannot be matched to each loco. With the throttle, one
program starts, changes and stops both in the same tick.

### Speeds matched by measurement (calibration)

The same speed step does not move two different locos at the same real speed (different decoders, motors,
gearing and decoder momentum). Timing only works if both take the same time to go round. So, before any
two-train run:

1. **Measure each loco alone, on the exact path the run will use** (the same turnout settings), with a
   single-loco throttle lap at a chosen step: the person times several laps with a stopwatch, pressing Enter at
   each pass of a mark. KITT records them in `kitt/locos/lap-calibration.toml`: loco, step, path, every lap
   time, the time to reach the step from 0 (ramp) and to stop from it (ease), date, who measured.
2. **Pick a step for each loco** from its approved notches so their mean lap times agree within the tolerance
   (question 3; proposed 5 %). 6313 may run below step 24 to find a match. If no pair of approved notches
   matches, the run refuses.
3. The run refuses if either calibration is missing, on a different path, or older than the allowed age
   (question 3).

### The gap budget

All gaps are measured as the clear track between the trains, nose to tail, as a share of the loop length L
(measured once, with the two trains' lengths lA and lB):

- **Starting gap.** At best each clear gap is (L − lA − lB) / 2. Placement is by eye, so KITT assumes only a
  conservative **40 % of L** minus the trains' lengths, not the best case.
- **Worst-case closure rate** r, as a share of a lap per lap: the tolerance between the two mean lap times **plus
  the spread of each loco's calibration laps** (slowest minus fastest, over the mean), which covers stopwatch
  error and lap-to-lap variation.
- **Fixed offsets** from different ramps and eases (decoder momentum: 645 has it, 6313 does not), taken from the
  measured ramp and ease times: the distance one train can gain on the other while starting and stopping.
- **Minimum gap** never allowed to be reached: proposed 15 % of L.
- **Run-length cap:** t_max = T × (starting gap − offsets − minimum gap) / r, with T the slower mean lap time,
  and never more than 5 minutes. If t_max is below one lap, the run refuses.

### Half a loop apart, started and stopped together (recommended; question 2)

- The person places the two trains **about half a loop apart**, both facing forward, and confirms it on the
  checklist (by eye).
- Both start in the same tick, with the same profile shape (one notch a second up to each loco's matched step,
  the same `<m LOCO 120 56>`), hold, and ease down together. Any stop eases or stops both together.

### Nose to tail, the second started half a lap later (question 2)

If both must start from the same place, the second starts **exactly T/2 after the first** (T the first train's
mean lap time, both with the same ramp, so the offset is the same from start to start). The timing is exact on
the Pi; the uncertainty is in T, and the gap budget above applies **both ways**: the second train must not be
closer than the minimum gap to the first ahead of it, nor the first to the second ahead of it round the loop.
There is no one-sided margin: half a lap is the only start that leaves both gaps equal.

## If the Pi stops: nothing stops the trains (question 7)

**Nothing on the CSB1 stops a speed set with `<t>`.** The cap, the timetable, the run-length limit and every
stop rule above are enforced by KITT on the Pi. If the Pi loses power, hangs or reboots, the USB cable is
pulled, or the CSB1 stops listening, **both trains keep running at their last speed**, with no cap and no end.
With any speed mismatch they close on each other at the mismatch rate until **they collide**, and nothing but a
person cutting track power stops that. The drive guardian (PR 84) cannot help: it runs on the same Pi.

The owner accepted this gap on 2026-12-11 for **one** loco ("a guardian process must land before the cap is
raised or other locos are allowed"). With two trains the consequence is a collision, not one runaway train, so
it needs its own decision. Ways to close or shrink it (question 7):

- **A. A CSB1-side watchdog (recommended before any two-train run).** An EX-RAIL task on the CSB1 that turns
  track power off (`POWEROFF`) unless the Pi has sent a keep-alive within a few seconds. Works with the Pi
  dead. Needs a sketch change, a new keep-alive command string and a CSB1 reflash: each needs the owner's yes.
- **B. EX-RAIL sequences instead of the throttle.** Each train runs a fixed-length EX-RAIL sequence that stops
  by itself, as today's 45 s lap does: with the Pi dead, both still stop at the end of their sequence. The
  price: start and stop are not in the same tick, and the speed is the sketch's, not matched per loco.
- **C. Accept it on the test track**, with the owner's hand on track power for the whole run, and the banner
  saying so.

Until the owner decides, the run refuses a second loco.

## What stops everything

**Any of these runs the one stop sequence** (`</ KILL ALL>`, `<!>`, `<0>` track power off, confirmed by
`<p0`): Ctrl-C, KITT LINK's STOP / STOP ALL, `q`, any track fault or short on either train (no grace period),
a CSB1 restart or `<p0`, a missing or wrong speed reply for either loco, a report above either loco's cap or
above its speed sent, the attention timer, the program stalling, a lost terminal, the guardian if the
program dies, **leaving developer mode or its timeout** (PR 137 G5), B1's detector disagreeing with the
timing or going silent (below), and the run-length cap. One train stopping always stops the other: it then ends
the run. A short is not traced to one train; everything stops.

**Developer mode's idle timer during a run:** the run refuses to start unless developer mode has at least the
run-length cap plus 2 minutes left. Nothing extends it during the run; if it runs out anyway, that is "leaving
developer mode" and everything stops.

## B1's detector

The only detector on the test track is the BD20 on B1, read through `kitt_mega` (flashed 2026-12-12), which
reports `OCC B1 ...` once a second. With the earlier firmware it read OCCUPIED with no loco; with `kitt_mega` it
read CLEAR with track power off; it has **not been commissioned** with a loco on B1 and track power on. It is not
used until it is. Once it is, KITT predicts from the timing when each train should be in B1, and stops
everything on **any mismatch** (occupied when no train should be, clear for too long when one should be) and on
**silence** (no `OCC B1` line for 2 s: the Mega or `mega_feed` is gone, so the check is blind). It is a check,
never the thing that keeps them apart.

## What the person sees and does

- A banner, in the terminal and in KITT LINK, for the whole run, with PR 137 G9's words: **"Several laps at
  once: the trains are kept apart by timing only. KITT cannot see where they are. If this Pi stops, both trains
  keep running: cut track power. Watch the track, with a hand on track power."** The checklist asks the person to
  type that they are watching, with a hand on track power, before `ON` (G9).
- The checklist, one item at a time, typed in full: each loco on the main loop, stopped, facing forward; the two
  trains about half a loop apart (or nose to tail, for the start gap); turnouts set so nothing shorts **and so
  both trains take the same path round the loop**; the loop clear of people and other trains; the whole oval in
  view; a hand on the track power cut; and, after each pass during the run, **T3 and T4 unchanged** (watched,
  see below).
- The safe start (PR 124) for all four roster locos with track power off, then `ON` once and `GO` once (both
  trains start together).
- Attention: one attention timer for the run, as the throttle lap decides (PR 134, question 5). KITT's own speed
  changes never count; one Enter from the person counts for both trains.
- The track-power lamp blinks green while either train runs; the LIVE TEST light (PR 135) shows Live.
- Mute: 6313's F8 as the drive does; 645 has no known mute.
- Logs, all **before anything moves** and at the end (PR 137 G7, which should be updated to name this one log):
  - a **strict admin-audit line** at the start (user, `level = developer`, the developer session id, the two
    locos and their steps): if it cannot be written, the run does not start;
  - **one log, the drive log** `services/data/supervised_drives.log`: a start line and an end line with
    `mode=two-trains`, the developer session id, both locos, their steps, the calibration used, the run-length
    cap, how it ended, power off confirmed. Kept out of the lap log, so lap statistics are unchanged.

## The B5/B6 shorts and T3/T4

The owner reported that B5 shorts with T3/T4 closed and B6 with T3/T4 thrown, and set the turnouts to a
position that does not short. If that position has T3 and T4 set opposite ways, **each train trails through one
turnout set against it** on every lap. A trailing train can push some turnouts over (spring or power-routing
points), which would change the path, or the polarity, for the train behind: a derailment or a hard short at
speed.

So (question 6): which setting exactly, and does trailing through it move the points? Calibrate on exactly that
path. During the run the person watches that **T3 and T4 are unchanged after each pass** (checklist). Or refuse
two-train runs until the B5/B6 shorts are fixed and both trains can run with each bypass pair matching.

## Build plan (after the owner's answers, and after PR 134)

1. The calibration file and a single-loco "time a lap" helper (the person presses Enter at each pass of a mark).
2. Two locos in the throttle lap: one program, both plans, one allowlist, the guardian's combined stop sequence,
   the developer-mode check (PR 137 G1, G3, G5, G7, G8), the gap budget and run-length cap.
3. `--simulate` first; tests against the fake CSB1 for every stop path, the calibration checks and the run-length
   cap.
4. A first live run with the owner's yes in the session, at low steps, short.

## Questions for the owner

1. **Which mechanism:** KITT's throttle (recommended) or two EX-RAIL lap sequences?
2. **Placement:** half a loop apart and started together (recommended), or nose to tail with the second
   started exactly half a lap later?
3. **Calibration:** stopwatch laps per loco on the exact path, matched within 5 %? How old may a calibration be
   (proposed: same day)? The minimum gap (proposed 15 % of the loop)?
4. **Run length:** capped from the gap budget (conservative 40 % start, worst-case closure) and never more than
   5 minutes?
5. **B1's detector:** use it as a stop-all check once it is commissioned?
6. **The path round the loop:** which T3/T4 setting, and does a train trailing through it move the points? Or
   refuse two-train runs until the B5/B6 shorts are fixed?
7. **If the Pi stops:** A, a CSB1-side watchdog that cuts track power (recommended, a sketch change and a
   reflash); B, EX-RAIL sequences that stop by themselves; or C, accept it with a hand on track power?
