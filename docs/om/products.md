# Products: test oval

Equipment on the 4' x 8' test oval as of 2026-12-16. Part records with pin details are in
[`hardware/parts/`](../../hardware/parts/).

| Item | Role | Key ratings | Notes |
|---|---|---|---|
| Arduino Mega 2560 with sensor shield v1.3 | Reads the BD20 detectors and the RFID reader; reports to the Pi over USB (`/dev/ttyACM0`) | 5 V logic. Shield headers per pin: S (signal), V (5 V), G (ground) | Runs `firmware/arduino/kitt_mega`. Passed a full pin test on 2026-12-16 (see [incident record](incident-2026-12-15.md)) |
| NCE BD20 block detector | One per block: detects current in the block's red feeder | Current transformer. Trips at 8 mA with 1 turn through the hole, 4 mA with 2 turns. Terminals: 1 GND; 2 LOGIC (open collector, LOW = occupied); 3 output that switches to ground while detecting; 4 V+ (5 to 12 V) | Detects changing current only (the DCC square wave), not steady DC. The indicator LED is external: long leg to terminal 4, short leg through 330 Ω to 1 kΩ to terminal 3 |
| EX-CSB1 command station, running DCC-EX | Track power (DCC) and turnout control | TO CONFIRM: output current rating | The only authority for track power and turnouts. Pi services authorize actions and never drive motors or servos directly. Replacement needed after 2026-12-15 |
| Peco SL-E89 Electrofrog turnouts (4) | T1 to T4 | Live (power-routing) frog | Frog fed through a relay; the factory link between the point blades and the frog is cut (check Peco's SL-E89 instructions first) |
| Servo driver, PCA9685-type board | Drives the four turnout servos for the command station | 16 PWM channels on I2C. TO CONFIRM: board model and I2C address | On the command station's I2C bus. Each turnout is a `SERVO_TURNOUT` on this board |
| MCP23017 I2C expander | Digital outputs for the frog relay inputs | 16 I/O on I2C. TO CONFIRM: I2C address and pins used | On the command station's I2C bus, next to the servo driver. Switched by the turnouts' ONTHROW and ONCLOSE handlers |
| 4-channel 5 V relay module, Songle SRD-05VDC-SL-C type | Frog polarity, one relay per turnout | SPDT, contacts rated 10 A. Optocoupler inputs with a JD-VCC jumper. Inputs are often active-low (TO CONFIRM on the module fitted) | One module for T1 to T4. No solid-state relays |
| 5 V, 5 A plug-in accessory supply | Servo driver V+, servos, relay coils, MCP23017 | 5 V DC, 5 A | Barrel-to-screw-terminal connector; no mains wiring. Plugged into the GFCI outlet |
| Raspberry Pi 5 | Runs the KITT services and KITT LINK; host for the CSB1 and the Mega over USB | TO CONFIRM: supply | Destroyed on 2026-12-15. Replacement needed |
| Grove 125 kHz RFID reader | Reads loco tags | UART, 9600 baud, to Mega pin 17 (Serial2 RX) | Per [`hardware/parts/grove-rfid-125khz.toml`](../../hardware/parts/grove-rfid-125khz.toml). Not connected as of 2026-12-11 |
| USB isolators (recommended) | Between the command station and the Pi, and between the Pi and the Mega | TO CONFIRM: model and USB speed | Added after 2026-12-15 so a fault on the track side cannot reach the Pi over USB |
| GFCI outlet | Mains feed for the track supply and the accessory supply | TO CONFIRM: rating | Added after 2026-12-15 |

## Sources

- BD20 trip points and terminals: NCE BD20 manual, as recorded in
  [`hardware/parts/nce-bd20.toml`](../../hardware/parts/nce-bd20.toml).
- Servo turnouts on the servo driver:
  [DCC-EX servo module reference](https://dcc-ex.com/reference/hardware/servo-module.html).
- ONTHROW, ONCLOSE, SET and DELAY:
  [DCC-EX EX-RAIL command reference](https://dcc-ex.com/exrail/exrail-command-reference.html).
