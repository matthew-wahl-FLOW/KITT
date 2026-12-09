# KITT Link Monitor

A permanent, read-only window on the Pi that shows the serial traffic between the Pi and the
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
- `services/pi_services/link_monitor.py`: the window. It listens on the socket, never opens a serial
  port, never writes to a board and has no command that changes power or motion.

Only one program can hold a serial port at a time (KITT's transports `flock` it), so the monitor
cannot sniff a port on its own. That is deliberate: a sniffer would need root (usbmon), and a hub
daemon that owned the ports would put new code between the stop commands and the train.

## What it shows

- **Header, "last seen"**: track power (from the CSB1's `<p...>` replies), loco 6313 state (from
  `<l 6313 ...>` broadcasts), the last RFID tag, when a CSB1 restart banner or an e-stop was last
  seen, with how long ago. These are what the board last *said*, not live truth.
- **Two panes**: every tapped line with a millisecond timestamp and its meaning.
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

## What it cannot show

- **JMRI traffic.** When JMRI (DecoderPro) holds a port, its traffic does not pass through KITT's
  code, so nothing is seen.
- **The Arduino/RFID link, until PR 20 gets the tap hook** (below). The right pane is ready for
  `rfid` events but `rfid_bridge.py` does not send them yet.
- **Anything while no tapped program has the port open.** Between laps the CSB1 port is closed, so
  a CSB1 restart, a power change made from a throttle, or a short is not seen.
- **Anything while the monitor is closed**, or bytes that are not framed as `<...>` replies.
- Traffic from a program running as another user (the socket lives in that user's runtime dir).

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

- `--compact`: one status line per link.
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

`tests/unit/test_link_monitor.py` checks that the transports behave identically with no tap, a
broken tap and a real tap; the decoder case table; a static check that `link_monitor`,
`link_decode` and `link_tap` never open `/dev/tty*` or import a write path; and that the viewer runs
headless in `--demo` and live from the socket. No test opens a real serial device (the transport
tests use an `os.openpty()` pair, as `test_dispatch.py` does).
