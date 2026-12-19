# KITT hardware reference

Every piece of hardware plugged into KITT (and the candidates for what comes next), the part file that describes it, and where each fact
comes from. The owner asked for it on 2026-12-12: "we need to have a full understanding of all our
sensors and how they are wired ... can't have any errors in this". Cirkitt Designer reads the part
files (`hardware/parts/*.toml`); the device inventory (`hardware/wiring/inventory.toml`) says how far
each device has got.

**Rule:** nothing is "known" without a source or the owner's confirmation. A fact we could not cite
is left out, and a note starting with `?` says what is missing. Where two official sources disagree,
the part file records both.

## What the Pi sees (read only, 2026-12-12)

**Post-fault note (2026-12-19).** This survey is pre-fault evidence. The Raspberry Pi 5 and the EX-CSB1
it describes were lost in the 120 V fault of 2026-12-15 (D-206: burn damage on the CSB1; the Pi is
judged dead, red LED only, H3). The NVMe is under recovery (H1). Everything that was connected during
the fault (the Mega, the hub, the display, the supplies) is checked in H6 before reuse. Read the table
as what was there on 2026-12-12, not as the current setup. The part files still describe the boards'
published designs; the replacement Pi and command station are not chosen yet (Q-047).

Taken with `lsusb`, `lsusb -t`, `/sys/bus/usb/devices`, a listing of `/dev/serial/by-id`, `lspci`,
`lsblk`, `/sys/class/drm`, `/sys/class/hwmon` and `/proc/device-tree`. No port or device was opened.

| Linux path | USB id | What it is | Part file |
|---|---|---|---|
| usb1 port 1 | 1a86:7523 | EX-CSB1's on-board CH340C, `/dev/ttyUSB0` | `ex-csb1` |
| usb3 port 1 | 2341:0042 | Arduino Mega 2560, `/dev/ttyACM0` | `arduino-mega-2560` |
| usb3 port 2 | 05e3:0610 | Genesys Logic USB 2.0 hub, 4 ports (brand unknown) | `usb-hub-genesys-0610` |
| usb3 port 2.1 | 046d:c52b | Logitech Unifying receiver, paired with a keyboard ("K540/K545") and a mouse ("Logitech Wireless Mouse") | `logitech-unifying-receiver` |
| PCIe 0001:01:00.0 | — | BIWIN CE430T5D100-512G NVMe SSD (KingSpec NX series), on an adapter not yet identified | — |
| HDMI-A-1 | — | display, EDID "AVC VTF-6510" (2017) | — |
| pwmfan | — | a fan on the Pi's fan header, spinning (about 7000 rpm) | — |
| — | — | Raspberry Pi 5 Model B Rev 1.1, 16 GB (revision e04171); 5 A supply detected | `raspberry-pi-5` |

Only **one** USB hub is visible. The owner's list has two: the second is not plugged into the Pi, or
is a power-only device. The Mini Maestro 12 is not plugged in.

## Every device and its sources

| Device | Part file | Main sources | Status of the facts |
|---|---|---|---|
| Raspberry Pi 5 | `raspberry-pi-5` | [Raspberry Pi documentation](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html) (repo commit 743d086); [RP1 Peripherals](https://datasheets.raspberrypi.com/rp1/rp1-peripherals.pdf) RP-008370-DS-1 (2023-11-07) Table 4; [product brief](https://datasheets.raspberrypi.com/rpi5/raspberry-pi-5-product-brief.pdf); [mechanical drawing](https://datasheets.raspberrypi.com/rpi5/raspberry-pi-5-mechanical-drawing.pdf); PCIe, debug-connector and HAT+ specifications | 40-pin header and all alternate functions (generated from the RP1 table text); fan, UART, PCIe pinouts. Open: which USB socket is which controller port; 3V3/5V header current; hole y positions |
| Arduino Mega 2560 Rev3 | `arduino-mega-2560` | [Datasheet A000067](https://docs.arduino.cc/resources/datasheets/A000067-datasheet.pdf); [pinout](https://docs.arduino.cc/resources/pinouts/A000067-full-pinout.pdf); [CAD files](https://docs.arduino.cc/static/00ab83283ad8f7aae17832d0fe1b1d51/A000067-cad-files.zip) MEGA2560_Rev3e; [Microchip DS40002211A](https://ww1.microchip.com/downloads/aemDocuments/documents/OTH/ProductDocuments/DataSheets/ATmega640-1280-1281-2560-2561-Datasheet-DS40002211A.pdf); ArduinoCore-avr 1.8.8 `pins_arduino.h` | Every header pad from the official board file; port, TQFP pin and alternate functions per pin, cross-checked three ways (core, Microchip table, board file). Open: which DC-jack contact is the centre |
| Mega Sensor Shield v1.3 | — | candidates only (Keyestudio KS0006 prints "MEGA Sensor Shield V1.3") | **Not identified.** Needs a photo of both sides; no part file until then |
| EX-CSB1 | `ex-csb1` | [Full guide](https://dcc-ex.com/mkdocs-test/support/ex-csb1/ex-csb1-full-guide/); [schematic](https://dcc-ex.com/mkdocs-test/_static/images/schematics/csb1-schematic.pdf); [design files](https://github.com/DCC-EX/EX-CSB1) RevB; TI DRV8874 SLVSF66A | Power, track, RailSync, USB, OLED connectors. Corrected: the CH340C is on the board (USB-C), not an adapter. Open: shipped revision; barrel-jack polarity; 10-25 V vs 12-25 V |
| NCE BD20 | `nce-bd20` | [NCE manual](https://ncedcc.zendesk.com/hc/en-us/article_attachments/200554199) rev 07/01/02; NCE price list 9-1-26 | Terminals 1-4, ratings, sensitivity and turn limits (at most 4 turns on a 5 A output). Open: dimensions, hole size |
| Pololu Mini Maestro 12 | `pololu-mini-maestro-12` | [User's guide](https://www.pololu.com/docs/0J40) (PDF © 2001-2022); [dimension diagram](https://www.pololu.com/file/0J1173/mini-maestro-12-channel-usb-servo-controller-dimensions.pdf) 2017-07-10; product pages 1352/1353 | Every header pin, channel rows, servo power, jumper, holes. The Maestro is allowed again as a turnout controller type under D-204 (D-218, which supersedes Mom's M-03 "eradicated"); not the default type (Q-033). The inventory lists one as a spare (`maestro`, Mom-reported). Open: whether KITT has one on hand and which (1352 or 1353); servo-power polarity is from Pololu's labelled photo only |
| Grove 125 kHz RFID reader | `grove-rfid-125khz` | [Seeed wiki](https://wiki.seeedstudio.com/Grove-125KHz_RFID_Reader/) (2022-01-06), Seeed product page and datasheet 113020002 | Grove pins, supply 4.75-5.25 V, UART 9600 8N1. Open: reader chip, current draw, output level, jumper default, holes |
| Genesys USB 2.0 hub | `usb-hub-genesys-0610` | Pi survey; usb.ids; Genesys GL852G-60 datasheet rev 1.10 (default PID 0610) | Brand, model and power supply unknown |
| Logitech Unifying receiver, keyboard, mouse | `logitech-unifying-receiver` | Pi survey; Logitech Unifying and MK540 pages | Logitech's MK540 page gives receiver C-U0007: the label will confirm. Keyboard and mouse models unknown |
| Track-power lamp LEDs and resistors | `led`, `resistor` (generic) | owner's kit (Amazon B073QMYKDM) | LED specs and resistor values unknown: photo of the box and the colour bands asked for |
| Power supplies (Pi, CSB1) and the power bar | `psu-dc` (generic) | — | Models and ratings unknown: labels asked for. The Pi reports a 5 A USB-PD supply and 5.10 V |
| Display, NVMe adapter, fan, case | — | Pi survey | Models unknown: labels asked for |
| Cables | — | — | Not recorded yet |

## Mom-reported records this reference follows

Mom (the coordinator lost with the Pi) reported these as owner decisions on 2026-12-12, through Mom and
Block Controller Hut. None has an owner-written record, so each is labelled with its record in
`decisions.md` on the `coordination` branch; the original wording follows the label.

- **Own supply (M-08, U-02; Mom-reported, unproven; supplies depend on Q-011 and Q-012).** Every
  Arduino gets its own power supply (the test-table Mega now, every hut Mega later). USB is data only.
  The Arduino supplies plug into the same power bar as the CSB1. LED driver boards and servos get their
  own 5 V supply.
- **No Maestro (M-03; superseded by D-218: the Maestro is allowed again as a turnout controller type
  under D-204, not the default, Q-033).** Original record: no Maestro in the design. Turnout servos run
  from the Mega through a PCA9685 at 50 Hz (ServoEasing), with the IR foul check on the Mega. The test
  table works like a full-size hut ("hut 0").
- **Turnouts by DCC accessory command (M-02; Mom-reported; matches D-228, which keeps the CSB1 as the
  only authority for turnout commands).** Each hut reads the track through an optocoupler and decodes
  with NmraDcc (Block Controller Hut leads the design).

## Candidates (nothing below is chosen or bought)

Part files for candidates carry `candidate = true` and say CANDIDATE in the title. The inventory may
point at them only from `planned` or `acquired` items (a test checks this).

| Part | Part file | Sources | Notes |
|---|---|---|---|
| PCA9685 chip | `nxp-pca9685` | [NXP data sheet Rev. 4, 2015-04-16](https://www.nxp.com/docs/en/data-sheet/PCA9685.pdf) | Not a candidate: PCA9685 boards were chosen (Mom-reported, M-03, U-01). Power-up: all outputs LOW; OE high gives MODE2 OUTNE's state; 25 mA max per output, 12 mA guaranteed sink at 0.5 V; 50 Hz = prescale 121 (derived) |
| PCA9685 board | `adafruit-pca9685-815` | [Adafruit design files rev C](https://github.com/adafruit/Adafruit-16-Channel-PWM-Servo-Driver-PCB) @32578c8; learn guide; product page | **Candidate**: KITT's board is not known. Exact outline, holes and every pad position (`xy`) for the hut CAD; 220 ohm output resistors; OE pulled low by 10 kohm; heights only from Adafruit's 3D model |
| 6N137 optocoupler | `optocoupler-6n137` | onsemi HCPL2631M/D Rev. 3 (2024-10); Vishay 84732 Rev. 2.2 (2023-03-15) | **Candidate**. Pins agree; ratings differ (IF max 50 vs 20 mA). Needs a reverse diode on the LED (VR max 5 V) and a pull-up: Vishay say 330 ohm-4 kohm, the DCC circuits the NmraDcc author links use 10 kohm |
| H11L1 optocoupler | `optocoupler-h11l1` | onsemi H11L3M/D Rev. 4 (2024-09); Isocom DB92224 | **Candidate**. Schmitt output; on at 1.6 mA; VR max 6 V |
| 1N4148 diode | `diode-1n4148` | Vishay 81857 Rev. 1.6; onsemi 1N914/D Rev. 6 | **Candidate** reverse diode across the optocoupler LED |
| MAX485 | `max485` | [MAX485 data sheet 19-0122 Rev 10](https://www.analog.com/media/en/technical-documentation/data-sheets/MAX1487-MAX491.pdf) | **Candidate**, chip only. RS-485 or CAN for the hut bus is open (Q-044). The blue MAX485 module has no maker datasheet |
| IR foul pair, throwbar position switch, bus modules, bucks | — | — | **Not chosen**: no part files until the owner picks (Block Controller Hut) |

**DCC input circuit:** the NmraDcc library (v2.0.17, LGPL-2.1) publishes no schematic. Its author
recommends [two circuits](https://mrrwa.org/dcc-decoder-interface/): Kuffer/OpenDCC (6N136, alt.
6N137; 1.5 kohm series, 1N4148 reverse diode, 10 kohm pull-up) and the Iowa Scaled Engineering
ARD-DCCSHIELD (6N137, 1 kohm, amber LED as the reverse diode, 10 kohm pull-up). The common
"1 k + 1N4148 + 10 k + 6N137" matches neither exactly. NmraDcc's own list of tested chips does not
include the Mega 2560; its examples use pin 2. Resistor wattage on the DCC side waits for a measured
or cited track voltage.

### PCA9685 boards: OE and going dark (asked by Mom, 2026-12-12)

- **On the Adafruit 815 (candidate), OE is pulled LOW**: R7 = 10 kohm from OE to GND on both
  Adafruit designs (rev C and 2012; tolerance not stated). OE left open = outputs enabled.
- **NXP:** OE reads high at VIH >= 0.7 x VDD (3.5 V at 5 V), max 5.5 V; leakage +-1 uA (Table 14).
  With OE high the outputs take MODE2 OUTNE, which is 00 (LOW) at power-up, so "OE high = dark" holds
  only for LEDs wired source-style (output -> resistor -> LED -> GND).
- **Pull-up that wins against R7 (derived):** Rup <= 0.43 x Rpd from the board's own VCC: 4.3 kohm or
  less for one board, 10 kohm / n for n boards sharing one OE line (1.07 kohm or less for 4). No
  tolerance is published for R7, so leave margin.
- **Where the pull-up sits matters more (derived):** with R7 fitted and the pull-up at the Mega end, a
  broken or unplugged OE wire lets R7 pull OE low and the lights stay ENABLED with their last state.
  For dark-on-failure, fit the pull-up at the board, or remove R7 and pull up at the board. Then a
  Mega reset or hang (its pins are tri-stated during reset, Microchip DS40002211A 2.3.3) and a broken
  wire both give OE high.
- **Other defaults:** SDA/SCL 10 kohm to VCC on every board (n boards = 10 kohm / n, plus the Mega's own
  10 kohm on D20/D21); A0-A5 10 kohm to GND, jumper to VCC; the reverse-polarity FET protects the V+
  terminal only, and V+ isn't used by the chip.
- **For a clone board:** none of this applies until its schematic or a measurement says so.

### Mega on its own supply

- Plug: 5.5 mm sleeve negative, 2.1 mm centre pin positive; Mega 2560 Rev3 jack 7-12 V, 1 A
  ([Arduino power page](https://docs.arduino.cc/learn/electronics/power-pins/), 2024-04-16).
- The 5 V regulator is an LD1117S50 (SOT-223): 15 V absolute maximum in, 800 mA out minimum,
  110 °C/W, 125 °C junction (ST DocID2572 Rev 38). **Derived:** 12 V in with 200 mA of 5 V load is
  1.4 W, past the junction limit; 9 V in with 200 mA is 0.8 W. Safe dissipation is about 0.77 W at
  40 °C (Cirkitt checks it as `regulator_w`). So a 9 V supply suits a Mega better than 12 V, and
  5 V loads (lights, servos) belong on their own supply (Mom-reported, unproven: M-08, U-02).
- With VIN above about 6.6 V (derived from the switch-over divider) the board runs from VIN and
  ignores USB power, so USB stays data only.

### Candidate supplies (Mean Well datasheets; the owner chooses)

| For | Candidate | Output | Plug / terminals | Datasheet |
|---|---|---|---|---|
| Mega, 9 V | GST18A09-P1J | 9 V 2.0 A | P1J 5.5/2.1 mm centre +; desktop, IEC C14 inlet | [GST18A](https://www.meanwell.com/Upload/PDF/GST18A/GST18A-SPEC.PDF) (2026-04-03) |
| Mega, 9 V (wall plug) | NGE18x09-P1J | 9 V 2 A | P1J; interchangeable mains plug (I), EU (E), US (U) | [NGE18](https://www.meanwell.com/Upload/PDF/NGE18/NGE18-SPEC.PDF) (2026-01-14) |
| Mega, 12 V | GST18A12-P1J, NGE18x12-P1J | 12 V 1.5 A | P1J | as above |
| 5 V, plug-in | GST25A05-P1J / GST40A05-P1J / NGE18x05-P1J | 5 V 4 / 5 / 3 A | P1J | [GST25A](https://www.meanwell.com/Upload/PDF/GST25A/GST25A-SPEC.PDF), [GST40A](https://www.meanwell.com/Upload/PDF/GST40A/GST40A-SPEC.PDF) |
| 5 V, chassis | RS-25-5 / LRS-35-5 / LRS-50-5 / LRS-75-5 | 5 V 5 / 7 / 10 / 14 A | screw terminals, needs an enclosure and earth | [RS-25](https://www.meanwell.com/Upload/PDF/RS-25/RS-25-SPEC.PDF), [LRS-35](https://www.meanwell.com/Upload/PDF/LRS-35/LRS-35-SPEC.PDF), [LRS-50](https://www.meanwell.com/Upload/PDF/LRS-50/LRS-50-SPEC.PDF), [LRS-75](https://www.meanwell.com/Upload/PDF/LRS-75/LRS-75-SPEC.PDF) |
| 5 V, DIN rail | HDR-60-5 | 5 V 6.5 A | DIN rail, screw terminals | [HDR-60](https://www.meanwell.com/Upload/PDF/HDR-60/HDR-60-SPEC.PDF) (2026-10-09) |

Servo stall currents size the 5 V supply; they are not known until the servos are chosen. No part
files are made for supplies until the owner picks; the generic `psu-dc` part takes the rating.

## Things that matter for wiring

- **Mega I/O:** 20 mA per pin (Arduino); 40 mA absolute maximum per pin, 200 mA per VCC/GND pin, and
  port-group sums of 100 or 200 mA (Microchip, listed in the part notes). D0/D1 are the USB link to
  the Pi. D20/D21 have 10 kohm pull-ups to 5 V on the board.
- **RFID on Serial2:** D17 is RXD2 (PH0), D16 is TXD2 (PH1). `kitt_mega` reads the reader on D17; the
  test checks that against the part file.
- **BD20 LOGIC** is open collector with no pull-up. NCE specify a 10 kohm pull-up to 5 V; `kitt_mega`
  uses the Mega's internal pull-up (20-50 kohm, Microchip).
- **Pi GPIO is 3.3 V and not 5 V tolerant.** 50 mA total across all GPIO; no per-pin maximum is
  published for the Pi 5.
- **Maestro RX** is 0-5 V TTL. A 3.3 V sender "probably" works but is not guaranteed (Pololu): the
  Mega's 5 V TX suits it.
- **Mega VIN** is after the reverse-polarity diode: feeding VIN has no reverse protection.

## Licences

Nothing from these sources is copied into git; the part files hold cited facts and link to the
documents. Arduino's design files and pinout are CC BY-SA 4.0 and Raspberry Pi's documentation is
CC BY-SA 4.0, so those could be committed with attribution if ever needed. The RP1 and other
Raspberry Pi specifications are CC BY-ND 4.0; Microchip, Pololu, NCE, Genesys and the DCC-EX hardware
files carry no licence to copy: link only.

## Checks

`tests/unit/test_hardware_parts.py` (stdlib, reads files only):

- every specific part cites sources with a URL and a revision or date, and states its licence;
- connectors and pins agree (each pin on one connector, at its position);
- the Mega: 70 I/O pins named as Arduino names, ports equal to ArduinoCore-avr 1.8.8 (an embedded copy,
  plus the installed core when present), serial, SPI, I2C and interrupt functions, 15 PWM pins, header
  sizes and order, the 5 V and GND nets, and `kitt_mega`'s Serial2 on D17;
- every inventory pin role on the Mega fits the pin (a `serial-rx` pin has an RXDn function, and so
  on), and every `item_pin` exists on the item's part;
- the Pi: the 40-pin header layout, GPIO0-27 once each at 3.3 V, and key alternate functions;
- the Maestro: the logic header order, the 12 channel rows and VIN 5-16 V.

`python3 -m services.pi_services.cirkitt_erc` loads every part through Cirkitt's loader.

## Open questions for the owner (asked through Mom, 2026-12-12)

Photos or labels of: the second USB hub, both hubs' brand and power; the mouse and keyboard
labels; the display; the Pi's case, fan and NVMe adapter; the sensor shield (both sides); every power
supply and the power bar; whether the Mini Maestro 12 is on hand; the RFID reader's board; the LED box
and the lamp resistors' colour bands; the USB cables; which Pi USB socket each plug is in; the revision
printed under the EX-CSB1.
