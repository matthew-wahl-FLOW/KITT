# Block signal indicators

Signal lamps for the track: one bicolour head at each end of every block, plus one track-power lamp.
Trains may run either way, so each block has two heads, one facing each approach.

| Lamp | Green | Red | Yellow (red and green both lit) |
|---|---|---|---|
| Block head | Block and the next block ahead are clear | Own block occupied (or unknown), or its route enters a turnout by a branch that is set the other way (or unknown) | Next block ahead occupied (or unknown) |
| Power (one) | Track power on | Power off (steady red) | Short |

The power lamp flashes red when the track state is unknown, so it can't be mistaken for a real power-off.
By default it is lit for 0.5 s and dark for 0.5 s, so it completes one blink each second.

Unknown never reads as clear. A missing or failed sensor shows red for its own block and yellow for
a block ahead. A turnout whose position is unknown makes red any head whose route enters it by a branch.

## Files

- `layout.py`: the track model and the strict TOML loader. The track plan and wiring live here, as data.
- `logic.py`: pure aspect rules. No I/O, so it is tested on any machine.
- `outputs.py`: LED drivers. PCA9685 over `/dev/i2c-N`, standard library only.
- `inputs.py`: sensor reads. Pi GPIO through gpiozero, imported only when a pin is opened.
- `mega.py`: block occupancy from an Arduino Mega over USB serial (`OCC <name> OCCUPIED|CLEAR` lines), with a reader thread and a staleness rule.
- `controller.py`: the loop. Writes only changed lamps, refreshes periodically, fails to red.
- `__main__.py`: command line.
- `layout.example.toml`: six blocks, two passing loops, four turnouts. A placeholder track plan.

## Describing the track

A track is a set of **connections**. Each connection joins two ports:

- a block end: `"MA.A"` or `"MA.B"`
- a turnout leg: `"T1.trunk"`, `"T1.straight"` (the through route) or `"T1.diverging"`

Each port appears in at most one connection. A block end with no connection is a dead end. The
loader rejects a head on a dead end, and it warns about connected ends that have no head.

## Adding things (no code changes needed)

**Add a block** `X`:
1. `[[blocks]]` with `id = "X"`, and `occupancy = { kind = "gpio", pin = N, active = "low" }`.
2. Add connections for both ends, for example `["X.A", "T5.trunk"]`.
3. Add a `[[heads]]` for each connected end, with two free channels on a driver.

**Add a turnout** `T5`:
1. `[[turnouts]]` with `id = "T5"`.
2. Connect its three legs to block ends or other turnout legs.

**Change a turnout's branch** (re-route a siding): edit the connections that touch its legs.

**Read a block's detector through an Arduino Mega**: set the block's occupancy to
`{ kind = "mega", port = "/dev/ttyACM0", name = "B1" }`. The Mega must run a sketch that prints
`OCC B1 OCCUPIED` / `OCC B1 CLEAR` (`firmware/arduino/bd20_occupancy` does this for an NCE BD20 on pin 24).
`run` opens each Mega port once and reads it in a background thread. A channel with no report for 3 s
shows unknown (red), and a port that cannot be opened is retried every 2 s. Two blocks cannot share one
channel name on the same port.

**Add a driver board**: a `[[drivers]]` with `bus`, `address` (the A0–A5 jumper setting), and
`invert`. Each board has 16 channels. Each lamp uses two.

**Add a lamp for a different signal**: a `[[heads]]` entry, or a `[power]`-style lamp. Lamp names
must be unique, and `power` is reserved.

Run `validate` after every edit. It names the table and key that are wrong.

## Commands

```bash
python3 -m services.pi_services.block_signals validate  services/pi_services/block_signals/layout.example.toml
python3 -m services.pi_services.block_signals explain   LAYOUT --turnout T2=diverging
python3 -m services.pi_services.block_signals simulate  LAYOUT --occupied C1 --power on
python3 -m services.pi_services.block_signals selftest  LAYOUT     # Pi: every lamp red, yellow, green
python3 -m services.pi_services.block_signals run       LAYOUT     # Pi: drive from the sensors
```

`validate`, `explain` and `simulate` open no hardware. `selftest` and `run` need the Pi, I2C
enabled (`raspi-config`), and `gpiozero` for `run`.

## Bench order

1. `validate` the layout, and read every warning.
2. `simulate` a few scenarios, and check each lamp is what you expect.
3. `selftest` on the Pi with no detectors connected. Watch every lamp. If a lamp is dark when it
   should be lit, set `invert = true` on that driver and run `selftest` again.
4. Connect one block detector and its optocoupler. Run `run` and check that block's heads.
5. Add the rest of the detectors, then the track-power sense last, with the rails isolated.

## Current limits and decisions

- **Turnout positions** are not read from the CSB1 yet. They default to unknown, so every head whose route
  enters a turnout by a branch shows red: in the example, the eight heads on MA, SA, MB and SB. The
  trunk-side heads (C1 and C2) are unaffected. Use `--turnout T2=diverging` to set positions by hand. A
  live feed (the CSB1's `<H id s>` lines) is the next thing to connect.
- **A cut detector wire reads as clear.** An open-collector BD20 output floats when its block is clear, so
  a broken OUT wire or a disconnected Mega pin looks the same as an empty block. Only the bench test
  (OUT to GND gives occupied) and a check that trains still show as occupied can catch it.
- **A Mega port is held by one reader.** `run` takes an exclusive lock on the port. If the RFID reader
  bridge reads the same Mega, one of them cannot open it. Give the detector its own Mega, or merge the readers.
- **Short detection** is not wired (`short = { kind = "none" }`). The yellow power lamp will not light
  until a source exists. The repo's CSB1 overload message has not been seen on hardware, so do not rely
  on its exact text until it is captured.
- **Route set against a head** shows red. A head goes red when its route enters a turnout by a branch that
  is not known to be set for it, whether the points are set the other way or the position is unknown. A
  dead end ahead still shows green.
- **Polarity** of the PCA9685 wiring is untested. The `invert` flag exists for that. Settle it with
  `selftest` before trusting any lamp.
- **Failure behaviour**: a stopped controller leaves the lamps as they were. Run it under systemd, and
  have the service call `all_red` on exit (it does on Ctrl-C and SIGTERM). If a sensor read fails, every
  lamp shows steady red, including the power lamp, which does not flash on a failed read.

## Tests

```bash
python3 -m unittest tests.unit.test_block_signals
```

The tests cover layout validation, the turnout-aware next-block walk, power and block aspects, PCA9685
register bytes, sensor polarity, unknown handling, the controller's write and fail-safe rules, and the
command line.
