# RFID Reader (Arduino Mega)

Arduino C++ sketch for an Arduino Mega 2560 reading a Seeed Grove 125 kHz RFID reader. It prints
one line per tag read on USB serial. On the Pi, `services/pi_services/mega_feed.py` holds the
Mega's port and passes every line to KITT LINK, which:

- shows each read in the RFID pane (`tag 0A1B2C3D4E read`, reader errors, reader restarts);
- labels the reader's block with the train named for that tag (`[rfid]` in the layout's
  `diagram.toml`, or `tag` in `kitt/locos/roster.toml`);
- uses the tag to say where a loco is (Locos panel).

**Superseded by `firmware/arduino/kitt_mega`,** which reads the reader the same way and also runs the BD20
detector and the track-power lamp. Keep this sketch for bench tests of the reader alone.

This folder is Arduino C++. It is not MicroPython. The `firmware/*/*.ino` files
elsewhere in `firmware/` are MicroPython.

## One sketch per Mega

The Mega on `/dev/ttyACM0` runs one sketch at a time. Flashing this one replaces whatever it runs
now. For normal running flash `firmware/arduino/kitt_mega`, which prints the same `TAG` and `ERR` lines
together with `OCC` and the lamp. This bench sketch listens on pin 19 (Serial1); the wiring file and
`kitt_mega` have the reader on pin 17 (Serial2).

## Wiring

| Reader (Grove) | Mega                          | Notes                          |
|----------------|-------------------------------|--------------------------------|
| VCC            | 5V                            | Reader power from the Mega     |
| GND            | GND                           | Common ground with the Mega only |
| TX             | pin 19 (RX1)                  | Serial1 receive                |
| RX             | not connected                 | Read-only use                  |

- Power the Mega from the Pi's USB port. Do not connect the Mega's GND to the track,
  to the EX-CSB1 DCC outputs, or to any rail.
- The MEGA Sensor Shield v1.3 may have only 3-pin headers. Use a Grove-to-jumper cable
  and wire VCC, GND, and TX to the matching pins. Check the labels on your board.

## Frame format

Assumed (RDM6300-style, common for 125 kHz Grove readers): 9600 baud, frame
`STX (0x02) + 10 ASCII hex ID characters + 2 ASCII hex checksum characters + ETX (0x03)`,
where the checksum is the XOR of the five ID bytes. Verify against your reader's
datasheet and the test below. If your reader differs, change `kReaderBaud` and
`decodeFrame()`.

## Output (USB serial, 115200 baud)

```
READY rfid_reader_mega
TAG 0A1B2C3D4E
ERR checksum
```

`ERR` is one of `frame_length`, `checksum` or `frame_overflow`. A tag held in range gives one
`TAG` line: repeat reads within 1.5 s are dropped on the Mega.

## Build and flash

`/dev/ttyUSB0` is the EX-CSB1. Do not upload to it. Check which port is the Mega with
`ls /dev/ttyACM* /dev/ttyUSB*` before and after plugging it in; on the KITT Pi it is `/dev/ttyACM0`.
Stop `mega_feed` first, because it holds the Mega's port.

```bash
arduino-cli core install arduino:avr
arduino-cli compile --fqbn arduino:avr:mega:cpu=atmega2560 firmware/arduino/rfid_reader_mega
arduino-cli upload -p /dev/ttyACM0 --fqbn arduino:avr:mega:cpu=atmega2560 firmware/arduino/rfid_reader_mega
```

## Test

1. Flash the sketch.
2. Open KITT LINK first. It only shows lines sent while it is running.
3. Start the feed from the repo root:

```bash
python3 -m services.pi_services.mega_feed --port /dev/ttyACM0
```

   Opening the port resets the Mega, so the RFID pane shows `READY rfid_reader_mega` once.
4. Hold a tag near the reader. The pane shows `tag <id> read` each time a tag is read. If you see
   only reader errors, the reader's baud rate or frame format differs from the assumption above.

Between tags the sketch prints nothing. If KITT LINK was opened after `mega_feed`, the holder line
says *mega_feed pid N: no line received since KITT LINK started* until the next tag.
