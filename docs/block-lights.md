# Block occupancy lights (three per block)

**Status 2026-12-12: designed; the owner approved the meanings, colours and mount. Nothing is wired,
printed or flashed yet.** The Mega line is agreed with the Mega Firmware session. Still with the owner: direct
Mega pins or a PCA9685 driver board (Pin Map's question), and the model and voltage of the Mega's own supply.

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

## The three lights

Each block gets one trackside fixture with three white LEDs in a row. Left to right, seen from the aisle,
with the numbers engraved under them:

| # | Light | Lit when | Driven by | Works with the Pi off? |
|---|---|---|---|---|
| 1 | current draw | the block's BD20 senses current | the BD20's own lamp driver (no software) | yes: it runs off the Mega's own supply |
| 2 | sensor | the Pi/Arduino detection says occupied | a `kitt_mega` pin, from `block_lights.py` | no: winks unknown within 5 s |
| 3 | logic | KITT's train/route logic puts a train there | a `kitt_mega` pin, from `block_lights.py` | no: winks unknown within 5 s |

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

## How the Pi side works (nothing opens a port)

```
KITT LINK (view only) --writes--> services/data/occupancy_report.json (blocks, trains, approaching)
                                         |
                                  block_lights.py (reads it; data file kitt/layouts/oval-4x8/block_lights.toml)
                                         |
mega_feed (the Mega's one port owner) --"L" + 12 digits--> /dev/ttyACM0 --> kitt_mega --> 12 LEDs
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
  with no line (every light unknown, also at power-up). `READY` lists the pins in Arduino numbers
  (`lights 54,55,...`). `mega_feed` writes the whole line in one write, at most once a second, right after a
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

### Lights 2 and 3: Mega pins

Each pin → resistor → LED anode, cathode → Mega GND. **The owner has not yet chosen between direct Mega pins
and a PCA9685 board** (below). If direct, these are the pins agreed with the Pin Map session (light 2 / light 3;
D30 is being settled with the enclosure fans):

| Block | Light 2 | Light 3 |
|---|---|---|
| B1 west curve | A0 | A1 |
| B2 east curve | A2 | A3 |
| B3 north main | A4 | A5 |
| B4 north bypass | A6 | A7 |
| B5 south main | D22 | D23 |
| B6 south bypass | D30 | D49 |

In Arduino numbers (as `kitt_mega`'s READY line lists them): 54–61, 22, 23, 30, 49. They stay off the
temperature bar (D2–D13), I2C (D20, D21), the last PWM pins D44–D46 (kept for the elevator motor), A13 (offered
to the turnout stop lights), EPICAC's SPI hold (D50–D53) and every proposed detector, IR, fridge, lift and
elevator pin. Pin Map's warning: direct pins leave only about 6 Mega pins spare for the lift, elevator and
fridge actuators.

**Resistors: 470 Ω to 1 kΩ, never less than 470 Ω** (about 4 mA per white LED at 470 Ω, about 2 mA at
1 kΩ; pick on the bench so the three lights look alike). All 12 lit at 470 Ω add about 47 mA. With the
temperature bar and the lamp, that is under 120 mA, inside the ATmega2560's 200 mA chip limit and its
port-group limits. 220 Ω is not allowed on these pins: with the temperature bar also at 220 Ω the total passes
200 mA.

**PCA9685 instead (Pin Map's recommendation, owner to decide):** one board at I2C 0x40 (`pca9685_led1`,
drafted in `block_signals.toml`) drives all 12 lights from the already reserved D20/D21, takes the LED
current off the Mega's chip budget, and scales to more blocks. Its LED supply (V+) would come from the
separate 5 V supply for the LED driver boards and servos (owner, 2026-12-12). It has to be bought. The Pi side is the same
either way: only `kitt_mega`'s READY line and output code change.

## The fixture

`hardware/3d/block-lights/` (OpenSCAD): a base plate screwed to the table, a hollow post for the wires and a
head with three LED holes in a horizontal row, numbered 1 2 3, with the block label on top. The LED diameter
(5 mm assumed) must be checked against the owner's kit before printing. See its README.

## Not done yet

- The owner's choice: direct Mega pins or a PCA9685. Then inventory rows (one per LED, `assigned = "proposed"`)
  and the wiring in Cirkitt (`test-track.toml`, after Cirkitt PR 96 places the Mega and the BD20).
- `kitt_mega` support and the `mega_feed` hook (Mega Firmware session). Flashing needs the owner's yes in
  the flashing session.
- The Mega supply's model and voltage (owner), then R1 for light 1.
- D30 (B6 light 2) is also proposed for the enclosure fans; Pin Map is settling it (direct pins only).
- LED kit details (Amazon B073QMYKDM): diameter, forward voltage, rated current.
