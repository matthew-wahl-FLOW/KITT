# Supervised drive (locos 6313 and 645, test track)

The supervised drive lets you set a loco's speed from the Pi's keyboard while you stand at the test
track and watch it. It is a separate mode of the supervised lap: `lap_scheduler supervised --drive`.

> **The guardian covers the program, not the Pi.** A live drive starts a guardian process that sends the
> stop sequence if the drive program is killed or crashes (see "The drive guardian" below). If the Pi itself
> loses power or hangs, or the USB cable is pulled, the loco keeps going at its last speed, up to step 60 for
> 645, until track power is cut. Keep a hand on the track power.

The owner approved it on 2026-12-11 with these limits, which are fixed in the code (`DRIVE_LIMITS` in
`supervised_drive.py`):

| Loco | Top speed step | Notch | Mute | Approved |
|---|---|---|---|---|
| 6313 (default) | 24 (0, 4, ..., 24: 6 notches) | 4 steps | F8, asked every drive | 2026-12-11, "Approve all, build" |
| 645 (`--loco 645`) | 60 (0, 4, ..., 60: 15 notches) | 4 steps | none known: no question, no mute command | 2026-12-11, "645 is on the track not 6313. allow for changing speed up to 60. shorts will be addressed. right now turnouts set to not short." |

- Only these two locos. Any other `--loco` is refused before anything opens.
- Forward only. Set which way the loco faces by hand before you start.
- Step 24 is the same speed step as the test lap's `FWD(25)`. Step 60 is speed byte 61, about half of the
  126 steps. The caps are constants in the code, not command-line options.
- 645's functions have not been read from its decoder. The drive never turns a function on. The stop
  sequence's bell, lights and horn off commands (`<F 645 1 0>`, `<F 645 0 0>`, `<F 645 2 0>`), the
  same as the lap sends for 645, are unverified for 645: they may do something else, or nothing.
- Test track only. `--layout full` is refused: the full-size layout needs real occupancy and turnout
  sensors, and your typed checklist stands in for them on the test track only.
- No route, no EX-RAIL task, no turnout command. The drive never sets or moves a turnout.
- Run it from a terminal at the layout. SSH, mosh, tmux and screen sessions are refused, and so is
  input or output that is not a terminal. There is no password.
- `--checked` is refused: you type `Y` to every checklist item, and `ON` and `GO`, yourself. Nothing is
  pre-typed.

Code: `services/pi_services/supervised_drive.py`. Tests: `tests/unit/test_supervised_drive.py`.

## Practise first: --simulate

```bash
python3 -m services.pi_services.lap_scheduler supervised --drive --simulate
```

Add `--loco 645` to practise with 645's limits.

This runs the whole drive (checklist, ON, GO, the keys, the timers and the stop sequence) against a
stand-in for the CSB1 inside the program. It opens no port or device and no train moves. Use it to learn
the keys before a live drive. Each practice run writes a line with `mode=simulate` to the drive log.

## Run it

From the repo root, at the Pi, beside the oval:

```bash
python3 -m services.pi_services.lap_scheduler supervised --drive --port /dev/ttyUSB0
```

For 645:

```bash
python3 -m services.pi_services.lap_scheduler supervised --drive --port /dev/ttyUSB0 --loco 645
```

Without `--port` the port and baud rate come from the dispatch map. Before anything opens, the drive
checks the refusals above and that no other program holds the CSB1 port. If another program holds it, the
drive names it and stops: close it first.

The check is made again right after the port opens. If a program opened the port while you were typing the
checklist, the drive closes the port again before it sends anything and names that program. You see
"The port was not opened; nothing was sent."

While it runs, the drive holds the port alone (flock plus exclusive mode), so no other program, including a
browser's Web Serial, can open it. KITT LINK shows every command and reply on the CSB1 link, treats the
drive as a running lap, refuses to start a second one, and its **■ STOP LAP** button stops the drive.

### What you see and type

1. A banner: the loco, forward only, its top speed step, no route, no turnouts, the port,
   "Ctrl-C at any time: emergency stop and track power off", and the guardian line with the loco's cap
   ("DRIVE GUARDIAN: if this program is killed or crashes, a separate guardian process sends the stop
   sequence. It cannot help if the Pi loses power or hangs, the USB cable is pulled, both programs are
   killed, or this program is frozen (SIGSTOP): then loco 645 keeps going at up to step 60 until track power
   is cut. Keep a hand on the track power."), then "Nothing on the CSB1 stops the train if this Pi stops."
2. Your name (from `--name`, else `KITT_OPERATOR`, else your login) and, for 6313 only, the mute question.
   Type `Y` or `N`. The answer is saved for KITT LINK's **MUTE** button, and MUTE presses during the drive
   reach it. For 645 the drive says "No mute function known for loco 645": no question, no mute command,
   and the MUTE button does not reach the drive.
3. The checklist. Type `Y` to each item, one at a time. Nothing is pre-typed, and anything else cancels.
   1. The loco is on the main loop, stopped, and facing the way it should go (the drive runs forward only).
   2. Turnouts 1 and 2 are closed and the main loop is lined, with both turnouts of each bypass pair
      matching (check by eye). The drive never sets or moves a turnout.
   3. The turnouts are set so nothing shorts (check by eye): the B5/B6 shorts are not fixed yet. Added
      2026-12-11: B5 shorted with T3/T4 closed and B6 with T3/T4 thrown, and the owner has set the
      turnouts to a position that does not short.
   4. The main loop is clear of people, hands, tools and other trains.
   5. You can see the whole oval from this keyboard.
   6. You can reach the track power cut. If you pull track power by hand, press Ctrl-C before you restore
      it: the CSB1 keeps the last speed.
4. The port opens and is checked again for other programs. The drive guardian starts and reports ready
   before anything is sent; if it does not start within 10 s, the port is closed again and nothing is sent. Leftover tasks and speeds are cleared with track power off (`</ KILL ALL>`, `<!>`,
   momentum reset, `</ FREE 1>`), the same clear step as the supervised lap. A CSB1 restart is waited out.
5. Type `ON`. Track power comes on and is checked for faults. Then the mute answer is sent.
6. `<m LOCO 120 56>` (`<m 6313 120 56>` or `<m 645 120 56>`) sets the lap's own momentum, so speed changes are gentle. If the CSB1 refuses it
   (`<X>`), the drive stops here.
7. Type `GO`. The drive sends `<t LOCO 0 1>` (speed 0, forward). The train does not move. The CSB1 must
   answer with an `<l LOCO ...>` line that reads forward, step 0, within 2 s, or the stop sequence runs.
   Keys typed before this point are thrown away.
8. Drive with the keys below. One status line shows the speed, the CSB1's last report and the time left.

### Keys

| Key | What it does |
|---|---|
| Up or `+` | One notch (4 steps) faster. At most one notch per second: extra presses are dropped, not saved up. |
| Down or `-` | One notch slower, at once. |
| SPACE or `0` | Speed 0. The train eases to a stop through momentum. Track power stays on. |
| Enter | "Still watching". Sends nothing; resets the attention timer. Use it to show you are watching. |
| `q` | Finish: speed 0, wait until the CSB1 reports step 0 plus 1 s, then the stop sequence. If step 0 is not reported within 3 s of the speed-0 answer, the stop sequence runs anyway. |
| Ctrl-C | Emergency stop: the stop sequence at once, track power off. |

A terminal cannot see a key being released, so there is no hold-to-run. Ctrl-S, Ctrl-Q, Ctrl-\\ and
Ctrl-Z do nothing during the drive, so they cannot freeze or suspend it. The terminal is put back as it was
when the drive ends.

When it ends you see either "The CSB1 confirmed track power is off." or "STOP NOT CONFIRMED: pull track
power by hand and check the train." If you see the second one, cut track power at once.

## Automatic stops

The stop sequence is the supervised lap's: `</ KILL ALL>`, `<!>` (emergency stop), a short pause, `<0>`
(track power off), `</ FREE 1>`, momentum reset (`<m LOCO 0 0>`), then bell, lights and horn off (unverified for 645). Power-off counts as confirmed only when the CSB1 answers `<p0`. It runs on
every path once the port is open:

- `q`, Ctrl-C, KITT LINK's **■ STOP LAP**, closing the terminal window (SIGHUP), SIGTERM and SIGQUIT.
- Any track fault reported by the CSB1 (OVERLOAD, FAULT, ALERT), at once. There is no 5 s grace period
  as in the lap.
- Any `<p0` line (power went off), a CSB1 restart, or a `<X>` refusal.
- A link error: the port closed or failed (EOF, EIO).
- A speed command that is not answered within 1 s, or is answered with reverse, an emergency stop, a step
  above the loco's cap (24 or 60), or a step outside the range from the old speed to the new one.
- A report of a step above both the speed sent and the last report (the loco sped up on its own).
- The drive loop not ticking for 2 s (a watchdog thread interrupts it).

Timers:

- Moving with no Enter and no key that changed the speed for 15 s: the terminal beeps. At 20 s the train
  eases to speed 0 with power on; press Up to carry on. Up at the top speed, or an extra Up within a second,
  does not count: press Enter to show you are watching.
- Speed 0 sent but the CSB1 still reports a step above 0 after 25 s with no key: the stop sequence runs.
- 5 min at speed 0: the drive finishes.
- 10 min from GO: the drive finishes. No speed-ups in the last 30 s.

Output to the terminal never holds up the drive: if the terminal stops reading, lines are dropped, not
waited for.

## The drive guardian

Code: `services/pi_services/drive_guardian.py`. Tests: `tests/unit/test_drive_guardian.py`.

A live drive starts one guardian process right after the port opens, before it sends anything (a
simulation has none). The guardian never opens the port. It gets the drive's own open port, so the drive's
lock and exclusive mode stay held while either program has it, no other program can take the port, and the
CSB1 cannot be reset by a new open.

- At start the guardian sends KITT LINK one event ("drive guardian waiting: sends nothing unless the drive
  ends without a confirmed stop"), so KITT LINK counts it as a tapped holder of the port and keeps showing
  the CSB1 as live. A KITT LINK started later, which never saw that event, recognises the guardian from its
  command line instead. After that, while the drive runs, it only waits. It does not read the port, so it cannot
  take the CSB1's replies away from the drive.
- When the drive's own stop sequence has run and the CSB1 confirmed power off, the drive releases the
  guardian, which exits without sending anything.
- If the drive ends any other way (killed with SIGKILL, killed by the out-of-memory killer, crashed, or
  finished with the stop not confirmed), the guardian sends the same stop sequence for that loco, exactly:
  `</ KILL ALL>`, `<!>`, a pause, `<0>`, `</ FREE 1>`, the momentum reset, then bell, lights and horn off.
  It throws away any CSB1 replies the drive never read, waits 1 s for `<p0`, and closes the port. Then it
  writes a `mode=guardian` line to the drive log and prints a line on the terminal if it can within 2 s:
  either "the CSB1 confirmed track power is off" or "NOT confirmed: pull track power by hand and check the
  train". In KITT LINK the takeover, its commands and the CSB1's replies show under `drive_guardian`.
- When the drive closes the port without a confirmed stop and the guardian is still running, it closes
  without unlocking, so the guardian keeps the port's lock (and its exclusive mode) for the stop sequence.
- The guardian ignores Ctrl-C, Ctrl-Z, closing the terminal window, SIGTERM and SIGQUIT, and runs in its
  own session, so the keys and signals that stop the drive leave it running to check the stop.
- The drive checks that the guardian is still running, and not stopped (SIGSTOP, read from /proc), on every
  tick and before every command it sends except the stop sequence. So once ON is typed, power is not
  switched on if the guardian has gone. If it has, the drive runs its own stop sequence.
- The drive asks the out-of-memory killer to pick the drive before the guardian.
- When the drive closes the port, a guardian that was released or found stopped is killed if it has not
  exited within 1 s, so it cannot keep the CSB1 port in exclusive mode.

## The gap when the Pi stops (accepted for the test track only)

Nothing on the CSB1 stops a speed set with `<t>`. The test lap stops itself on the CSB1 after 45 s; the
drive does not. The guardian covers the drive program dying. It cannot help when:

- the Pi loses power or the kernel hangs;
- the USB cable is pulled, or the CSB1 freezes;
- both the drive and the guardian are killed at once;
- the drive is frozen but still alive (another program sends it SIGSTOP). The drive's own watchdog covers a
  stalled drive loop, not a stopped process. (A stopped guardian is caught: the drive stops the train.)

In those cases the loco most likely keeps running at its last speed, at most step 24 for 6313 or step 60
for 645, until you cut track power. Your hand on the track power cut is the stop.

The owner accepted this gap on 2026-12-11 for supervised drives on the test track only, with a person
within reach of track power. It is an exception to "EX-RAIL must stay safe with the Pi offline" and to
docs/SAFETY.md ("loss of communication must result in a safe state"). The guardian was planned before the
cap was raised or another loco allowed. The owner allowed 645 up to step 60 first, and the guardian
followed in the next PR.

## Power-cut drill

If you cut track power by hand during a drive:

1. Cut track power.
2. Press Ctrl-C in the drive's terminal. Wait for it to finish its stop sequence.
3. Only then restore track power.

The CSB1 keeps the stored speed. If you restore power before the stop sequence has run, the loco starts again
at the speed it had.

## Log

Each run writes one line to `services/data/supervised_drives.log` (not in git): time, `mode=live` or
`mode=simulate`, operator, loco, cap, highest step confirmed, duration, how it ended, and whether
power-off was confirmed. It is kept apart from `supervised_laps.log`, so lap statistics never count a
drive as a lap.

## Bench test (build plan step 3): first real speed commands

Not done yet. Put the loco (645 is on the track now) on the oval with your hand on track power. Use low
notches only (step 8 at most). Record the results below. If `<l LOCO ...>` does not come back as expected,
stop: the speed confirmation must be redesigned before any further driving. The examples below use 6313;
for 645 read 645.

These were read from the firmware source and have not been checked on the flashed CSB1
(CommandStation-EX 5.6.6). The bench test must check each one:

- [ ] `<m 6313 120 56>` is accepted (no `<X>`).
- [ ] GO's `<t 6313 0 1>` is answered by `<l 6313 ...>` that reads forward, step 0.
- [ ] Every changed `<t>` is answered with `<l 6313 ...>` within 1 s. Note whether the CSB1 reports the
      momentum ramp or only the target step.
- [ ] Command-station momentum (`<m 6313 120 56>`) applies to `<t>` speed commands (the train eases).
- [ ] `<!>` stops the train at once, without the momentum ramp (also still open in docs/lap-test.md).
- [ ] A single press of each of these confirms power off ("The CSB1 confirmed track power is off."):
      SPACE then `q`, `q`, Ctrl-C, KITT LINK's **■ STOP LAP**, closing the terminal window,
      `kill -TERM <pid>`.
- [ ] The 20 s attention stop eases the train to 0 with power on.
- [ ] What the physical power cut actually cuts (track, booster or the CSB1's own supply).
- [ ] Which turnouts the train passes on today's test track, and whether checklist item 2 names them
      correctly (the flashed sketch knows turnouts 1 and 2).

Record:

| Date | Operator | Check | Result | Notes |
|---|---|---|---|---|
| | | | | |

## Oval session (build plan step 4)

Not done yet. Only after the bench test above passes.

- [ ] Climb notch by notch to step 24. Check that 24 looks like the test lap's speed (`FWD(25)`).
- [ ] 645 only, after the checks at 24 pass: climb on to step 60 one notch at a time, watching the curves.
- [ ] SPACE stop from 24. Time the stop (expected about 1.3 to 1.6 s; unmeasured).
- [ ] Ctrl-C at 24: an instant stop and power off confirmed.
- [ ] The power-cut drill: cut power, press Ctrl-C, then restore. The train stays stopped.
- [ ] With your hand on track power: `kill -9` the drive at notch 4. The guardian should stop the train and
      print "the CSB1 confirmed track power is off"; the drive log gets a `mode=guardian` line.
- [ ] What the CSB1 does when the USB cable is pulled while 6313 moves (expected: it keeps the last speed).

Record:

| Date | Operator | Check | Result | Notes |
|---|---|---|---|---|
| | | | | |

## Not covered

- Pi power loss, a kernel hang, a pulled USB cable, a frozen CSB1, both programs killed at once, or a
  stopped (SIGSTOP) drive: see the gap above.
- A CSB1 that hangs with the USB link still up is not noticed between key presses. Liveness is checked
  only on each speed change and by link errors.
- Reverse, locos other than 6313 and 645, a speed above step 24 (6313) or 60 (645), the full-size layout,
  and starting the drive from KITT LINK or the Throttle window. Each needs the owner's approval first.
