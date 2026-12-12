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

- **Sending:** `mega_feed` (on top of PR 64 / PR 83), once a second, with the same holds as the lamp letters:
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

Each LED: Mega pin → 470 Ω → LED → GND. At 5 V that is about 4 mA (blue) to 6.4 mA (red) per LED; all 10
lit is about 56 mA, plus about 13 mA for the track-power lamp. That is well under 20 mA per pin, the
ATmega2560's per-port-group limits and its 200 mA total, and a small load on the Pi's USB port.

## Not done yet

- kitt_mega 2 and the mega_feed hook (coordinated with the Mega Firmware & Power Lamp session).
- Wiring and flashing: both need the owner's yes, in the session that does them.
- Showing the temperature and bar in KITT LINK (view only).
