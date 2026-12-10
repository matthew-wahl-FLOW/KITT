# KITT throttle: design for review

Status: **proposal, nothing built.** KITT LINK stays view only until this is agreed.

The goal: click a loco on KITT LINK's track plan, take control of it and drive it, in one of
three modes. This page says how, and what stays protected in every mode.

## Decisions already made (owner, 2026-12-10)

- **Debug mode overrides all software safeties**: turnout interlocks, signals, block reservations
  and the dispatcher's checks. It never overrides the e-stop, the stop sequence or power-off on a
  fault. Every debug action is logged.
- **Password = the Pi's own login password** (the one the terminal and `sudo` ask for). KITT keeps
  no password of its own.

## Shape

```
KITT LINK (view only)  --click a loco-->  starts the Throttle window (its own process)
                                                 |
                                                 v
                                   throttle service  --SerialTransport (exclusive)-->  CSB1
                                   (checks the mode's rules, logs, deadman)
```

- **KITT LINK never writes.** Clicking a loco only starts the Throttle window with that loco
  selected. The static tests that keep the viewer write-free stay as they are.
- **One program owns the CSB1 port while driving.** The throttle service opens it through
  `SerialTransport` with `exclusive=True`, as prog_reader does. If the WebThrottle, JMRI or a lap
  has the port, it says who and refuses to start. Later the Pi dispatch service becomes the one
  permanent owner, and the throttle sends through it.
- **Allowlist.** Driving needs new commands in `ALLOWED_PATTERNS`: speed `<t cab speed dir>`,
  functions `<F cab fn state>`, turnouts `<T id 0|1>` and routes `</ START id>`. Each one is added
  explicitly, with a test, when you approve that mode. Debug mode adds a raw-command box that goes
  through a separate, logged path.

## Modes

| | Semi-auto | Full control | Debug |
|---|---|---|---|
| Password | see question 1 | Pi login password | Pi login password and a typed confirmation |
| Speed, direction | yes | yes | yes |
| Functions (lights, bell, horn) | yes | yes | yes |
| Route / turnouts | fixed by the schedule | throw by hand | throw by hand |
| Turnout interlock (no throw under an occupied or reserved route) | on | on, can be switched off | off |
| Signals and block protection (stop before a red, no entering an occupied block) | on | on | off |
| Raw DCC-EX commands | no | no | yes, logged |
| Times out | when you hand back | 10 min idle | 15 min, then back to full control |
| E-stop button, deadman, stop on fault | **always** | **always** | **always** |

**Always on, in every mode:**
- **E-stop button:** sends `<!>`, then turns track power off.
- **Deadman:** if the Throttle window closes, hangs or stops sending its heartbeat for 2 s, the
  service stops that loco.
- **Stop on fault:** any CSB1 track fault or overload stops driving and needs a fresh start.
- **Audit log:** each mode change, command and refusal goes to `services/data/throttle_audit.jsonl`
  with the time and the Pi user. The password itself is never logged.

## Password check

The service asks PAM (the Pi's own login system) to check the password of the user who is logged
in on the Pi desktop. It uses `libpam` through Python's standard `ctypes`, so nothing is
installed. Wrong passwords: after 3 failures the prompt locks for 60 s. A successful unlock lasts
until the mode times out (above) or the window closes.

## Semi-auto: taking over a scheduled train

The scheduled route keeps the turnouts; you control only the speed. How the handover works depends
on who drives the route:

- **A route the Pi drives (dispatcher or orchestrator):** the Pi stops sending speed for that train
  while you hold it, and resumes from your speed when you hand back. Clean, per train.
- **An EX-RAIL sequence on the CSB1 (the lap test today):** EX-RAIL's `</ PAUSE>` stops every
  loco and every sequence, not just one. A per-train handover needs the sequence itself to check a
  "manual" latch. I'd add that to the beer delivery sequence when it is written.

## Questions for you

1. Should semi-auto also ask for the password? Your note asked for one only in full control.
   I'd ask for it in every mode that moves a train.
2. In full control, should switching the turnout interlock off need the password again?
3. Debug's raw-command box: any DCC-EX command, or everything except reflashing and EEPROM writes?
4. Live tests of each mode: on the test track with one person first, as for the laps?
