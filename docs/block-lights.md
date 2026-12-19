# Block occupancy lights (five per block)

**Status 2026-12-12: designed; the owner approved the meanings, colours and mount. Nothing is wired,
printed or flashed yet.** The Mega line is agreed with the Mega Firmware session. Lights 2 and 3 are planned on a
PCA9685 driver board (the owner lifted the PCA9685 hold on 2026-12-12; Mom is asking the owner to confirm it for
the block lights), with direct Mega pins kept as a fallback. Still with the owner: that confirmation, and the
model and voltage of the Mega's own supply.

The owner asked for this on 2026-12-12:

> get someone to start working on a 3 lights for each block. that should go on when the block is occupied.
> we want a light that is connected to the bd20 as shown in its manual and one that is connected to the
> arduino. by design the first light should go when current draw is sensed. the second light should go when
> the pi/arduino recognised something is there. third light when the programming train logic says something
> is there based on routes. the last two lights should blink when a block is about to be occupied by a train.

Owner answers (2026-12-12): meanings as below ("Approve as written"); LEDs "white, white, white"; mount
"track side but positioned horizontally. the colour lights should be vertical on a post", which we take to mean
that these lights sit in a horizontal row, so they can't be mistaken for the coloured signals, which stand
vertical on a post; power: "arduinos to have their own power supplies", then the correction "usb to the mega
should be power still too. dont change that until you are told. leave it as a pending item and track it."
Later the same day the owner gave the go-ahead (relayed by Mom): the test-table Mega gets its own supply now,
on the same power bar as the CSB1; USB is for data only; the LED driver boards and servos get their own 5 V
supply. The supply's model and voltage are to be confirmed by the owner.

Asked what lights 2 and 3 should show when the Mega is lost, the owner (2026-12-12) added two red lights:
"could we have a fourth light (red) that blinks when pi is lost?" and "a 5th (red) light that blinks when mega
is lost". And asked "if the mega is lost, are lights 2 and 3 still functional?": **no**. Lights 2 and 3 are
driven by the Mega, so without it they go dark, and light 5 says why. Light 1 keeps working (it needs only
the BD20 and its supply).

## The five lights

Each block gets one trackside fixture with five LEDs in a row: three white, then two red. Left to right,
seen from the aisle, with the numbers engraved under them:

| # | Light | Lit when | Driven by | Works with the Pi off? |
|---|---|---|---|---|
| 1 | current draw | the block's BD20 senses current | the BD20's own lamp driver (no software) | yes: it runs off the Mega's own supply |
| 2 | sensor | the Pi/Arduino detection says occupied | `kitt_mega`, through a PCA9685 channel, from `block_lights.py` | no: winks unknown within 5 s |
| 3 | logic | KITT's train/route logic puts a train there | `kitt_mega`, through a PCA9685 channel, from `block_lights.py` | no: winks unknown within 5 s |
| 4 (red) | Pi lost | blinks when the Mega has had no update from the Pi for 5 s | `kitt_mega`, through a PCA9685 channel | yes: that is its job |
| 5 (red) | Mega lost | blinks when the Mega is lost (crashed, resetting, unplugged, unpowered) | a self-flashing LED that gets power when the Mega lets go of the board | yes |

### Lights 2 and 3: what each pattern means

| Pattern | Meaning |
|---|---|
| steady | occupied |
| fast blink (0.25 s on, 0.25 s off) | a train is about to enter (the block KITT LINK's track map draws mid blue, "next block ahead") |
| wink (0.1 s on every 2 s) | **unknown**: no detector, a detector not commissioned, a stale reading, sensor and logic disagree, KITT LINK's report missing or older than 10 s, or the Pi silent for 5 s (also the power-up state) |
| dark | known clear, and nothing about to enter |

When two apply, **occupied beats about-to-enter, which beats unknown**. Dark is shown only for a block that
is known to be clear: occupancy is never guessed (CLAUDE.md, owner 2026-12-11).

How the states come from KITT's occupancy engine (`occupancy.py`), block by block:

- **Light 2 (sensor):** steady when the block reads OCCUPIED from a detector (source SENSOR or SENSOR+LOGIC);
  dark only when a fresh, commissioned detector reads CLEAR and logic agrees; otherwise unknown.
- **Light 3 (logic):** steady when the engine's logic says a train may be in the block (its span or tail,
  including an unidentified train it tracks); dark only when no train may be there and the block is CLEAR;
  otherwise unknown.
- **About to enter:** `link_locos.next_block`: the train was placed by its RFID tag, its direction is known,
  and no unknown or assumed turnout is on the way. KITT LINK writes these blocks into its shared report.

On the test track today: B1's BD20 is unwired and uncommissioned, and B2–B6 have no detector, so light 2
winks on every block. Light 3 winks too until an admin confirms blocks clear by eye or a train is placed.

### Lights 4 and 5: red, for a lost Pi or a lost Mega

They show the same thing on every block, since the Pi and the Mega serve the whole table.

| What is wrong | Light 1 | Lights 2, 3 | Light 4 (red) | Light 5 (red) |
|---|---|---|---|---|
| nothing | BD20 | as above | dark | dark |
| the Pi is lost: no block-lights line for 5 s (the Pi, `mega_feed` or the USB link is down) | BD20 | wink (unknown) | **blinks** | dark |
| the Mega is lost: crashed, resetting, in its bootloader, unplugged or unpowered | BD20 | dark | dark | **blinks** |
| the light board's own 5 V supply is off | BD20 | dark | dark | dark |

- **Light 4** is an ordinary red LED, wired and driven like lights 2 and 3. `kitt_mega` blinks it (0.5 s on,
  0.5 s off) whenever its 5 s block-lights watchdog has fired, and darkens it at the next good line. If
  KITT LINK alone is closed, the Pi still sends lines (every light unknown), so light 4 stays dark and lights
  2 and 3 wink.
- **Light 5** has to blink with nothing driving it, so it is a red **self-flashing LED** (one with a flasher
  chip inside), not something the Mega blinks. It is wired the opposite way to the others: 5 V →
  resistor → flashing LED → board channel, where the 5 V is **the same `psu_acc` 5 V that feeds the board's
  VDD** (so the LED can never push current into an unpowered chip through its output's protection diode). The channel is LOW at power-up and whenever the board's OE is
  high (see the datasheet notes below), so the flashing LED gets power and blinks on its own exactly when the
  Mega is not running the board. While `kitt_mega` runs, it drives that channel HIGH (full ON), which leaves no
  voltage across the LED: dark. The flashing LEDs are not in the owner's kit as far as is recorded: they have
  to be bought, and their supply range and current come from their datasheet.
- **Start-up order** (Mega Firmware session): `kitt_mega` first writes every channel (ch 14 and 15 full ON, lights 2
  and 3 unknown, light 4 off) and only then pulls OE (D4) low. Until then light 5 flashes, which is right: the
  Mega is not ready. `READY` lists `lights 0x46:0,...,0x46:11 pilost 0x46:12,0x46:13 megalost 0x46:14,0x46:15`.
- **A hung Mega** (running but stuck, still holding OE low) would leave the board frozen with light 5 dark.
  While `mega_feed` runs this is covered: the hung sketch stops its once-a-second `OCC` lines, `mega_feed`
  resets the Mega with a DTR pulse after 3 s, the reset lets OE go high (light 5 flashes) and the sketch
  restarts. **Open case:** a hang while `mega_feed` is not running. The ATmega2560's own watchdog timer would
  cover it, but it is **not planned without a bench test and the owner's yes**: some Mega 2560 bootloaders
  keep resetting after a watchdog reset until the power is cycled, and this board's bootloader has stuck
  before (docs: the reset-gap bench test). That question is with the owner through Mom.
- **The I2C link lost, the Mega still running:** the board keeps its last state, with light 5 dark. So when a
  write to the board fails (no acknowledge), `kitt_mega` reports `FAULT lights 0x46 <reason>` and lets OE go
  high (D4 high): lights 2–4 go dark and light 5 flashes, exactly as for a lost Mega. It takes OE back only
  after the board answers again and every channel has been rewritten.
- **To check on the bench** (not verified yet): light 5 flashes at power-up, on a Mega reset, with the Mega
  unplugged and with the I2C cable pulled; lights 2–4 are dark in each case.

## How the Pi side works (nothing opens a port)

```
KITT LINK (view only) --writes--> services/data/occupancy_report.json (blocks, trains, approaching)
                                         |
                                  block_lights.py (reads it; data file kitt/layouts/oval-4x8/block_lights.toml)
                                         |
mega_feed (the Mega's one port owner) --"L" + 12 digits--> /dev/ttyACM0 --> kitt_mega --I2C--> PCA9685 0x46 --> 12 LEDs
```

- `services/pi_services/block_lights.py` turns the report into the 12 states. It never writes a file and
  never opens a device. `python3 -m services.pi_services.block_lights` shows what the lights would show now.
  `mega_feed` calls `LightsSource().next_command(caps)` (the same shape as the temperature bar's source),
  where `caps` is the Mega's READY line or its parsed pins.
- KITT LINK's only change: it saves the next blocks ahead (`approaching`) in the report file it already
  writes. That is display data, not a command path; KITT LINK still sends nothing to any board.
- The line for the Mega (agreed with the Mega Firmware session, 2026-12-12): exactly `L`, then two digits per
  block in the data file's order (light 2, light 3), `0` dark, `1` steady, `2` fast blink, `3` unknown, then a
  newline. `kitt_mega` applies it only if all 12 digits and the newline arrive within 50 ms; anything else leaves
  the lights unchanged and prints `BAD lights`. Replies: `OK lights <digits>`, and `WATCHDOG lights` after 5 s
  with no line (every light unknown, also at power-up). `READY` lists the 12 outputs after `lights`, in order:
  `0x46:0,0x46:1,...,0x46:11` for the PCA9685 (its address), or Arduino pin numbers (`54,55,...`) for the fallback.
  `block_lights.py` only counts them, so either form works. `mega_feed` writes the whole line in one write, at most once a second, right after a
  line from the Mega, never before `READY` or during its DTR recovery. The Mega Firmware session writes the
  `kitt_mega` and `mega_feed` parts.

## Wiring

### Light 1: from the NCE BD20 manual

Source: *NCE Power Pro BD-20 DCC Block Detector Manual*, last revised 07/01/02
(`hardware/parts/nce-bd20.toml` links it). Its terminal block:

| Terminal | Name | What the manual says |
|---|---|---|
| 1 | GND | common ground for the logic output and the LED/relay supply |
| 2 | LOGIC | open collector to terminal 1 when occupied; 500 µA to 10 mA, 12 V max, specified with a 10 kΩ pull-up to 5 V. This is what the Mega reads on D24 for B1 |
| 3 | relay driver | open collector; "the maximum current that can be controlled by the terminal 3 is 150mA" |
| 4 | +V | "a DC power supply of between 5 and 12 Volts" for the onboard LED and the relay driver |

The manual gives two indicator options:
- *Optional LED indicator:* power terminals 1 (−) and 4 (+) from a 5–12 V DC supply and the **onboard LED**
  lights when the detector activates.
- *Optional relay driver output:* the same supply on 1 and 4, and a relay coil "or external lamp" between
  terminals **4 and 3**.

Light 1 in the fixture uses the second option (the onboard LED lights as well):

```
supply +  ──┬── BD20 terminal 4 (+V)
            └── R1 ── LED anode (long leg) ── LED cathode ── BD20 terminal 3 (relay driver)
supply −  ───── BD20 terminal 1 (GND) ── Mega GND (already joined for the LOGIC wire)
```

- **Supply:** the Mega's own DC supply (owner go-ahead 2026-12-12: on the same power bar as the CSB1, USB for
  data only). It goes to the Mega's barrel jack (7–12 V) and, from the same supply, to BD20 terminals 4 (+) and
  1 (−), so light 1 keeps working with the Pi off. The Mega takes its power from the barrel jack whenever that is
  above about 6.6 V, even with USB plugged in. **Model and voltage: to be confirmed by the owner**; it must be
  7–12 V DC to suit both the Mega and the BD20. Never use track power (DCC), and keep the BD20's lamp off the
  separate 5 V supply for the LED driver boards and servos. The CSB1 has its own supply; this is a second one.
- **R1 is not in the manual.** It is worked out from the supply so that all three white LEDs are about equally
  bright (about 4 mA, like lights 2 and 3 at 470 Ω), taking a white LED at about 3.2 V (to be checked against
  the kit's data): 5 V → 470 Ω, 7.5 V → 1 kΩ, 9 V → 1.5 kΩ, 12 V → 2.2 kΩ. If lights 2 and 3 use 1 kΩ, double
  these. Any of them is far under terminal 3's 150 mA.
- The manual does not say whether powering terminal 4 changes the LOGIC output. After wiring, redo B1's loco
  on/off test (docs/commissioning.md) before B1 is commissioned again.
- Light 1 shows exactly what the BD20 senses. On 2026-12-09/10, B1's BD20 read OCCUPIED with no loco on
  B1, even with fewer coil wraps; the cause was never found (the B5/B6 shorts and whether B1's inside rail has
  its own bus feed are still open with the owner). Until that is resolved, light 1 on B1 may be lit with no train.
- B2–B6 have no BD20 on the test track. Their light 1 stays unwired until a detector is fitted.

### Lights 2 and 3: a PCA9685 board (planned)

The owner, 2026-12-12 (Block Controller Hut session, relayed by Mom): the Mini Maestro is dropped; servos and
lights run from the Mega through PCA9685 boards; "Lift the PCA9685 "not for now" hold for servo and light
boards"; the test table works like a full-size hut ("hut 0"), whose Arduino powers its blocks' lights. Mom is
asking the owner to confirm the block lights on a PCA9685.

- **One PCA9685 for the block lights**, on the Mega's reserved I2C pins D20/D21. It is a board of its own: the
  servo board runs at 50 Hz, and a board has one frequency for all 16 channels; keeping them apart also means a
  servo fault never touches the lights. **Address 0x46**, a board
  item of its own (`i2c = ["0x46"]`), set by the Pin Map session's hut-0 pin map, which the owner approves as a
  whole. Others on the bus: 0x40/0x41 signal boards, 0x42 turnout servos, 0x43 Pi temperature bar, 0x44/0x45
  held for the fridge sensor, 0x48–0x4B turnout stop lights, 0x50–0x57 EEPROMs, 0x58–0x5B EPICAC, 0x70 (all-call).
- **Channels** (all 16 may be used):

| Block | Light 2 | Light 3 |
|---|---|---|
| B1 west curve | ch 0 | ch 1 |
| B2 east curve | ch 2 | ch 3 |
| B3 north main | ch 4 | ch 5 |
| B4 north bypass | ch 6 | ch 7 |
| B5 south main | ch 8 | ch 9 |
| B6 south bypass | ch 10 | ch 11 |

| Channel | Lights | Wired |
|---|---|---|
| ch 12 | light 4 (red, Pi lost) of B1, B2, B3 | **sourced** (dark when the board is not driven); each LED has its own resistor, at most about 3 mA each (about 1 kΩ for a red LED), so the channel stays under its 10 mA source limit |
| ch 13 | light 4 of B4, B5, B6 | **sourced**, as ch 12 |
| ch 14 | light 5 (red self-flashing, Mega lost) of B1, B2, B3 | **sunk** on purpose (lit when the board is not driven): 5 V → resistor → flashing LED → ch 14 |
| ch 15 | light 5 of B4, B5, B6 | **sunk**, as ch 14 |

Channels 0–13 are sourced and 14–15 are sunk, so each channel's wiring shows the state it takes when nothing
drives it. A channel may sink 25 mA, so three flashing LEDs fit only if each draws at most about 8 mA.
Self-flashing LEDs often draw 10–20 mA. Once their model and datasheet current are known: either they fit
(three per channel), or each of ch 14 and ch 15 switches its three LEDs through a small transistor or MOSFET.
**That switch must keep "channel LOW = lit"**, because LOW is what the board gives at power-up, with OE high
and with a dead Mega (Mega Firmware session). A plain NPN or N-MOSFET low-side switch does the opposite
(LOW = off) and would leave light 5 dark exactly when the Mega is lost: not allowed. Use a high-side PNP or
P-MOSFET whose source/emitter is on the same `psu_acc` 5 V as the board, driven from the channel (LOW = on,
HIGH = off), with a pull-down on its gate/base so it stays on when the channel is undriven; then 5 V → switch →
resistors → flashing LEDs → GND. Splitting the LEDs over more channels would need a second board: all 16
channels of this one are used.
The `kitt_mega` start-up order and `READY` line then name ch 14 and ch 15 for light 5.

- **Wiring per LED (the channel sources the current):** channel output → resistor → LED anode; LED cathode →
  GND. Lit = output HIGH. This is chosen so the lights are **dark without any setup**: per the NXP PCA9685
  datasheet (Rev. 4, 2015, MODE2 and section 7.4), the outputs are LOW at power-on reset (MODE2 defaults
  INVRT = 0, OUTDRV = 1 totem pole, OUTNE = 00, and every channel starts "full OFF"), and with OE high and
  OUTNE = 00 every output is LOW too. The other way round (LED from the supply into the channel, which the
  datasheet shows for direct LEDs) would light every block light at power-up and whenever the Mega is lost,
  so it is not used. Checked with the Mega Firmware session.
- **Current:** a totem-pole output sources up to 10 mA at 5 V; these use about 4 mA. The current comes from
  the board's own supply pin (VDD, "VCC" on most breakouts), which is fed from the separate 5 V supply for
  the LED driver boards and servos (owner, 2026-12-12; `psu_acc`), not from the Mega. `psu_acc`'s ground must be
  tied to the Mega's GND through the ground wire of the I2C/OE cable, or I2C and OE have no reference. With
  `psu_acc` on and the Mega off, the chip powers up with its outputs LOW: dark.
- **Resistor (white lights 2 and 3):** about 470 Ω for a white LED on 5 V (about 3.8 mA; pick on the bench so the three lights look
  alike). Some breakouts (Adafruit's, for one) already have 220 Ω in series on every output: on those, add
  about 270 Ω. Which breakout KITT will buy is not recorded yet: check it before choosing the resistor.
- **Dark when the Mega is lost.** A PCA9685 keeps showing its last pattern for as long as it has power, even
  when the Mega resets or dies. A stale "steady" would claim an occupancy nobody is watching. So `kitt_mega`
  holds OE low only while it runs, and OE has a pull-up **at the board, to the board's own VDD**: a reset, the
  bootloader, an unpowered or unplugged Mega, or a loose OE wire all leave OE high and every output off. The block
  lights' OE has **its own Mega pin, D4** (Pin Map's hut-0 map; D4 is free once the temperature bar moves off
  D2–D13 to its own board, which comes with the same owner approval). The other boards have their own OE pins
  too (turnout stop lights A13, temperature bar D5, servos D46), as the Mega Firmware session preferred. The
  pull-up's value comes from the chosen breakout's schematic, so that it beats any OE pull-down the breakout
  has.
- **Blinking stays in `kitt_mega`** (except light 5's own flasher). It switches channels fully on or off for
  the steady, fast blink and wink patterns and light 4, and runs the 5 s watchdog, exactly as with direct pins. MODE2 stays at its defaults (totem pole,
  not inverted, OUTNE = 00). The Mega Firmware session's plan: an I2C timeout so a stuck bus never stalls the
  sketch (which would make `mega_feed` reset the Mega), only changed channels written, and a failed write
  reported as `FAULT lights 0x46 <reason>` (never `ERR`, which KITT LINK reads as an RFID error).
- **Mega budget:** only I2C and OE are used, so no Mega output current and no Mega pins beyond those.
- **Supplies in Cirkitt's model** (Cirkitt PR 98): the board's VDD and the LEDs run off `psu_acc` ("5 V driver and servo supply");
  the Mega's own supply is `psu_mega` (planned, input to confirm). Light 1 runs off `psu_mega`. The model keeps
  the Mega on USB power until the swap is recorded as done.

### Fallback: direct Mega pins

Only if the owner does not confirm the PCA9685. Light 5 needs the board (or another circuit that powers the
flashing LEDs when the Mega lets go), so this fallback covers lights 2, 3 and 4 only. Each pin → resistor → LED anode, cathode → Mega GND. Pins
agreed with the Pin Map session (light 2 / light 3):

| Block | Light 2 | Light 3 |
|---|---|---|
| B1 west curve | A0 | A1 |
| B2 east curve | A2 | A3 |
| B3 north main | A4 | A5 |
| B4 north bypass | A6 | A7 |
| B5 south main | D22 | D23 |
| B6 south bypass | D30 | D49 |

In Arduino numbers: 54–61, 22, 23, 30, 49. They stay off the temperature bar (D2–D13), I2C (D20, D21), the
last PWM pins D44–D46 (kept for the elevator motor), A13 (the turnout stop lights' OE line), A14 (proposed for
the control enclosure's fans), A15, EPICAC's SPI hold (D50–D53) and every proposed detector, IR, fridge, lift
and elevator pin. Pin Map's warning: direct pins leave only about 6 Mega pins spare for the lift, elevator and
fridge actuators.

**Current: close to the Mega's limit (flagged by Cirkitt for the owner).** The ATmega2560 allows 200 mA per
VCC/GND pin. The temperature bar and the lamp already draw up to about 133 mA, because the bar's kit resistors
are not known and may be as low as 220 Ω. Twelve more white LEDs at 470 Ω add about 12 × (5 − 3)/470 ≈ 50 mA
(the kit's forward voltage is not known; 3 V assumed), about 185 mA in all. At 1 kΩ they add about 25 mA,
about 160 mA in all. So the fallback uses **1 kΩ** on these pins (about 2 mA, dimmer), never less, and the
three lights' brightness is matched on the bench. The PCA9685 plan avoids this: its LEDs draw nothing from
the Mega.

## The fixture

`hardware/3d/block-lights/` (OpenSCAD): a base plate screwed to the table, a hollow post for the wires and a
head with five LED holes in a horizontal row (three white, a gap, two red), numbered 1–5, with the block label
on top. The LED diameter
(5 mm assumed) must be checked against the owner's kit before printing. See its README.

## Not done yet

- The owner's confirmation of the PCA9685 for the block lights; the address and the OE pin with the Pin Map
  session; which breakout to buy. Then inventory rows (one per LED, `assigned = "proposed"`) and the wiring in
  Cirkitt (`test-track.toml`, after Cirkitt PR 96 places the Mega and the BD20).
- `kitt_mega` support and the `mega_feed` hook (Mega Firmware session). Flashing needs the owner's yes in
  the flashing session.
- The Mega supply's model and voltage (owner), then R1 for light 1.
- LED kit details (Amazon B073QMYKDM): diameter, forward voltage, rated current; whether it has red LEDs.
- Six red self-flashing LEDs for light 5 (to buy unless the kit has them), with their datasheet: their current
  decides between three per channel and a transistor on ch 14 / ch 15.
- Inventory rows (after the owner's yes on the hut-0 map): a new board item at 0x46; one item per LED, each a
  `pwm-channel` row with `driver` = that board item; LEDs sharing a channel (ch 12–15) say `shared = true`
  (Pin Map PR 110); a confirm question for the flashing LED model; a note that ch 14–15 are sunk and the rest
  sourced.
