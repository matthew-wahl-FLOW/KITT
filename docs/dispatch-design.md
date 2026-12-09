# Dispatch Design (Pi dispatcher replacing JMRI command dispatch)

Status: design and code, uncommitted, branch `feature/rfid-reader-jmri`. Dry-run only. No hardware
was touched, and no live entry point exists yet.

## 1. Decision and scope

- JMRI stays on the Pi for DecoderPro programming only. It is no longer a command path.
- A Pi-side dispatcher receives a dispatch request, checks it against a dispatch map and the
  safety rules, and sends EX-RAIL start commands to the EX-CSB1 over USB serial.
- Live operation on the full-size layout needs a sign-off, two-person approval, and e-stop access
  (CONTRIBUTING.md, docs/SAFETY.md). The test track layout may be run live by one person without an
  e-stop. Nothing in this change enables live track commands.

This change writes these files. Nothing is committed:

| File | Purpose |
|---|---|
| `services/dispatch/map.example.toml` | Example map. Only IDs that exist in `kitt/ex-csb1/myAutomation.ino`. Unverified values marked TODO. |
| `services/pi_services/dispatch_map.py` | Strict tomllib loader, sketch manifest parser (regex, stdlib), cross-check against the sketch. Its `__main__` validates a map and opens no port. Exit 2 on error. |
| `services/pi_services/dccex_serial.py` | Command formatting, allowlist, reply framer, reply parsers, `SerialTransport` (termios). Inert unless `arm_live=True` is passed. |
| `services/pi_services/dispatcher.py` | Request state machine, P1-P7 and T1-T7 rules, expiry, `CommandTransport` protocol, `DryRunTransport`, `Dispatcher` loop. Opens no device. |
| `tests/unit/test_dispatch.py` | 95 unit tests on DryRunTransport with a fake clock, plus pty tests on os.openpty() pairs. No real serial port, no network. |

## 2. Protocol confidence

Only the rows a live path would use are allowed. Everything else is refused, never written.

| Item | Status | Source |
|---|---|---|
| `</ START n>` (route or sequence start) | Used. Rated high in the protocol report. Automation IDs 10, 20, 30 are excluded (open question 2). | Design record, protocol report |
| `<Q>` sensor state list and heartbeat probe | Used. Rated medium. Reply framing and list end are TODO (open question 5). | Design record |
| `<S>` defined-sensor list for handshake | Used. Rated medium. | Design record |
| `<p1>` / `<p0>` power broadcast | Parsed only. Live requires an observed `<p1>` (T6). Whether the CSB1 broadcasts on connect is open (open question 4). | Design record |
| `<Q id>` / `<q id>` sensor events | Parsed. Edge `INACTIVE` to `ACTIVE` confirms a sensor target. | Design record |
| `<X ...>` error reply | Treated as an EX-RAIL error while SENT. Documented only for turnout commands (open question 6). | Design record |
| Anything else (`<t>`, `<T>`, `<1>`, `<0>`, `<1 MAIN>`, `<!>`, `</PAUSE>`, `</ KILL>`, `<D>`, `LATCH`, `UNLATCH`, `<J>`, `<R>`, `<W>`) | Refused in `check_allowed`, never written. Locomotive and turnout control is excluded by docs/DEPLOYMENT_READINESS.md:24-26 and README.md:29, 44. | README.md, design record |

Every protocol detail above is unverified on hardware. A bench check is required before any live use.

## 3. Dispatch map

- Loaded from the path given by `--map` or `DISPATCH_MAP_FILE`. The live copy stays outside git
  (for example `/etc/kitt/dispatch_map.toml`).
- Strict: unknown keys, wrong types, duplicate names, and any ID missing from the sketch are load
  errors.
- Load-time rules: route 1, 2 or 3 as a direct target is refused (P7). An enabled automation target
  needs `automation_start_verified = true` (P4). `heartbeat_stale_s` must be at least
  `2 x heartbeat_interval_s`. `live_signoff` must match `YYYY-MM-DD name + name` or be empty.
- Cross-checks against the sketch: each block `ex_id` is a `BLOCK_` alias. Each sensor `vpin` is a
  `SENSOR_` alias. Each target's `ex_id` exists as a route, automation or sequence of the right kind.
  An automation's or route's `blocks` set equals its RESERVE set (`IFRESERVE` counts as a
  reservation). `confirm_sensor` equals its AFTER sensor.

Only route 101 is enabled in the example, as target `lap_test`. It is the scheduled lap test
(sequence 201, loco 6313, docs/lap-test.md), with `confirm = "operator"` because no sensor reports
sequence 201 finishing.

## 4. Request state machine

States: `requested`, `validated`, `sent`, `confirmed`, `failed`, `cancelled`.

Allowed transitions (`dispatcher.TRANSITIONS`):

- requested -> requested (transient refusal, recorded only when the code changes), validated,
  failed, cancelled
- validated -> requested (send-time re-check failed, nothing written), sent, failed
- sent -> confirmed, failed
- confirmed, failed, cancelled: no exits

Each transition appends a `DispatchEvent` (wall time, from, to, reason, safety flag). Events are in
memory only (see section 10).

Halt reasons (`HALTED(reason)`): `startup`, `link_down`, `heartbeat_stale`, `unknown_outcome`,
`unconfirmed`, `link_lost`, `ex_rail_error_reply`, `sensor_uncertain`, `framing_errors`,
`command_refused`, `unknown_after_restart`, `track_power_off`. HALT clears only through `Dispatcher.resume()`, after a
reply on the current link, and only while track power is known ON (section 12). Live mode starts HALTED(startup).

Failure outcomes of a send:

- LinkDown before any byte: failed `link_down_at_send`, then HALT `link_down`.
- Partial write, timeout, or unexpected error: failed `unknown_outcome`, then HALT `unknown_outcome`.
  Never retried, because a second START could start the route twice.
- Operator-confirm rows never time out. They hold the slot until acked.
- Sensor-confirm rows fail `unconfirmed` and HALT when `confirm_timeout_s` passes with no edge. The
  clock is paused while track power is OFF, while HALT `track_power_off` is set, and while the link is
  DOWN or STALE. A link pause moves the deadline by the paused time (section 12).
- Track power off while sent (`<p0>`): the row stays `sent`, the slot stays held, and HALT
  `track_power_off` is set. Only `resume()` clears it, and only after a `<p1>` is read. A route may still
  be running in EX-RAIL. An operator ack can still finish the row. A sensor edge cannot while HALTED, or
  while power is OFF or not known ON (None). An `<X>` reply or an unparseable sensor line for a tracked VPIN also keeps the row
  `sent` and the slot held, and the halt is left as it is (section 12).
- Link lost while sent (link DOWN, or STALE with a SENT row): the row stays `sent`, the slot stays
  held, and HALT `link_lost` is set. The row is not failed and nothing is written, because a route may
  still be running. Operator-confirm rows wait for ack. Sensor-confirm rows pause their clock while the
  link is not UP, and their deadline moves by the paused time. They expire as `unconfirmed` only once the
  remaining time has passed. That expiry releases the slot and leaves HALT `link_lost` in place (section 12). Resume after the
  link loss also needs track power known ON, so a `<p1>` must be read first (section 12).

## 5. Validation order

Evaluated only for the oldest requested row, against one snapshot taken after the step's port read
and timers. The send-time re-check reads the port again and checks link, slot, halt, power and the
T5 sensor states just before the START write (section 12).

- P1 `refused:malformed`: target or requested_by missing, requested_by empty or `unknown`, or
  order_id not an integer or null.
- P2 `refused:unknown_target`. Order names such as `siding-a` are refused, never guessed.
- P3 `refused:target_disabled`.
- P4 `refused:automation_unverified`.
- P5 `refused:sensor_undeclared` (live, after handshake).
- P6 `refused:no_occupancy_sensor` (live). No block has an occupancy sensor yet.
- P7 `refused:interlock_route_direct`.
- Expiry `expired` (permanent): monotonic age greater than `request_ttl_s`.
- T1 `refused:halted`. T2 `refused:link_down` or `refused:heartbeat_stale`. T3
  `refused:handshake_pending` (live). T4 `refused:dispatch_active`. T5 `refused:block_occupied`
  (ACTIVE) or `refused:sensor_state_unknown` (not known INACTIVE). T6 `refused:track_power_not_on`
  (live). T7 `refused:block_claimed`.

Permanent refusals fail the request. Transient ones leave it queued. P rules run first, so a
malformed request fails even while HALTED.

## 6. Transport

`dispatcher.CommandTransport` is a Protocol: `send_command`, `read_line`, `close`.

- `DryRunTransport` (default). Never opens a device. It checks the allowlist, logs
  `DRY RUN TX`, records writes in `.sent`, and queues simulated replies. `<Q>` queues `<p1>` while the simulated power is ON. An injected `<p0>` keeps the
  simulated power OFF until an injected `<p1>`.
  `fail_next_send` simulates `link_down` or `partial` for tests.
- `dccex_serial.SerialTransport`. Opens with `O_RDWR|O_NOCTTY|O_NONBLOCK`, takes `flock`, and sets
  raw 8N1 with `VMIN=0`, `VTIME=0`, like `rfid_bridge.open_serial_lines`. It does not open the
  device and sends nothing unless `arm_live=True` is passed explicitly. `read_line(0.0)` still runs
  one `select()`, so a reply already waiting on the port is read. EOF or EIO raises `LinkDown`.

Open-time hazard: opening a USB serial device can raise DTR/RTS and reset the board. Checked on
2026-12-09: one open of the CSB1 port from the Pi (pyserial) did not reset it (docs/lap-test.md).
Corrected: in CommandStation-EX 5.6.6 every track output starts OFF
(TrackManager.cpp:139) and nothing at start-up turns it on, so a reset turns track power OFF and
loses any running EX-RAIL task. It does not turn power on. Details in docs/lap-test.md, "Serial
port and track power".

## 7. Safety posture in this change

- Dry-run is the default everywhere. No `main` in this change sends commands.
- `Dispatcher(live=True)` requires a non-empty `live_signoff`, an armed `SerialTransport` and a store
  object, and starts HALTED(startup). Dry-run requires `DryRunTransport`. No other pairing is accepted
  (section 12).
- `SerialTransport` is inert unless armed. Its tests check this without opening a device.
- Tests use only `DryRunTransport`, a fake clock, and temporary files. None writes to a real port.
- A service stop is not an e-stop (docs/DEPLOYMENT_READINESS.md:252-254). The hardware e-stop is
  the stop that matters.

## 8. Verification of the design record

Facts checked against the repo before writing:

- Confirmed: services/README.md:12-13 says services request actions only through MQTT and JMRI.
  The repo has no MQTT client for dispatch.
- Confirmed: train_orchestrator.py:91-98 logs "Publishing JMRI command placeholder" and publishes
  nothing. Its default siding is `siding-a` (line 136).
- Confirmed: api.py `POST /order` (lines 163-187) creates the order and returns the topic. It
  publishes nothing. The user defaults to `unknown` only when `user` is missing or blank (line 167).
  The malformed-JSON path was not read.
- Confirmed (at the time of this design): myAutomation.ino route 101 and sequence 201 had no speed
  or direction command, and sequence 201 had no DONE. Both are now fixed by the lap test
  (docs/lap-test.md): route 101 is at lines 76-82, sequence 201 at 87-117. No SENSOR() call declares
  aliases 40-42 (lines 18-20). POWEROFF is commented out inside AUTOSTART (line 159).
- Confirmed: rfid_bridge.py has a termios reader and a JmriSink with `set_memory` and `set_sensor`.
- Confirmed: DEPLOYMENT_READINESS.md:30 data flow, 146-148 (EX-CSB1 port), 250-251 (sensor
  uncertainty defaults to STOP), 252-254 (safe stop), 73 (validate e-stop wiring).
  docs/SAFETY.md:22-23 and CONTRIBUTING.md:17-18 match the design.
- Confirmed: deploy/udev/99-kitt-devices.rules:11 is commented out. `.gitignore:56` covers
  `services/data/*.db*`. kitt-jmri.service has `WantedBy=kitt.target` (line 47) and no `Conflicts=`.
- Confirmed: ROW plan names BEER_LOADING, BEER_UNLOADING and RIGHT_OF_WAY
  (kitt/ex-csb1/ROW_Yield_Test_Plan.md:41-43). ALLOWED_STATUSES is at services/orders/models.py:22.
- Confirmed: jmri/jmri_bridge_config.md:22 maps `T4` to `kitt/turnout/4/state`. No turnout topic
  exists in services/utils/mqtt_topics.py.

Corrections to the design record:

1. Route 101 does not start sequence 201 directly. Its body takes the main-loop block with
   `IFRESERVE` and then runs `SENDLOCO(6313, 201)` (myAutomation.ino:76-82).
2. Fixed by the lap test: SEQUENCE(201) had no DONE and ran on into AUTOMATION(10). It now ends
   with DONE (line 117). AUTOMATION 10, 20 and 30 also called one-argument `ROUTE(n)`, which does
   not compile; they now set turnouts with CLOSE/THROW. The sketch was compiled against
   CommandStation-EX 5.6.6 for AVR at the time. It has since been built for the CSB1's ESP32 and
   flashed (lap-test.md, "Flashed build").
3. Open question 16 says the RFID bridge reads through the JMRI JSON server. That is wrong. The
   bridge reads the Mega's own USB serial port (`/dev/kitt/rfid0` by default, rfid_bridge.py:217).
   It writes to JMRI over JSON. If JMRI is stopped, reads continue and JMRI writes fail with a
   logged JmriError. The CSB1 port is separate.
4. docs/SAFETY.md:11 is a checklist item (e-stop wiring is present and tested). It does not say the
   hardware e-stop is the only verified stop. Cite DEPLOYMENT_READINESS.md:73 instead.
5. myConfig.h:9-10 says the automation starts with POWEROFF. The sketch does not, because line 112
   is commented out. The two disagree.
6. README.md:122 says the target is CommandStation-EX v5.x. Recorded 2026-12-09: the board reports
   V-5.6.6 (docs/lap-test.md, "Flashed build").

## 9. Open questions (carried over, plus new)

Carried over from the design record, with the same numbers: 1 port ownership and "programming only"
enforcement, 2 START on automation IDs, 3 SENSOR() declarations and occupancy inputs, 4 POWEROFF
at boot, 5 heartbeat and list ends, 6 START reply, 7 timing values (`HANDSHAKE_QUIET_S = 2.0`,
`MALFORMED_LIMIT = 5`, `heartbeat_stale_s = 30`, `confirm_timeout_s = 120`, `request_ttl_s = 300`,
baud 115200 all TODO), 8 abort and emergency stop, 9 flashed build, 10 live sign-off format and
signers, 11 interlock routes refused as direct targets, 12 latched blocks, 13 destination names,
14 order status, 15 webapp intake, 16 systemd and RFID (see correction 3), 17 operator-confirm
timeout, 18 documentation wording, 19 ROW yield, 20 retention, 21 framing and firmware version.

Partly answered on 2026-12-09 (docs/lap-test.md, "Flashed build"):
- 9: the build is flashed from 77a45fd.
- 21: the firmware version is 5.6.6. Framing is still open.
- 4: track power is off after boot even with POWEROFF commented out. Making it explicit is still
  recommended.

New in this change:

- A. Opening the CSB1 port could reset the board through DTR/RTS. Checked once on 2026-12-09: it did
  not. A reset leaves track power OFF in 5.6.6 (corrected; see above), and the supervised lap still
  reports a restart if one ever happens.
- B. Fixed: SEQUENCE(201) now ends with DONE (correction 2).
- C. A bare `<Q>` reply is treated as an unparsed sensor line. It is not counted as liveness and
  does not fail a sent row unless that row tracks sensors. If the CSB1 answers `<Q>` with no
  sensors defined, the link goes STALE. The list end (open question 5) decides this.
- D. `SerialTransport` raises LinkDown only when no byte was written. A later failure is
  TransportError (unknown outcome). The read path maps any error to link-down.

## 10. Not yet built

- No SQLite store. Events and rows are in memory. `reconcile_after_restart` is a pure function that
  a future store would call. The design record's `dispatch_store.py` is deferred. Live mode refuses
  to start without a store object, so it cannot start until persistence is built (section 12).
- No service loop, CLI, or systemd unit. `dispatch_cli.py`, `dispatch_service.py` and
  `kitt-dispatch.service` are deferred. SIGTERM handling belongs to the service.
- No `ex_manifest.py` module. The manifest parser lives in `dispatch_map.py`.
- No `ex_transport.py` or `serial_tty.py` module. Their contents are split between `dispatcher.py`
  and `dccex_serial.py`.
- No changes to JMRI units, DEPLOYMENT_READINESS.md, services/README.md, jmri_bridge_config.md, the
  webapp, or train_orchestrator.py. These are follow-up PRs, listed in the design record.
- No orders are changed. Destination names (open question 13) are needed before the orchestrator
  calls `enqueue`.

## 11. Running the tests

```bash
python3 -m unittest discover -s tests -p "test_*.py"
```

Validate a map without touching hardware:

```bash
python3 -m services.pi_services.dispatch_map --map services/dispatch/map.example.toml
```

The validator exits 0 when the map is valid, and 2 when it is not.

## 12. Fail-closed choices from the review fixes

Each choice below closes a finding from review. Where the spec left a value open, the stricter option was chosen.

- Port read (`dccex_serial.SerialTransport.read_line`). `timeout=0.0` still runs one `select()`, so a
  reply already on the port is read. EOF or EIO raises `LinkDown`. Tests use an `os.openpty()` pair
  and never open a real device.
- Step order and send-time re-check. Each step runs poll, probe and timers, then takes the snapshot,
  then validates. The re-check polls the port again. It requires link UP, the slot still held by this
  row, no halt, and power not OFF (ON when live). It also requires every T5 sensor (the confirm sensor
  and the occupancy sensors of the target's blocks) to be known INACTIVE. A sensor edge that arrives
  before the START write therefore blocks it.
- Unparseable sensor lines. A line such as `<Q 40 N/A>` makes VPIN 40 UNKNOWN. A line with no
  readable VPIN, such as `<Q N/A>` or a bare `<Q>`, clears the whole cache. This applies in every
  dispatcher state. A SENT row that tracks sensors still fails `sensor_uncertain` and halts, as before.
- Link recovery and state lists. The cache is cleared on UP to STALE, on DOWN, and on every return to
  UP, whether from one valid reply or from handshake completion. Until a state list has completed, the
  cache is hidden from validation and from the re-check, so T5 refuses with `sensor_state_unknown`.
  A state list counts as complete once `HANDSHAKE_QUIET_S` passes with no sensor line after the last
  one. This is a stand-in until the list end is confirmed (open question 5).
- Track power off while sent. A route may still be running, so power loss does not release the slot.
  The row stays `sent`, HALT `track_power_off` is set, and only `resume()` clears it. A later `<p1>`
  does not clear it. New dispatches are refused while HALTED.
- Confirm clock while track power is off. The confirm clock is paused while the tracked power state is OFF,
  whatever the halt reason. It is also still paused while HALT `track_power_off` is set. In both cases the
  sensor-confirm deadline is not enforced, the slot stays held, and the deadline is not moved (it stays
  `sent_at + confirm_timeout_s`). The earlier check on the halt reason alone let a framing halt set before
  `<p0>` run the clock and release the slot with power OFF. The power gate is added alongside the halt gate
  and does not replace it. Replacing it would let a `<p1>` read during HALT `track_power_off` expire the row
  before resume, so one `resume()` could then start a new route while the first may still run. Link loss
  does not clear a known OFF: `_on_link_down` keeps OFF and clears only ON, because a lost link does not show
  that power came back. Under A, `resume()` cannot run while power is OFF, so after `resume()` a deadline
  that has passed expires the row as `unconfirmed` and HALTs at the next step. The row is not released early.
- Link loss while sent. On link DOWN, or on the STALE path when a row is SENT, the row stays `sent`, the
  slot stays held, and HALT is set to `link_lost`. Nothing is written to the port. The halt reason for STALE
  with a SENT row is `link_lost`, not `heartbeat_stale`. A held row is what `link_lost` describes, and one
  halt reason per path keeps the change small. Without a SENT row, DOWN still halts `link_down` and STALE still
  halts `heartbeat_stale`. A sensor-confirm row pauses its clock while the link is not UP, and its deadline
  moves by the paused time (B). Once the remaining time has passed, it expires as `unconfirmed`, which
  releases the slot. The first halt reason is kept, so `link_lost` stays. The operator then checks the layout. An
  operator-confirm row waits for ack. Ack is not blocked by a halt. It is an operator action and writes nothing.
- Sensor edges while halted. A sensor edge confirms a SENT row only when there is no halt and power is known ON (A).
  Edges still update
  the sensor cache. A row that is SENT under a halt stays SENT until resume. If no edge comes after resume, it
  expires as `unconfirmed` at its deadline. This is the conservative outcome, because an edge seen during a
  halt does not prove the route finished.
- Transport and live matrix. Dry-run accepts only `DryRunTransport`. Live accepts only an armed
  `SerialTransport`, and also needs a sign-off. Any other pairing raises `DispatchError` at
  construction, before anything is written. Tests drive live mode through `ArmedDouble`, a test-only
  `SerialTransport` subclass that routes every call to a `DryRunTransport` and opens nothing.
- Persistence. `Dispatcher(live=True)` raises `DispatchError` unless a store object is passed. No store
  class exists yet, so live mode cannot start. The `store` parameter is a placeholder that nothing reads
  or writes. `reconcile_after_restart` stays a pure function and is not yet called.

- Resume and edge confirm while track power is OFF (A). `resume()` raises `DispatchError` while the tracked
  power state is OFF, and it clears HALT only after a `<p1>` is read. A sensor edge does not confirm a SENT
  sensor-confirm row while power is OFF. Edges still update the cache. Power that is not known ON (None) is
  covered by the next bullet.
- Resume and edge confirm need track power known ON (require-ON, chosen by the owner). `resume()` raises
  `DispatchError` unless the tracked power state is exactly ON. The refusal says that track power is not known
  to be ON and that a `<p1>` reply must be read first. The existing checks keep their order: the no-halt early
  return, then link, handshake and reply, then OFF. A sensor edge confirms a SENT sensor-confirm row only when
  there is no halt and power is exactly ON. Edges still update the cache. Power is None after start-up and after
  a link loss that found power ON. So dry-run needs a `<p1>` after a link loss before resume. In live mode the
  handshake already needs a fresh `<p1>`, so power is not None once the handshake is complete, and the live rule
  is a guard rather than a new gate. The paused confirm clock and the power-OFF paths are unchanged.
- Confirm clock during link DOWN or STALE (B). The clock also pauses while the link is not UP. A pause starts at
  the last check that saw the link UP, and it ends at the first check that sees the link UP again. The paused
  time moves the sent row's deadline forward, so the time left when the link returns equals the time left when
  the pause began. Both ends overstate the pause, which holds the slot longer. The deadline is unchanged while
  no link pause has happened. Power pauses do not move the deadline. The link can be silent but still UP for up
  to `heartbeat_stale_s` before STALE is declared. That time is not paused, because the state is still UP. This
  is open.
- Power-OFF replies keep the slot (C). While the tracked power state is OFF and a row is SENT, an `<X>` reply,
  and an unparseable sensor line for a tracked VPIN, keep the row SENT and the slot held. The halt is left as it
  is, and each event is logged as a safety event. The unconfirmed expiry cannot run while OFF, because the power
  pause covers it. Operator ack stays allowed while OFF. That is a deliberate human decision made after the
  layout is checked, and it does not clear the halt.
- Simulated power in dry-run. `DryRunTransport` answers `<Q>` with `<p1>` only while its simulated power is ON.
  An injected `<p0>` keeps it OFF until an injected `<p1>`. Before this, a probe turned power back ON on the next
  step, so the OFF tests could not detect a resume while OFF. This is a test-harness change only.
- Open for the owner. Under require-ON, resume and sensor confirm need a `<p1>` to be read after a link loss,
  before power is known ON again. Open question 4 covers whether the CSB1 sends one. If it does not, live mode
  cannot finish a handshake after a link loss, and resume stays refused. Power None is no longer accepted by
  either rule.

Not changed in this pass: the nit-level findings, the firmware, and every tracked file.
