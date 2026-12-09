# Scheduled lap test (loco 6313)

Status: code and tests, uncommitted. Dry-run only. The sketch compiles against CommandStation-EX
5.6.6 for AVR (checked here, compile only); not yet built for the CSB1's ESP32 or run on hardware.

## What it does

At 08:00, 12:00 and 17:00 (Pi local time) loco 6313 does one lap of the main loop:

1. `ROUTE(101)` takes the main-loop block with `IFRESERVE`, which never waits. If the block is
   already held, the lap is dropped and the loco is not touched.
2. The route sets turnouts 1 and 2 for the main loop and starts `SEQUENCE(201)` driving 6313.
3. Lights (F0) and bell (F1) on, then three short horn blasts (F2).
4. Forward at speed 25 for 30 seconds, the placeholder lap, with bell and lights still on.
5. Stop, wait 2 s, bell off, lights off, release the main-loop block.

| Part | Where |
|---|---|
| The lap itself | `ROUTE(101)` and `SEQUENCE(201)` in `kitt/ex-csb1/myAutomation.ino` |
| When it runs | `services/pi_services/lap_scheduler.py` asks the dispatcher to start target `lap_test` |
| Dispatch target | `[targets.lap_test]` in `services/dispatch/map.example.toml` |
| Tests | `tests/unit/test_lap_scheduler.py` (53 tests) |

The Pi never sends throttle or function commands. It only sends `</ START 101>` through the
dispatcher, so all dispatcher rules apply (docs/dispatch-design.md).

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
- **Live is refused today.** `serve --live` goes through every dispatcher gate before any port is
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

## Stopping a lap

An e-stop alone does not end the lap. The EX-RAIL task keeps running, and its next `FWD` sets the
speed again. Restoring track power mid-lap also restarts the train at its stored speed. Which
supply the hardware e-stop cuts (track, booster or CSB1 power) is not recorded in the repo; if it
cuts track power only, releasing it restarts the train unless steps 2 and 3 come first. To stop:

1. Cut track power (hardware e-stop).
2. Kill the task: `</ KILL ALL>` on the CSB1 serial console.
3. Zero the stored speed: `<!>`.
4. Free the block: `</ FREE 1>`. Until then every later lap is dropped by `IFRESERVE`.
5. Turn F1 (bell) and F0 (lights) off from a throttle. A killed task skips its own cleanup.
6. Only then restore track power.

The dispatcher refuses to send any of these commands (allowlist). In live mode it also holds the
CSB1 serial port, so stop `serve` first or use the hardware e-stop. This procedure is unverified
on the flashed firmware and needs a bench check.

## Changing it later

- **Lap length:** `#define LAP_TIME_MS 30000` in `myAutomation.ino`. Keep it a plain integer: EX-RAIL's
  `DELAY` does not parenthesize its argument, so `20000+15000` would mean about 34 minutes. Maximum
  3,276,700 ms. Reflash the CSB1 after a change.
- **Sensor-based lap:** once the RFID tags and NCE BD20 detectors report location, replace
  `DELAY(LAP_TIME_MS)` with `ATTIMEOUT(SENSOR_LOOP_EXIT, <a few laps in ms>)` followed by
  `IFTIMEOUT ... ENDIF` that stops the loco, so a missed sensor cannot leave the train circling.
  Plain `AT()` has no timeout. `ATTIMEOUT` ends at once if the loco starts on the sensor, so pass
  the sensor first (`AFTER`). The dispatch target can then move to `confirm = "sensor"`, so no manual `ack` is needed.
- **Times:** `--times 08:00,12:00,17:00` on `serve`.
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

1. The function map (F0 lights, F1 bell, F2 horn) is the common NMRA mapping. Check it against
   6313's decoder in DecoderPro.
2. Build the sketch for the CSB1 (ESP32) with KITT's `myConfig.h`, check the firmware version on
   the CSB1, and bench-test the lap and the stop procedure (test track: one person; full-size
   layout: two people, e-stop in reach).
3. The lap assumes 6313 is already on the main loop and the loop is clear. Nothing checks that
   until location sensing works. Live scheduled laps should stay off until there is a location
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
