# Fridge (COLD-01): research notes

Started 2026-12-12. **Research only. Nothing here is a decision, and everything is pending the
elevator handover** (STLs, logic and components, from the owner; Ron's process routes the question). The owner's words:
"don't start doing too much until you know about how the elevator works".

The fridge holds the cans, keeps them cold, says how many are left, and hands one can at a time to
the Beer Elevator. Orders already ask it for stock (`services/pi_services/beer_orders.py`, the
owner's "fridge-aware orders", 2026-12-11).

## 1. What already exists

| Where | What | Status |
|---|---|---|
| `firmware/fridge_controller/fridge_controller.ino` | ESP32 MicroPython draft: servo, door and dispense sensors, Peltier and fan relays, simulated temp/RH, dew-point fan cut-off, target 3 °C ±1 °C | Placeholder; never built. A suggestion only. |
| `hardware/wiring/inventory.toml` | `fridge_door` (Mega D47), `fridge_dispense` (D48), `fridge_stock` (type ?), `fridge_temp` (1 analog, type ?), `fridge_servo`, `fridge_relays` | All `planned`, pins `proposed` |
| `hardware/wiring/kitt-system.toml` | `fridge` box, Mega link "pins: ?" | Placeholder |
| `beer_orders.py` | `Fridge(commissioned, stock)`. Until commissioned: "fridge level unknown", no stock limit. No reading: "fridge level unknown: no reading from the fridge sensors". | Built, waiting for a stock source |

The `loadcell` item (HX711 on D42/D43) is the load cell for **beer on the car**, not fridge stock.

What the order queue needs from the fridge: one whole number, `stock`, or "no reading". Following the
occupancy rule "never guess", a stock count should say where it came from (sensor, logic such as
dispense counts, or both). When the sources disagree, report "no reading", not a best guess.

## 2. What the fridge needs

1. **Temperature and humidity**: inside air temperature, RH and dew point. This keeps the cans cold
   and stops condensation (wet cans, wet electronics, wet track). It may also need a hot-side
   temperature on the Peltier heatsink, if there is a Peltier.
2. **Inventory level**: cans in stock, so orders can check stock.
3. **Dispenser**: releases exactly one can into the elevator's pickup point, then confirms it left
   (dispense sensor). The mechanism depends entirely on how the elevator takes a can.
4. **Door**: knows when the door is open, so it doesn't dispense or count then, and so it can tell a restock happened.
5. **Cooling**: Peltier and fan (the draft), or a bought mini fridge. Not chosen.

## 3. Temperature / humidity candidates

Typical figures from the makers' datasheets; check the current datasheet before buying.

| Sensor | Measures | Interface, address | Supply | Accuracy (typ.) | Notes |
|---|---|---|---|---|---|
| **SHT31-D** (Sensirion) | T, RH | I2C, **0x44** or 0x45 | 2.4–5.5 V | ±0.3 °C, ±2 %RH | Built-in heater to dry it after condensation. Common 5 V-safe breakouts. |
| **SHT40 / SHT45** | T, RH | I2C, **0x44** | 1.08–3.6 V (breakout shifts to 5 V) | SHT40 ±0.2 °C, ±1.8 %RH; SHT45 ±0.1 °C, ±1 %RH | Newer SHT31 successor, heater too. |
| **BME280** (Bosch) | T, RH, pressure | I2C 0x76/0x77, or SPI | 1.71–3.6 V (breakout shifts) | ±1 °C (0–65 °C), ±3 %RH | Pressure isn't needed. Self-heats a little if read fast. |
| **DHT22 / AM2302** | T, RH | Own 1-wire protocol, 1 digital pin, no address | 3.3–6 V | ±0.5 °C, ±2 %RH (±5 max) | One reading every 2 s at most. Timing-critical reads block the Mega briefly. Known to drift or fail after condensation. |
| **DS18B20** (probe) | T only | Dallas 1-Wire, 1 pin, many on one wire | 3.0–5.5 V | ±0.5 °C (−10 to +85 °C) | Waterproof probes. Good for a second point: a can, or the Peltier hot side. Longer cables are fine. |

Observations:
- **I2C addresses on the Mega bus** (D20/D21, planned): 0x40/0x41 are the PCA9685s the inventory lists
  for lights (tagged `PWM-L-01` and `PWM-L-02`, D-210). Earlier text called them signal boards; PRs #121
  and #129 put the turnout signal boards at 0x48 to 0x4B, and both are held for the owner, so **the
  address plan is open**. EPICAC's PCA9685s moved to **0x58–0x5B** (PR 102, 2026-12-12). So SHT3x/SHT4x at 0x44/0x45 is free,
  and so is BME280 at 0x76/0x77. Whatever the fridge uses gets noted in `inventory.toml`.
- **Cable length.** I2C is meant for short runs inside one box (about 1 m or less without help). If
  the fridge is far from the Mega, it needs an I2C extender (e.g. PCA9615 differential) or a
  long-cable sensor (DHT22, DS18B20), or a small controller at the fridge.
- Fridge air sits near the dew point. A sensor with a heater (SHT3x/SHT4x) recovers after condensation;
  a DHT22 often doesn't.

## 4. Inventory candidates

How the cans sit (upright or lying, one column or a rack) and where the elevator takes one decide
this. All three options below work for a gravity column; only some suit other layouts.

| Option | How it counts | Interface, pins | Accuracy | Weak points |
|---|---|---|---|---|
| **Load cell + HX711** | Total weight minus tare, divided by one can's weight | HX711: 2 digital pins (DOUT, PD_SCK), 24-bit, 10 or 80 samples/s, 2.6–5.5 V. A second HX711 on the Mega besides the car's (D42/D43). | Easily ±1 can if the can's weight is measured. A 355 mL can is roughly 370 g full; weigh the owner's can. | Zero drifts with cold and time (creep), so it needs re-tare, ideally with the door shut and empty. Condensation adds weight. Works for any layout. |
| **IR beam-break per slot / level** | One beam per can position: blocked = can there | 1 digital pin each (open-collector, pull-up), 3.3–5.5 V. Many slots need an I/O expander (e.g. MCP23017, I2C 0x20–0x27). | Exact per position, no calibration | Pins scale with capacity. Fogged lenses read "blocked". In a column, beams at chosen heights give "at least N". |
| **ToF distance** (VL53L0X / VL53L1X / VL53L4CD) | Distance to the top of a column ÷ one can's height or diameter | I2C, fixed **0x29** (several need XSHUT pins to readdress), 2.6–3.5 V (breakouts shift). | A few mm at short range; a 355 mL can is about 66 mm across and 122 mm tall, so one can is easy to resolve. Measure the owner's can. | Only for a single column or a ramp. A fogged cover window gives wrong distances. |
| **Counting only** (restock entry minus dispense sensor) | Logic, not a sensor | Uses the dispense sensor | Exact while nothing is added or removed by hand | Never knows about hand-taken cans. On its own it would be a guess, so only as a cross-check. |

A sensor count plus a logic count (restock entry minus dispensed) that agree is the strongest; when they
disagree, show "no reading" and ask an admin. This follows the occupancy rule.

## 5. Dispenser, door, cooling (notes only)

- **Dispenser**: escapement gate on a gravity rack (one servo, two fingers), rotary drum, or pusher.
  The choice waits on the elevator: pickup height, can orientation, who moves the can across the gap,
  and the handshake (elevator ready → dispense → can present → elevator takes it → fridge confirms clear).
- **Dispense sensor**: an IR beam-break at the exit (one pin, D48 proposed).
- **Door**: a reed switch and magnet (one pin, pull-up, D47 proposed). It works through a plastic wall.
- **Cooling, Peltier** (e.g. TEC1-12706 class, 12 V, up to about 6 A): small boxes usually reach only
  10–20 °C below room temperature. It needs heatsinks and fans on both sides, a MOSFET or relay, a 12 V supply sized for it,
  a hot-side over-temperature cut-off, and a place for condensate to go. Smooth PWM is kinder to the module than
  on/off cycling.
- **Cooling, bought mini fridge** (thermoelectric or compressor): KITT adds sensors and the dispenser only.
  Fewer parts to design, but the fridge's own thermostat stays in charge.
- **Board**: the draft is an ESP32. The earlier rule put all sensors and lights on the Mega (inventory
  notes); D-203 approves separate microcontrollers, so an ESP32 is no longer against a rule. Which board
  the fridge gets is open (owner; the section 7 questions are unanswered). A non-Mega board takes a
  `NODE-` tag (D-225). Cooling outputs (relay or MOSFET) have no board chosen, like the other actuators. The
  dispenser servo was planned as a Maestro channel. The Maestro is allowed again as a controller type
  (D-218, superseding M-03), so that stays a valid option; the choice is left open (a PCA9685 servo
  board, `PWM-S-`, D-210, is the other).
  - Mega pins are tight. Ask the inventory session (Hardware Architecture & Pin Map) before taking new ones.
  - Power: USB still powers the Mega (owner: "dont change that until you are told"). That USB link came
    from the Pi, which was destroyed in the 2026-12-15 fault (D-206); whether the replacement link gets
    a USB isolator is open (Q-011). A separate power
    supply for each Arduino is pending the owner's go-ahead. If that comes and the fridge gets its own
    board, add a `psu_<board>` item next to it (like `psu_mega`, PR 104).
  - If an SHT3x/SHT4x is chosen, add `i2c = ["0x44"]` to `fridge_temp` (0x44/0x45 are held for it);
    the inventory checker flags clashes.

## 6. "Beer being ordered" light row (from EPICAC, PR 102)

The owner wants a blue order-light row on the fridge that matches EPICAC's. EPICAC's shared part
(docs/epicac.md 7.3, a proposal that goes to the owner through Ron's process) is:

- `services/pi_services/beer_signal.py` reads `beer_queue.json` (read only) and works out one state.
  Letters: u (unknown, off), a (attention, double pulse), d (delivering, fast breath 2 s),
  q (queued, slow breath 5 s), i (idle, off), n (new order, 3 s sweep). `row_brightness()` gives the
  brightness curves, so every row looks the same.
- A receiver that hears nothing for 5 s turns off, so it never shows a stale "active".
- The carrier depends on the fridge's controller, which isn't chosen (section 5):
  - a USB-serial board takes a `B<letter>` line;
  - the shared Mega needs a 0x80+ byte, because the letters clash with the Pi temp bar;
  - an ESP32 takes the retained MQTT topic `kitt/order/signal` (proposed).

The fridge decides the row's LED count, where it sits and any fridge-only touch (e.g. brightest while
dispensing). That waits for the fridge's shape and controller. A row needs pins or a driver: on
the shared Mega that's either PWM pins or its own PCA9685 on I2C, tagged `PWM-L-nn` (D-210). That
PCA9685 needs an address outside 0x40–0x41 (lights; the plan is open, see section 3), 0x58–0x5B (EPICAC) and the temperature sensor's address (e.g. 0x44/0x45),
noted in `inventory.toml` (section 3).

## 7. Questions for the owner

Short ones now; the rest wait for the elevator handover.

1. Is the fridge a **bought mini fridge** or **built from scratch**? If bought, please send the model or a photo.
2. **How many cans** should it hold at most?
3. Which can: **355 mL** standard or **473 mL** tall? A photo or a measurement of the real can, please.
4. Where does the fridge sit relative to the Mega? Roughly how long is the cable run?
5. Target temperature: is the draft's **3 °C** right?
6. Restock: should KITT trust the stock sensor alone, or should an admin also confirm "restocked N" in KITT LINK?

After the elevator handover: can orientation, pickup point and handshake, and which dispenser.
After the fridge's shape is known: the order-light row's count and placement.
