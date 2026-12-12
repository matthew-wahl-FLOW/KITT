# Pi temperature LED bar

A line of LEDs on the Arduino Mega that shows how hot the Raspberry Pi is. More LEDs light as the Pi gets
hotter, coolest colour first, and the top one blinks when it is very very hot.

## Owner decisions (2026-12-11)

- **Placement: on the Mega**, per the standing rule "ONLY ONE MEGA FOR NOW. ALL SENSOR AND LIGHT STUFF MUST
  LIVE ON MEGA". The Pi reads its own temperature; `mega_feed` (the Mega's only port owner) sends the bar
  level; `kitt_mega` version 2 lights the LEDs.
- **LEDs, in order along the line:** 2 blue, 2 green, 3 yellow, 3 red (10).
- **Thresholds:** as below, tied to the Pi 5's own fan steps (50, 60, 67.5, 75 °C) and throttle points
  (it slows itself at 80 °C and throttles hard at 85 °C).
- **When the Pi goes quiet** (no bar update for 5 s), and at power-up: all off, LED 1 slow-blinking
  ("unknown"), never a stale temperature.

| LED | colour | lights at |
|---|---|---|
| 1 | blue | always, while the bar is running (shows it's alive) |
| 2 | blue | 45 °C |
| 3 | green | 50 °C (fan starts) |
| 4 | green | 55 °C |
| 5 | yellow | 60 °C (fan medium) |
| 6 | yellow | 65 °C |
| 7 | yellow | 70 °C |
| 8 | red | 75 °C (fan full) |
| 9 | red | 78 °C |
| 10 | red | 80 °C (Pi starts slowing itself) |
| 10 blinks | red | 85 °C and above (Pi throttles hard) |

An LED goes dark again only 1 °C below its value (hysteresis), so the bar doesn't flicker at a boundary.

## Where things live

- **Data file:** `kitt/pi_temp_bar.toml`. One `[[band]]` per colour; the number of LEDs of a colour is the
  length of its `on_at_c` list. Change counts and thresholds here; no firmware change is needed while the
  total stays within the firmware's bar pins (12 reserved).
- **Logic:** `services/pi_services/pi_temp_bar.py`. Reads `/sys/class/thermal/thermal_zone0/temp`, works out
  the level, and encodes it as one letter. It never opens a port. Check it any time:

  ```bash
  python3 -m services.pi_services.pi_temp_bar
  python3 -m services.pi_services.pi_temp_bar --table
  python3 -m services.pi_services.pi_temp_bar --temp 86
  ```

- **What mega_feed calls:** `source = pi_temp_bar.BarSource()` once, then
  `source.next_letter(pi_temp_bar.parse_bar_pins(ready_line))` for each letter. It never raises. It returns None
  only when the firmware has no bar, and `z` (unknown) when the data file, the pin count or the temperature is
  wrong; `source.problem` says why. An edited data file is picked up without a restart.
- **Sending:** `mega_feed` (on top of PR 64 / PR 83), about once a second, right after a line arrives from the
  Mega (never on a free-running timer), with the same holds as the lamp letters:
  nothing before the Mega's READY line, nothing while it recovers a stuck bootloader, and only to firmware
  whose READY line lists bar pins.
- **Firmware:** `firmware/arduino/kitt_mega`, version 2. Every kitt_mega 1 line stays the same, so the
  current KITT-LINK Stable keeps working with it.

## Mega protocol (kitt_mega 2)

One byte per command, lowercase so it never collides with the lamp letters `G B R F Y O` or `?`:

| Pi → Mega | meaning |
|---|---|
| `a` … `m` | 0 … 12 LEDs lit, steady (`a` = none, `g` = 6, `k` = 10) |
| `n` … `y` | 1 … 12 LEDs lit, the top lit LED blinking (`w` = 10, top blinking) |
| `z` | unknown (the Pi can't read its temperature): all off, LED 1 slow-blinking |

Blink rates: the top lit LED blinks 0.5 s on / 0.5 s off (like the lamp); unknown blinks LED 1 slowly, 1 s on / 1 s off.

| Mega → Pi | meaning |
|---|---|
| `OK bar <n>` / `OK bar <n> blink` / `OK bar unknown` | reply to a bar letter |
| `WATCHDOG bar` | 5 s with no bar letter: the bar shows unknown |
| `READY kitt_mega 2 … bar <pins>` | the bar's pins, LED 1 first |

## Pins and current

Pins are in the device inventory (`hardware/wiring/inventory.toml`, items `pi_temp_led_1` … `pi_temp_led_12`,
PR 85), stage planned:

| LED | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 (spare) | 12 (spare) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| colour | blue | blue | green | green | yellow | yellow | yellow | red | red | red (blinks) | – | – |
| Mega pin | D2 | D3 | D4 | D5 | D6 | D7 | D8 | D9 | D10 | D11 | D12 | D13 |

D2 and D3 were the last free interrupt pins and the bar takes 12 of the 15 free PWM pins; nothing planned needs
them. D13 also drives the Mega's on-board "L" LED, which only matters if LED 12 is ever fitted.

**The LEDs:** the owner's own kit (Amazon ASIN B073QMYKDM), which comes with resistors (owner, 2026-12-11:
"we have resistors"). The resistor value isn't recorded yet.

Each LED: Mega pin → resistor → LED → GND. **Any resistor from 220 Ω up is safe**; under 220 Ω (for example
100 or 150 Ω) is not, because a red LED would draw more than the 20 mA a Mega pin should give.

| resistor | blue (≈3.1 V) | green | yellow (≈2.1 V) | red (≈2.0 V) | all 10 lit | with the lamp |
|---|---|---|---|---|---|---|
| 220 Ω | ≈ 8.6 mA | 8.6–13 mA | ≈ 13 mA | ≈ 13.6 mA | ≈ 120 mA | ≈ 133 mA |
| 330 Ω | ≈ 5.8 mA | 5.8–9 mA | ≈ 8.8 mA | ≈ 9.1 mA | ≈ 80 mA | ≈ 93 mA |
| 470 Ω | ≈ 4.0 mA | 4–6 mA | ≈ 6.2 mA | ≈ 6.4 mA | ≈ 56 mA | ≈ 69 mA |

Even at 220 Ω: every pin stays under 20 mA, each port group stays under 100 mA (D6–D9 on port H carry
the most, ≈ 50 mA), the chip stays under its 200 mA total, and the Mega with the RFID reader stays well
within what the Pi's USB ports supply (this Pi detects a 5 A supply, `usb_max_current_enable=1`, so 1.6 A shared). Higher values only make the bar dimmer. Blue often looks brighter
than red at the same resistor; a larger resistor on the blue LEDs evens that out.

## Not done yet

- **kitt_mega 2, the mega_feed hook and KITT LINK's decoding of the bar letters are in PR 109** (Mega Firmware &
  Power Lamp session), which merges after this PR. `mega_feed --no-bar` turns the bar off.
- Wiring and flashing: both need the owner's yes, in the session that does them. Not done.
- The LED size (3 mm or 5 mm) and resistor value of the owner's kit aren't recorded yet; the Central Control
  Enclosure session needs the size for the holes.
- A temperature readout in KITT LINK beyond the decoded Mega lines (view only): not started.
