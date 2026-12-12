# Scheduled lap test (loco 6313)

Status: on `main`. The sketch is built for the CSB1's ESP32 and flashed (see "Flashed build"). The
scheduler and supervised lap still default to dry run, and no live lap has been run yet: the bench
checks below come first.

## What it does

At 08:00, 12:00 and 17:00 (Pi local time) loco 6313 does one lap of the main loop:

1. `ROUTE(101)` takes the main-loop block with `IFRESERVE`, which never waits. If the block is
   already held, the lap is dropped and the loco is not touched.
2. The route sets turnouts 1 and 2 for the main loop and starts `SEQUENCE(201)` driving 6313.
3. Lights (F0) and bell (F1) on, then three short horn blasts (F2): `HORN_ON_MS` (500) each,
   `HORN_GAP_MS` (1500) apart. At 400/300 ms and again at 500/700 ms 6313 sounded only two of the
   three (2026-12-10), although the CSB1 sent all three: a blast that starts during the previous
   one's release sound merges into it.
4. Forward at speed 25 for 45 seconds, the placeholder lap, with bell and lights still on. The
   command station eases the start (about 2.5-3 s to speed 25).
5. Stop. The gentle stop takes about 1.6 s and runs inside a 2 s wait. Then set 6313 back to
   abrupt stops, three horn blasts with the loco stopped, bell and lights off, and release the
   main-loop block. The whole run is about 58 s from `GO`.

| Part | Where |
|---|---|
| The lap itself | `ROUTE(101)` and `SEQUENCE(201)` in `kitt/ex-csb1/myAutomation.ino` |
| When it runs | `services/pi_services/lap_scheduler.py` asks the dispatcher to start target `lap_test` |
| Dispatch target | `[targets.lap_test]` in `services/dispatch/map.example.toml` |
| Supervised live lap | `services/pi_services/supervised_lap.py`, `lap_scheduler supervised` |
| Tests | `tests/unit/test_lap_scheduler.py` (53), `tests/unit/test_supervised_lap.py` (33) |

The Pi never sends throttle or function commands. It only sends `</ START 101>` through the
dispatcher, so all dispatcher rules apply (docs/dispatch-design.md).

## Supervised live lap (test track, early testing)

For early testing, before any occupancy sensor exists: one timed lap on the real train, with a
person watching. It does not use the dispatcher, which stays locked for unattended runs.

To set 6313's or 645's speed from the keyboard instead of running the timed lap, see the supervised drive (`docs/supervised-drive.md`).

```bash
python3 -m services.pi_services.lap_scheduler supervised --port /dev/ttyUSB0 --checked
```

Or from KITT LINK: the **Test & routes** tab's **▶ Run supervised test lap** button (admin mode) runs the same command
(without `--checked`) in a terminal on the tab, with a **■ STOP LAP** button that sends it Ctrl-C
(`docs/link-monitor.md`, "Test & routes tab"). **Run this route** on route 101 does exactly the same.
Both start the lap with the loco chosen in the **Loco** selector, and neither changes the selector.

The lap's first line names the loco it drives, for example `LAP LOCO: 645 (BC Rail 645)`, before the
Route Overview, and the `ON` and `GO` prompts name it too (`Type ON to switch on track power for the
lap with loco 645`, `Type GO to start the lap with loco 645`). After `<!>` in the clear step the CSB1
may print `<l 6313 …>` (or another number): that is the CSB1's status of a loco it already knows, not
the lap choosing it. The lap marks such a line "(the CSB1's status of loco 6313, not the lap loco 645:
ignored)", and only `<l 645 …>` counts as the sign that a 645 lap started. KITT LINK shows the same
line as "status of loco 6313 (CSB1 report): …".

It assumes the test track. `--checked` means you confirm the test-track checklist (below) by typing the
command, so the only prompts are `ON` and `GO`. Leave it off to be asked the checklist as one `y`.
The name in the log comes from `--name`, else the `KITT_OPERATOR` environment variable (for example
`export KITT_OPERATOR=Matthew` in `~/.bashrc`), else your login name. For the full-size layout use
`--layout full`: it asks for two names, the e-stop and each checklist item one at a time, and refuses
`--checked` (CONTRIBUTING.md).

The CSB1 was flashed with this sketch on 2026-12-09 (see "Flashed build" below). 6313's function
map was read from the decoder the same day: F0 lights, F1 bell, F2 horn (see "Loco 6313 decoder").

What it does, step by step:

1. Layout: the test track unless `--layout full`. Test track: one name (`--name`, `KITT_OPERATOR` or
   the login). Full-size layout: a second, different name and an emergency stop within reach.
2. Mute: `Mute loco 6313's sound for this lap (Y/N)`. The pre-typed answer is the saved MUTE
   setting (KITT LINK's MUTE button or the last lap; `N` when nothing is saved), and the answer is
   saved back. `Y` sends `<F 6313 8 1>` (F8, the Tsunami2's mute) once track power is on and before
   `GO`; `N` sends `<F 6313 8 0>`. Only F8 changes: speed, route, lights, bell and horn commands
   run as usual, just silent. The stop sequence leaves the mute as chosen. Asked on every lap,
   with `--checked` too. KITT LINK's MUTE button can change it after the answer: pressed before
   power-on, it replaces what power-on sends. Pressed later, it's sent once the lap has visibly
   started (never between `GO` and the start evidence, so the CSB1's reply to F8 can't be taken for
   the start). A press before the answer is replaced by the answer. The log records the mute as it
   stood on the CSB1 at the end, `mute=Y` or `mute=N`. After a CSB1 restart, a mute change (and
   so its `<l 6313 …>` reply) is read and set aside before `GO`.
   Checklist: 6313 on the main loop and stopped, the loop clear, and you watching the whole lap. On
   the test track it is printed as one statement, answered by one `Y` (which also opens the port) or
   by `--checked`. On the full-size layout each item is asked separately. Any answer other than `Y`
   cancels before the port is opened. The log records `checklist=typed` or `checklist=flag`.

   **Every prompt has its usual answer already typed** (`Y`, `N` for mute, `ON`, `GO`), so Enter
   accepts it. Backspace changes it.
3. Opens the CSB1 port and shows what the CSB1 prints. If the CSB1 restarted, it says so and waits
   for it to finish (see "Serial port and track power" below).
4. With track power off, clears leftover state: `<0>` (all power off), `</ KILL ALL>` (any old lap
   task), `<!>` (every remembered loco speed set to stop), `<m 6313 0 0>` (momentum back to none),
   `</ FREE 1>`. Otherwise power-on would
   send the CSB1's remembered speeds to the rails at once. If any of these fails, it stops there.
5. Type `ON`: it sends `<1 MAIN>` and continues only if the CSB1 reports power on and no overload,
   fault or main-track power loss follows within a second. The CSB1 answers `<1 MAIN>` with
   `<p1 A>`, `<p0 B>`, `<p1 MAIN>` (seen 2026-12-10): `<p0 B>` only says output B, which `<1 MAIN>`
   does not power, stays off. Any other `<p0 ...>` (bare `<p0>`, `<p0 A>`, `<p0 MAIN>`) still cancels
   the lap. Before this was fixed on 2026-12-10, `<p0 B>` cancelled every lap at this step.
6. Type `GO`: it sends `</ START 101>` and continues only if the CSB1 reports loco 6313 changing
   (the lap turns the lights on at once) and does not reply `<X>`. The lap runs: lights, bell,
   horn x3, 45 s forward, stop, horn x3.
7. It watches for the expected time plus 5 s, then runs the stop sequence.
8. **A short during the lap gets 5 s** (`FAULT_GRACE_S`). On a short the CSB1 cuts power itself and
   keeps retrying, with pauses growing from 40 ms to 10 s. The supervised run prints TRACK FAULT at
   the first overload, fault-pin or alert message. If the CSB1 has not reported the track `NORMAL`
   within 5 s, the lap is cancelled: the stop sequence runs and track power is cut. A `NORMAL`
   followed by another fault does not restart the 5 s, so a short that keeps coming back cannot
   run on. A fault that clears and stays clear for 5 s lets the lap finish, and the log says
   `completed after N track fault(s) that cleared`. Before 2026-12-10 the lap ignored faults:
   that morning's 05:48 lap shorted about 10 s in and the CSB1 retried into the short for about
   40 s, logged as completed. The 1 s check right after `ON` (step 5) still cancels on any fault,
   before the train moves.

**Stopping:** press Ctrl-C at any time. Ctrl-C, closing the terminal, SIGTERM, a wrong answer, a
serial error, and the normal end all run the same stop sequence: `</ KILL ALL>`, `<!>` (sent while
power is still on so decoders receive it), a 0.3 s pause, `<0>` (all track power off), `</ FREE 1>`,
`<m 6313 0 0>` (momentum back to none), then bell, lights and horn off. Only the first Ctrl-C counts: later presses and Ctrl-Z are ignored
for the whole run, and output errors cannot interrupt the stop sequence. It reports that track power
is off only when the CSB1 confirms it (`<p0>`); otherwise it says STOP NOT CONFIRMED: pull track
power by hand.

Only these exact commands can be sent (`SupervisedSerialTransport`), and the dispatcher refuses
that transport. Each run is appended to `services/data/supervised_laps.log` (gitignored): time,
layout, names, result, and whether the CSB1 restarted when the port opened.

## Running the lap with another loco

Added 2026-12-11 at the owner's request. The lap can run any loco in `kitt/locos/roster.toml`
(today 6313, 3176, 645, 688), not only 6313:

```bash
python3 -m services.pi_services.lap_scheduler supervised --port /dev/ttyUSB0 --loco 3176
```

In KITT LINK, pick the loco in the **Loco** selector next to **▶ Run supervised test lap**. That
button and **Run this route** on route 101 both run the loco the selector shows (until 2026-12-11
**Run this route** switched the selector back to 6313 first, so a lap meant for 645 ran 6313). A loco
that is not in the roster is refused before the port is opened, and nothing is sent.

The flashed sketch's `ROUTE(101)` sends only 6313 into the lap, and the CSB1 cannot be reflashed
now. So for any other loco the Pi starts `SEQUENCE(201)` itself, as a task driving that loco. 6313
is unchanged: it still sends `</ START 101>`. What differs for the other locos:

- **The Pi reserves the block.** After `GO` the lap sends `</ RESERVE 1>` (`BLOCK_MAIN_LOOP`), then
  `</ START <loco> 201>`. For 6313, `ROUTE(101)` takes the block with `IFRESERVE` in the firmware.
  DCC-EX prints nothing when the reserve works. If it answers `<X>` instead, the lap stops before
  `START`. `</ RESERVE>` is a forced reserve: it does not check whether something already holds the
  block. The clear step before power-on (`</ KILL ALL>`, `</ FREE 1>`) is what makes sure nothing
  does. The sequence frees the block at its end, and the stop sequence frees it on every other path.
- **Turnouts are checked by eye.** `ROUTE(101)` closes turnouts 1 and 2 for 6313. The lap never
  sets a turnout for another loco: no turnout may be thrown until its IR foul sensor exists. The
  checklist adds "Turnouts 1 and 2 are closed: the main loop is lined (check by eye; the lap does
  not set them for this loco)". On the full-size layout it is asked as its own question.
- **Functions are assumed.** The sequence turns on F0, F1 and F2, assuming lights, bell and horn.
  Only 6313's map has been read from its decoder. On another decoder these functions may do
  something else, or nothing. 688 is a cabless booster (M420B), so lights and horn may do nothing.
- **Mute only where the roster has one.** Only a loco with a checked `mute` function in the roster
  (today only 6313, F8) gets the Mute question and KITT LINK's MUTE button. For the others, the lap
  says "No mute function known for <loco>", sends no mute command, and does not listen for the
  MUTE button.
- **Everything else is the same.** The clear step, `ON`, the 5 s fault grace, the timing and the
  stop sequence are unchanged, with the chosen loco's number in `<m <loco> 0 0>` and the
  bell/lights/horn-off commands. The start evidence is an `<l <loco> ...>` line for that loco. The
  transport takes only that loco's exact commands (`supervised_lap.lap_plan`). The log line has
  `loco=<n>` after the names (6313's lines are as before).
- **Momentum.** The lap sets command-station momentum for the loco, as for 6313. A decoder whose
  own momentum (CV3/CV4) is not 0 will start and stop more slowly than 6313.

Safety is as before: one person on the oval test track, watching the whole lap, with an
emergency stop (Ctrl-C, **■ STOP LAP**, or pulling track power) within reach. Scheduled laps are
not affected: they stay route 101 with 6313.

## Track-power lamp (`--lamp`)

`--lamp` drives the track-power LEDs on the Arduino Mega during the lap, from the CSB1's main-track
report (`<p1 MAIN>` / `<p0 MAIN>`). The Mega must run `firmware/arduino/kitt_mega` (the older `mega_io` also
works), and `mega_feed` must be running: it is the only program that opens the Mega's port, and the lap sends
its letters to `mega_feed`'s lamp socket (`--lamp-socket`, default `$XDG_RUNTIME_DIR/kitt-mega-lamp.sock`).
Its letters:

- flashing red: unknown (the default, at power-up, and after the lap);
- solid green: track power on, no train known to be running;
- green blinking: track power on, the lap's train known to be running (from the start evidence until the
  stop sequence's commands have been sent);
- solid red: track power off.

Nothing is shown as on unless the CSB1 said so.

On the command line it is **off by default**. KITT LINK's Test & routes lap always passes `--lamp`. The
lap never opens the Mega's port, so the sensors keep reporting during the lap and the Mega is not reset.
If `mega_feed` is not running, the lap prints a note and runs without the lamp.

The lap repeats its letter every second and `mega_feed` forwards each one. If the lap, `mega_feed` or the
USB link stops, the Mega's 3-second watchdog shows red flashing. When the lap ends or disconnects,
`mega_feed` sends red flashing at once.

Code: `services/pi_services/power_lamp.py` (FeedLamp) and `services/pi_services/mega_feed.py` (LampRelay,
LampServer). Tests: `tests/unit/test_power_lamp.py`, `tests/unit/test_mega_feed.py`.

## Serial port and track power

**Why opening the port can restart the CSB1.** When a program opens a USB serial port, Linux raises
the DTR and RTS control lines. Many boards wire those lines to reset
so they can be flashed without pressing buttons: an Arduino through a capacitor on RESET, an ESP32
board (the CSB1, a CH340 adapter on `/dev/ttyUSB0`) through two transistors on EN and GPIO0.
**Checked on 2026-12-09: one open from the Pi did not restart this CSB1.** The port was opened once
with pyserial at 115200 and nothing was sent. The CSB1 sent nothing for 6 seconds: no boot banner
and no `<p0>`. It then answered `<J A>` straight away. A reset would have printed the banner within
1-2 seconds. KITT's own transport opens the port the same way (the kernel raises both lines
together), so this is a fair stand-in for it. That matches the usual two-transistor circuit, where
raising both lines together does not reset the chip. The Arduino IDE serial monitor and `screen`
were not tested, and a program that changes DTR and RTS one at a time could still cause a reset.
The supervised run therefore keeps watching for a restart and reports it if one happens.

On close, pyserial lowers DTR and RTS. KITT's transport clears `HUPCL`, so it leaves them raised
when it closes the port.

**What a restart does (CommandStation-EX 5.6.6, checked in the source).**
- Every track output starts with power OFF (`TrackManager.cpp:139`). Nothing in start-up turns it
  on, and the CSB1 announces `<p0>` when it is ready.
- EX-RAIL starts fresh: no lap task, no reserved blocks. `AUTOSTART` runs, and it is empty because
  `POWEROFF` is commented out.
- So a restart turns the track OFF and stops any train. It never turns power on by itself. An
  earlier note in docs/dispatch-design.md said power "may come on"; that was wrong for 5.6.6 and
  is corrected.

**What to watch for.**
- A restart in the middle of a lap stops the train abruptly and loses the lap.
- After a restart, the CSB1 has forgotten 6313's speed, so most decoders stay stopped when power
  returns. Some sound decoders can be set to resume their last speed after a power loss; check
  6313's settings in DecoderPro.
- Flashing always restarts the CSB1, because the uploader pulses the reset lines on purpose.
  Opening the port with pyserial did not restart it. Other tools (the Arduino IDE serial monitor,
  `screen`) were not checked. Only one program can hold the port at a time; KITT's transports lock
  it.

**Bench check before the first live run.** The firmware facts above do not show what the track
outputs do while the CSB1 boots, before the firmware takes control of them. With no loco on the
rails and a meter on outputs A and B: press the CSB1 reset button and confirm both stay at 0 V for
the whole boot; then turn power on (`<1 MAIN>`), press reset again, and confirm the voltage drops to
0 V at once and stays there until the start-up messages appear.

**Recommendation.** Uncomment `POWEROFF` in `AUTOSTART` (myAutomation.ino). It makes "track off
after every restart" explicit and keeps it true if a later firmware or config changes the default.
Not changed here.

## Flashed build

KITT LINK's firmware check expects the `<iDCC-EX ...>` line recorded here (`CSB1_BUILD` in
`services/pi_services/link_firmware.py`): after a reflash with a new DCC-EX build, update both.

**Reflashed 2026-12-10 for the 45 s lap** (`LAP_TIME_MS` 30000 -> 45000, nothing else changed). Same
toolchain, FQBN and `config.h` as below. It uses 459,197 bytes of flash (35%), and the uploader
verified the hash of every block it wrote. After the reset the CSB1 reported the same
`<iDCC-EX V-5.6.6 / ESP32 / EXCSB1 G-master-202609231425Z>`, both outputs off (`<p0 A>`, `<p0 B>`,
`<p0>`, `"PWR Off"`), and routes `<jA 1 2 3 101 10 20 30>`. No power or motion commands were sent.
The 45 s lap has not been run on the track yet. The 2026-12-09 flash is recorded below.

**Reflashed again 2026-12-10 for the horn change:** longer blasts (`HORN_ON_MS` 500, `HORN_GAP_MS`
700) and three blasts after the stop. 6313 still sounded only two, so it was reflashed a third time
the same morning with `HORN_GAP_MS` 1500. 459,229 bytes, every block hash verified. After the reset
the CSB1 reported the same firmware, both outputs off and routes `<jA 1 2 3 101 10 20 30>`. No power
or motion commands were sent. The 1500 ms gap has not been heard on the track yet.

Flashed on 2026-12-09 from `main` at 8d20286 (the command-station momentum change), on the test
track, with no power or motion commands sent:

- Firmware: CommandStation-EX 5.6.6, built with `arduino-cli` and `esp32:esp32@2.0.16`
  (FQBN `esp32:esp32:esp32`). The `config.h` is `kitt/ex-csb1/myConfig.h` and the `myAutomation.h`
  is `kitt/ex-csb1/myAutomation.ino`. It uses 459,181 bytes of flash (35%).
- Board: ESP32-D0WD-V3 (revision v3.1) on `/dev/ttyUSB0` (CH340). The uploader verified the hash of
  every block it wrote.
- The CSB1 reports itself as `<iDCC-EX V-5.6.6 / ESP32 / EXCSB1 G-master-202609231425Z>`.
- Power after boot: `<p0 A>`, `<p0 B>`, `<p0>`, so both outputs are off. The status message `<@ 0 2 "PWR Off">` agrees.
- `<J A>` lists routes 1, 2, 3, 101, 10, 20 and 30. Route 101 is "Lap test (6313)".
- Turnouts 1 and 2 report thrown (`<H 1 1>`, `<H 2 1>`) after boot. This is only the command
  station's remembered state: they are DCC accessory turnouts with no feedback, so it does not show
  where the points actually sit. Route 101 sends close commands to both before the lap starts. The
  commands reach the turnouts only while track power is on, and nothing confirms the points moved.
- These lines came from the `<s>` status reply (sent just after boot, alongside the `<J A>` query), not from boot
  output.

The bench check of the track outputs during boot (above) has not been done yet. Nor has the
momentum bench test: timing the gentle start and stop on the test lap, and sending `<!>` partway
through the gentle stop to confirm the loco halts at once.

## Loco 6313 decoder

Read and set on the CSB1 programming track on 2026-12-09:

- The decoder is a SoundTraxx Tsunami2 (CV8 = 141) with firmware version 71 (CV7). The DecoderPro
  roster lists it as a TSU-21PNEM8 SD40-2.
- The long address is 6313 (CV17/18 = 216/169).
- CV29 is now 34, changed from 38. The long address and 28/128 speed steps are kept, and **DC
  (analog) mode is off**, so the decoder cannot run on plain DC from a wiring fault.
- The function map uses the Tsunami2 extended map, on the page selected by CV31 = 16 and CV32 = 1:
  - F0: headlight and backup light (CV257/258 = 0).
  - F1: bell (CV298 = 1).
  - F2: horn (CV297 = 2).
  - The short horn is not mapped (CV300 = 255).
  - F7: dimmer. F8: mute.
  - F14: half speed and momentum override (CV276/277 = 14). Not used: see "Momentum" below.
  - CV32 is left at 3, its normal value.
- Decoder momentum is off (CV3 = 0, CV4 = 0). The command station applies momentum instead.

The DecoderPro roster file for 6313 matches the function map but still has CV29 = 38 (and CV3 = 0). Read the
loco in DecoderPro and save before any "write all", or CV29 goes back to 38.

## Momentum

Momentum comes from the command station, not the decoder. CommandStation-EX 5.5.1 and later sets it
per loco, with separate start (accel) and stop (decel) values in ms per DCC speed step.

| Run | Start | Stop |
|---|---|---|
| Test lap (sequence 201) | `ACCEL_MS` 120: about 2.5-3 s to speed 25 | `LAP_DECEL_MS` 56: about 1.6 s |
| Delivery runs (future) | `ACCEL_MS` | **0, instant**: `STOP` takes effect with no ramp |
| Emergency stop (`<!>`, ESTOP, KILL ALL, a task ending) | - | **Always instant**, whatever is set |

Rules:
- Every sequence that moves a loco sets `MOMENTUM(accel, decel)` first, after `SENDLOCO` or
  `SETLOCO`, and always with both values. `MOMENTUM(accel)` alone copies accel into decel.
- A delivery sequence sets `MOMENTUM(ACCEL_MS, 0)` at its start and again just before the stopping
  `STOP`. A gentle value left by another run then cannot carry over.
- The test lap puts 6313 back to `MOMENTUM(ACCEL_MS, 0)` after it stops, but only if it runs to the
  end. A killed or aborted lap skips that line. The supervised run's clear step (before power-on)
  and stop sequence (after power-off) therefore also send `<m 6313 0 0>`. After a manual
  `</ KILL ALL>`, send `<m 6313 0 0>` yourself or restart the CSB1.
- The values live in RAM only. After a restart every loco has no momentum, so stops are abrupt.
- `MOMENTUM` in a task with no loco changes the default for all locos. This is one more reason
  never to start sequence 201 directly.
- Keep the decoder's CV3 and CV4 at 0. Decoder momentum would add to this ramp and hide the real
  speed from the command station. Its CV4 could also stretch a delivery stop.
- Do not use the decoder's F14 momentum override for this. It shares F14 with half speed, and a
  missed key press would let a delivery stop coast past the spot.
- With decel 0, where the train stops depends on when `STOP` runs: sensor timing, approach speed,
  and the decoder's own response. Precise delivery stops also need a spot sensor (`SENSOR_DELIVERY_EXIT` 42 is not declared yet).

## Install on the CSB1

CommandStation-EX only builds EX-RAIL from a file named `myAutomation.h`. Copy
`kitt/ex-csb1/myAutomation.ino` into the CommandStation-EX sketch folder as `myAutomation.h`
(README step 2). Under the `.ino` name the build fails. Flashing is a live-hardware step: on the
full-size layout, two people and e-stop access; on the test track, one person.

## Test it from the terminal (any time of day)

From the repo root:

```bash
python3 -m services.pi_services.lap_scheduler next
```

Shows the next runs (or `DUE NOW`), the last recorded lap, whether the clock is NTP-synchronized,
and the lap settings read from the sketch.

```bash
python3 -m services.pi_services.lap_scheduler run-now
```

Runs one lap now through the same path as a scheduled run (dry run). It shows every dispatcher
step and the `</ START 101>` that would be sent, then asks for an operator name to confirm.

```bash
python3 -m services.pi_services.lap_scheduler serve --times 14:05 --state-file /tmp/lap.json
```

Tests the scheduling itself: set `--times` a minute or two ahead and watch it fire. While
`serve` runs, type `run`, `ack NAME`, `status`, `next`, `resume` or `quit`. Without `--times`
it uses 08:00, 12:00 and 17:00. Use a separate `--state-file` for tests so the real record in
`services/data/lap_scheduler_state.json` (gitignored) is left alone.

## Safety behaviour

- **Dry run is the default.** Nothing is written to hardware.
- **Unattended live is refused today.** For early testing use the supervised lap above.
  `serve --live` goes through every dispatcher gate before any port is
  opened: a sign-off in the map (`live_signoff`), an armed serial transport, and a persistence
  store, which is not built yet. The target also declares the main-loop block, so live is refused
  (`no_occupancy_sensor`) until the main loop has an occupancy sensor. `run-now --live` is not
  supported at all. Live runs on the full-size layout also need two-person sign-off and e-stop
  access; the test track needs one person and no e-stop (CONTRIBUTING.md). The map's
  `live_signoff` format still requires two names (`YYYY-MM-DD name + name`).
- **Never late.** A slot more than 120 s late (Pi off, clock jump) is skipped and logged. A lap the
  dispatcher does not send within 10 s of being requested (and never after slot + grace) is
  cancelled, not deferred. That window runs on the monotonic clock, so a wall-clock step cannot
  stretch it. So a lap held
  back by an unconfirmed earlier lap, track power being off, or a halt does not start later when
  someone acks, resumes or turns power on.
- **Once per slot.** The slot is saved (fsynced) before the request is made, so a crash, restart
  or power cut cannot repeat it. If the save fails, the slot is skipped.
- **Clock.** In live mode, scheduled laps wait until the clock is NTP-synchronized; the Pi has no
  battery clock. `serve` refuses to start if the state file records a lap later than the clock.
  Before NTP sync it says to wait; keep the state file, because it is what stops a repeat.
- **Operator confirmation.** Every lap must be confirmed (`ack NAME`) before the next one can run.
  Without a terminal, `serve` warns that laps cannot be confirmed; `serve --live` refuses to start.
- **No double lap.** A second `</ START 101>` while a lap is running is dropped on the CSB1 by the
  `IFRESERVE` in `ROUTE(101)`.
- **Start 101 only.** `SEQUENCE(201)` has no loco of its own, so a bare `</ START 201>` moves
  nothing, but its `FREE` would release the main-loop block. Never start routes 1-3 by hand during
  a lap: routes 2 and 3 throw turnout 1 without checking the block.
- **Manual start.** Send `</ START 101>` only with track power already on. Otherwise the train
  starts when power comes on.
- **Shorts.** A supervised lap cuts track power if a short or overload has not cleared within 5 s
  (step 8 of the supervised lap). The CSB1's own retries are not a stop: on its own it keeps
  re-powering a short every 10 s.

## Stopping a lap

An e-stop alone does not end the lap. The EX-RAIL task keeps running, and its next `FWD` sets the
speed again. Restoring track power mid-lap also restarts the train at its stored speed. Which
supply the hardware e-stop cuts (track, booster or CSB1 power) is not recorded in the repo; if it
cuts track power only, releasing it restarts the train unless steps 2 and 3 come first. To stop:

1. Cut track power (hardware e-stop).
2. Kill the task: `</ KILL ALL>` on the CSB1 serial console.
3. Zero the stored speed: `<!>`.
4. Free the block: `</ FREE 1>`. Until then every later lap is dropped by `IFRESERVE`.
5. Reset momentum: `<m 6313 0 0>`. A killed lap leaves its gentle stop setting behind.
6. Turn F1 (bell) and F0 (lights) off from a throttle. A killed task skips its own cleanup.
7. Only then restore track power.

The dispatcher refuses to send any of these commands (allowlist). In live mode it also holds the
CSB1 serial port, so stop `serve` first or use the hardware e-stop. This procedure is unverified
on the flashed firmware and needs a bench check.

## Changing it later

- **Lap length:** `#define LAP_TIME_MS 45000` in `myAutomation.ino` (30000 until 2026-12-10). Keep it a plain integer: EX-RAIL's
  `DELAY` does not parenthesize its argument, so `20000+15000` would mean about 34 minutes. Maximum
  3,276,700 ms. Reflash the CSB1 after a change.
- **Sensor-based lap:** once the RFID tags and NCE BD20 detectors report location, replace
  `DELAY(LAP_TIME_MS)` with `ATTIMEOUT(SENSOR_LOOP_EXIT, <a few laps in ms>)` followed by
  `IFTIMEOUT ... ENDIF` that stops the loco, so a missed sensor cannot leave the train circling.
  Plain `AT()` has no timeout. `ATTIMEOUT` ends at once if the loco starts on the sensor, so pass
  the sensor first (`AFTER`). The dispatch target can then move to `confirm = "sensor"`, so no manual `ack` is needed.
- **Times:** `--times 08:00,12:00,17:00` on `serve`.
- **Momentum:** `ACCEL_MS` and `LAP_DECEL_MS` in `myAutomation.ino`. A longer lap stop must still
  finish inside the `DELAY(2000)` after `STOP` and the supervised run's `STOP_SETTLE_S` (2 s). The
  ramp takes about `LAP_SPEED` x `LAP_DECEL_MS` plus some overhead, so raising `LAP_SPEED` lengthens
  it too. A unit test checks the fit. Reflash after a change.
- **Speed:** `#define LAP_SPEED 25` (EX-RAIL speed: 0 stop, 1 emergency stop, 2-127 = DCC steps 1-126).

## Other changes in this work

- `AUTOMATION(10)`, `(20)` and `(30)` called `ROUTE(1)`, `ROUTE(2)` and `ROUTE(3)` with one
  argument. EX-RAIL's `ROUTE` takes an id and a description, so the sketch would not compile.
  They now set the same turnouts directly with `CLOSE`/`THROW`.
- `SEQUENCE(201)` had no `DONE` and ran on into `AUTOMATION(10)`. It now ends with `DONE`.
- `dispatch_map.py` counts `IFRESERVE` as a reservation, so the map's `blocks` must match it.
- `myConfig.h` comments corrected: the EX-RAIL file must be `myAutomation.h`, `POWEROFF` is
  commented out, and `EXRAIL_STACK` has no effect in CommandStation-EX 5.6.6.
- The dispatch target `noon_test` is renamed `lap_test`.

## Open items

1. Done 2026-12-09: the function map was read from 6313's decoder (see "Loco 6313 decoder"). Still
   to do: bench-test the momentum. Time the start and the stop, and confirm that `<!>` sent during
   the gentle stop halts the loco at once.
2. Done 2026-12-09: the sketch is built and flashed, and the firmware version is checked (see
   "Flashed build"). Still to do: the boot bench check, then bench-test the lap and the stop
   procedure (test track: one person; full-size layout: two people, e-stop in reach).
3. The lap assumes 6313 is already on the main loop and the loop is clear. Nothing checks that
   until location sensing works; the supervised run asks the person to confirm it. Live scheduled laps should stay off until there is a location
   check or an operator "arm" step before each slot; today they are blocked only by the missing
   store, sign-off and main-loop occupancy sensor.
4. A dropped lap (block already held) still shows as `sent` on the Pi, because the CSB1 does not
   report it. The operator sees that the train did not move.
5. With an occupancy sensor on the main loop, rule T5 refuses a target whose block is occupied,
   and the train itself sits on the main loop. The block model for a lap needs a decision then.
6. The map cross-check reads `RESERVE`/`IFRESERVE` only in the target's own body. It does not
   follow `SENDLOCO`, `START` or `CALL` into a sequence, so a reservation placed inside a sequence
   would not be required in the map's `blocks`. Deferred; keep reservations in the route body.
7. Live mode needs the dispatcher's persistence store, a recorded sign-off, and a way to confirm
   laps without a terminal before `serve` can run as a systemd service.
