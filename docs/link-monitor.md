# KITT Link Monitor

A permanent, read-only window on the Pi. The top half is a track diagram showing which blocks
were last reported occupied. The bottom half shows the serial traffic between the Pi and the
EX-CSB1 command station (left pane) and between the Pi and the Arduino Mega RFID reader (right
pane).

> **The Link Monitor is not a safety device.** It shows what was *last seen* on a link. That can
> be stale, incomplete or missing entirely. **Never use this screen to decide that track power is
> off** or that a train has stopped. Use the e-stop and look at the layout.

## How it works

```
lap_scheduler / supervised lap ──SerialTransport──▶ /dev/ttyUSB0 ──▶ EX-CSB1
          │ copy of each line (link_tap)
          ▼
 Unix datagram socket  ($XDG_RUNTIME_DIR/kitt-link.sock)
          │
          ▼
  link_monitor (read-only window)
```

- `services/pi_services/link_tap.py`: KITT's serial transports send a copy of each line as one small
  JSON datagram to a Unix socket. Each send is a single non-blocking call. Every error is swallowed,
  and if no monitor is listening the datagram is dropped. The tap is called only after each decision
  is made: a sent line after its bytes are written, a refused command after it was refused.
- `services/pi_services/dccex_serial.py`: `SerialTransport` and `SupervisedSerialTransport` take an
  optional `tap=`. With no tap they behave exactly as before. `lap_scheduler` passes a tap at both
  places it builds a transport.
- `services/pi_services/link_decode.py`: plain-English meanings for DCC-EX and RFID lines.
- `services/pi_services/link_layout.py`: the track diagram (below).
- `services/pi_services/link_monitor.py`: the window. It listens on the socket, never opens a serial
  port, never writes to a board and has no command that changes power or motion.

Only one program can hold a serial port at a time (KITT's transports `flock` it), so the monitor
cannot sniff a port on its own. That is deliberate: a sniffer would need root (usbmon), and a hub
daemon that owned the ports would put new code between the stop commands and the train.

## What it shows

- **Header, "last seen"**: track power (from the CSB1's `<p...>` replies), loco 6313 state (from
  `<l 6313 ...>` broadcasts), the last RFID tag, when a CSB1 restart banner or an e-stop was last
  seen, with how long ago. These are what the board last *said*, not live truth.
- **Track diagram** (top half): see [Track diagram](#track-diagram).
- **Two panes** (bottom half): every tapped line with a millisecond timestamp and its meaning.
  - cyan `→` Pi to board, green `←` board to Pi
  - red `✖` a command the transport refused (nothing was written)
  - yellow `◆` port opened, `◇` port closed, `⚠` link down
  - dim: noise such as `<* ... *>` diagnostics and sensor-list replies
- **Who holds each port**, under each pane title. Found by reading the `/proc/<pid>/fd` symlinks; the
  device itself is never opened. If JMRI (java) holds the port the pane says *traffic not visible*.
  A holder that is not sending tap events is shown as *not tapped, traffic not visible*.
- **Keys**: `p` pause (the panes freeze, the header keeps updating), `f` filter (all → no noise →
  important only), `q` quit. There are no other keys.

Decoded lines include `<p0>`/`<p1 MAIN>` (power), `<0>`/`<1 MAIN>` (power commands),
`<l cab reg speed functions>` (loco state), `<!>` (emergency stop), `</ KILL ALL>`, `</ START n>`,
`</ FREE n>`, `<F loco f s>`, `<H id s>`, `<iDCC-EX ...>` (CSB1 started or restarted), `<X>` (error),
`<* ... *>` (diagnostics), sensor lines, and the reader's `TAG`, `READY` and `ERR` lines.

## Track diagram

The top half draws the layout from a layout folder, by default `kitt/layouts/oval-4x8/`
(`--layout DIR` to pick another, `--no-layout` to hide it):

- `map.toml`: the dispatch map. Block names, EX-RAIL block IDs and each block's
  `occupancy_sensor` come from here, so the dispatcher and the diagram always agree.
- `diagram.toml`: one or more text drawings (`[[views]]`) of the track, each with a mask of the
  same shape that says which block, turnout leg, label or insulated gap each character is. The
  monitor uses the largest drawing that fits the window. Blocks that meet at a gap (`|` in the
  mask) are neighbours.

What it shows, from what the boards said (never from what the Pi sent):

| Seen | Drawn as |
|---|---|
| `<Q n>` from the CSB1, `n` = a block's `occupancy_sensor` | block **occupied**: heavy red line (`━`), name highlighted |
| `<q n>` | block **free**: normal line |
| no reply since start or since a CSB1 restart | **unknown**: dim dashed line (`┄`) |
| block has no `occupancy_sensor` in `map.toml` | **no detector**: dim dashed line, never shown free |
| `<H id 0>` / `<H id 1>` | turnout closed / thrown: the leg it is not set to is dim |
| `TAG <hex>` from the reader | the train for that tag (`[rfid.tags]`) on the reader's block (`[rfid] block`) |

The train name then follows the occupancy: when a block next to a labelled, occupied block becomes
occupied, the name is copied to it, and when a block goes free its name goes. With one train that
tracks it round the layout. With two trains in neighbouring blocks it is ambiguous, so the name is
dropped rather than guessed. This is display only; the dispatcher does not use it.

The panel subtitle says whether the CSB1 port is open in a tapped program. When it is not, the
drawing is **last seen and may be stale**: between laps nobody holds the port and detector changes
are not seen.

### What to fill in when the hardware arrives

Nothing in the code changes. In the layout folder:

1. **Block detectors (e.g. BD20s).** Wire each detector to a CSB1 sensor input, define the sensor
   in the sketch (`SENSOR_` alias), and set that number as the block's `occupancy_sensor` in
   `map.toml`. The block lights up on the next `<Q n>` / `<q n>`. (This is also what the dispatcher
   needs before it allows a live move through the block.)
2. **RFID.** In `diagram.toml`, set `[rfid] block` to the block the reader sits in and list each
   tag under `[rfid.tags]` (`"0A1B2C3D4E" = "6313"`). An unlisted tag is shown by its number. The
   reader's lines reach the monitor once the PR 20 tap hook (below) is in `rfid_bridge.py`.
3. **Turnouts.** `[turnouts]` IDs must match the sketch. The CSB1 reports `<H id state>` for real
   and virtual turnouts alike.

`--demo` uses made-up detectors (sensor 100 + block ID), puts the reader in the first block and
names tag `0A1B2C3D4E` as 6313, so the demo shows a train going round. The title says
*DEMO wiring*.

## What it cannot show

- **JMRI traffic.** When JMRI (DecoderPro) holds a port, its traffic does not pass through KITT's
  code, so nothing is seen.
- **The Arduino/RFID link, until PR 20 gets the tap hook** (below). The right pane is ready for
  `rfid` events but `rfid_bridge.py` does not send them yet.
- **Anything while no tapped program has the port open.** Between laps the CSB1 port is closed, so
  a CSB1 restart, a power change made from a throttle, or a short is not seen.
- **Anything while the monitor is closed**, or bytes that are not framed as `<...>` replies.
- Traffic from a program running as another user (the socket lives in that user's runtime dir).
- **Occupancy for blocks without a detector**, or while the CSB1 port is closed (see above).

## Running it

From the repo root:

```bash
python3 -m services.pi_services.link_monitor --demo
```

`--demo` plays scripted fake traffic (clearly labelled DEMO). It needs no hardware and does not
touch the socket or the log.

```bash
python3 -m services.pi_services.link_monitor
```

Live mode. Listens on `$KITT_LINK_SOCKET`, else `$XDG_RUNTIME_DIR/kitt-link.sock`, else
`/run/user/<uid>/kitt-link.sock`, else `/tmp/kitt-link-<uid>.sock` (the tap uses the same rule).
If another monitor is already listening, it shows *NOT LISTENING* and retries every 5 s.

Other options:

- `--compact`: one status line per link, plus one for the layout.
- `--layout DIR`, `--no-layout`: the track diagram's layout folder, or no diagram.
- `--replay services/data/link_monitor.jsonl`: show a saved log.
- `--headless`: plain text lines instead of the window (also used when `rich` is missing or the
  output is not a terminal).
- `--no-log`, `--log FILE`, `--socket PATH`, `--csb1-port`, `--rfid-port`, `--duration S`.

Live events are appended to `services/data/link_monitor.jsonl` (gitignored, rotated to `.1` at
5 MB). On start the last 200 events are reloaded and shown dimmed.

The window uses `rich`, which is installed on the Pi from Debian (`python3-rich`). It is not in
`requirements.txt`: the services stay stdlib-only and the monitor falls back to plain text without it.

## Permanent window on the Pi desktop

The Pi desktop is Wayland/labwc. `deploy/link-monitor/kitt-link-monitor.desktop` starts the
monitor in an `lxterminal` window through `lwrespawn`, which reopens it whenever it is closed (or
`q` is pressed) for as long as the desktop session runs. Install it with one copy:

```bash
mkdir -p ~/.config/autostart && cp deploy/link-monitor/kitt-link-monitor.desktop ~/.config/autostart/
```

It runs `deploy/link-monitor/run-link-monitor.sh`. The `.desktop` file names the repo at
`/home/flowtrain/KITT`; edit the `Exec=` path if the checkout is somewhere else. Notes:

- `lxterminal --no-remote` is needed: without it a second `lxterminal` hands its window to the first
  process and exits at once, and `lwrespawn` would keep opening windows.
- `--geometry=132x40` sizes the window so the large drawing and both panes fit. In a smaller window
  the monitor uses the small drawing (it fits 80 x 24).
- `lwrespawn` splits its arguments on spaces, so the `.desktop` title is `KITT-LINK`; the run script
  sets the window title to `KITT LINK` itself.
- If the monitor exits with an error the run script waits 10 s before `lwrespawn` restarts it.
- To stop it for good, delete `~/.config/autostart/kitt-link-monitor.desktop` and log out and in.

Do not create `~/.config/labwc/autostart` for this; the XDG autostart entry is enough.

## RFID bridge hook (to add on PR 20)

`services/pi_services/rfid_bridge.py` lives on the unmerged branch `feature/rfid-reader-jmri`.
When it lands, add the tap to `open_serial_lines` (about 15 lines):

```python
from services.pi_services import link_tap as lt

def open_serial_lines(path: str, baud: int, tap=lt.NULL_TAP) -> Iterator[str]:
    ...
    fd = os.open(path, os.O_RDONLY | os.O_NOCTTY)
    lt.safe_emit(tap, "open", path, f"{baud} baud")
    try:
        ...
            if not chunk:
                lt.safe_emit(tap, "linkdown", "", f"{path} closed (EOF)")
                raise EOFError(f"{path} closed")
            ...
                line = raw.decode("ascii", errors="replace").rstrip("\r")
                lt.safe_emit(tap, "rx", line)
                yield line
    except OSError as exc:
        lt.safe_emit(tap, "linkdown", "", str(exc))
        raise
    finally:
        os.close(fd)
        lt.safe_emit(tap, "close", path)
```

and in `main()`: `open_serial_lines(args.port, args.baud, tap=lt.LinkTap("rfid", program="rfid_bridge"))`.

Also note: `open_serial_lines` opens the Mega port **without `flock`**, unlike the CSB1 transports.
Two programs could open the reader at once and each would see only part of the byte stream. Adding
`fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)` after the open would match `SerialTransport`.

## Tests

`tests/unit/test_link_layout.py` checks the diagram file against the map and sketch, the
occupancy, turnout and train-label rules, and that the window puts the diagram above the panes at
80 x 24, 132 x 40 and 180 x 50. `tests/unit/test_link_monitor.py` checks that the transports behave identically with no tap, a
broken tap and a real tap; the decoder case table; a static check that `link_monitor`,
`link_decode`, `link_tap` and `link_layout` never open `/dev/tty*` or import a write path; and that the viewer runs
headless in `--demo` and live from the socket. No test opens a real serial device (the transport
tests use an `os.openpty()` pair, as `test_dispatch.py` does).
