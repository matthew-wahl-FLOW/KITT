# bd20_bench_test: NCE BD20 bench test with the Mega only

Checks an NCE BD20 block detector with no EX-CSB1, no track power and no rails. The Mega makes a
small square-wave current through a wire passed through the BD20's hole and reads the BD20's LOGIC
output.

**This sketch replaces `kitt_mega` while it is on the board.** Re-flash `firmware/arduino/kitt_mega`
when the test is done.

## Why not 5 V DC through the rails

The BD20 is a current transformer (`hardware/parts/nce-bd20.toml`, NCE BD20 manual rev 07/01/02). It
detects changing current only. On the layout that is the CSB1's DCC square wave. Steady DC from the
Mega's 5V pin, through the rails and a resistor, would leave a working BD20 reading CLEAR and look
like a failure. The sketch switches D22 and D23 in opposite directions at about 6 kHz instead, so the
current through the hole reverses like DCC does.

The rails are not needed: the BD20 only sees the wire through its hole. The detector's feeder can stay
off the layout for the test.

## Parts

- The Mega, on USB to a PC
- The BD20
- One resistor for the drive loop: 330 Ω recommended, 220 Ω minimum (below 220 Ω the Mega pins go well over 20 mA)
- A 1 kΩ resistor for the sensitivity check (step 4 below)
- Hook-up wire

## Wiring

| From | To |
|---|---|
| Mega D22 | resistor, then a wire passed through the BD20 hole, then Mega D23 |
| BD20 terminal 1 (GND) | Mega G |
| BD20 terminal 2 (LOGIC) | Mega D24 (same pin as block B1 in `kitt_mega`) |
| BD20 terminal 4 (V+) | Mega 5V (5 to 12 V allowed) and the long leg of the BD20 indicator LED |
| BD20 indicator LED short leg | 330 Ω to 1 kΩ resistor, then BD20 terminal 3 (lit while the BD20 detects current) |
| Mega D30 | 220 Ω, then an LED (long leg first), then Mega G: the drive light |

Each pass of the wire through the hole is one turn. The current through the hole is about 5 V divided
by the resistor: about 15 mA with 330 Ω, 18 to 20 mA with 220 Ω, 5 mA with 1 kΩ.

BD20 trip points from the manual: 8 mA with 1 turn, 4 mA with 2 turns, 2.5 mA with 3, 1.9 mA with 4,
1.5 mA with 5.

## Two-light test (no PC needed)

At power-up the sketch switches the current on for 3 s and off for 3 s, over and over. The drive
light on D30 is lit while current flows. The BD20 indicator LED (terminals 3 and 4) is lit while the BD20 sees current.

1. Upload `bd20_bench_test.ino` once. After that the Mega can run from any USB power source.
2. Wire as above with 330 Ω (220 Ω minimum) and one turn through the hole, then power the Mega.
3. Watch both lights for at least five cycles.

| What you see | Result |
|---|---|
| Both lights come on and go off together every cycle | Pass |
| Drive light cycles, BD20 indicator LED stays dark | Fail: the BD20 does not detect (check the wire is through the hole first) |
| BD20 indicator LED stays lit when the drive light is off | Fail: the BD20 output is stuck on |
| BD20 indicator LED lags the drive light by more than about a second | Note it and check with the serial test below |

## Serial test (with timings)

1. Open the Serial Monitor at 115200 baud. The auto cycle keeps running until a command stops it.
2. **Basic test:** 330 Ω, wire through the hole once. Type `t` and press Enter. It switches the current
   off, on for about 3 s, then off, and prints PASS or FAIL for each step. A working BD20 gives
   `RESULT: PASS`, and its LED lights during the on step.
3. **Hold test:** type `1`. The BD20 should show OCCUPIED and stay that way. Type `0`: CLEAR. The
   printed times show how quickly it trips and releases.
4. **Sensitivity check:** change to the 1 kΩ resistor (5 mA).
   - One turn: 5 mA is under the 8 mA trip point, so expect **CLEAR** with the current on.
   - Two turns (wire through the hole twice): the trip point drops to 4 mA, so expect **OCCUPIED**.

   If both match, the BD20's sensitivity is in line with the manual. The trip points are given for
   DCC, not this test waveform, so treat a result close to the line as a pass to confirm on the layout
   later, not a fault.
5. Re-flash `kitt_mega` when done.

## Reading the result

| Result | Likely meaning |
|---|---|
| All steps PASS | The BD20's sensing coil, detector circuit and LOGIC output work |
| Step 1 FAIL (OCCUPIED with no current) | LOGIC output shorted to GND, or a wiring fault on D24 |
| Step 2 FAIL (stays CLEAR) | Check the drive wire really passes through the hole and both ends are on D22 and D23. Try 3 turns. If it still stays CLEAR, the BD20's sensor or output is damaged |
| Step 4 FAIL (stays OCCUPIED after the current stops) | The BD20 output is stuck on |
| Trips at 1 turn on 1 kΩ | More sensitive than the manual; not a fault for KITT, but note it |

## Several detectors

The same drive wire can pass through several BD20 holes in a row. Give each BD20's LOGIC its own Mega
pin and add the pin to `kDetectorPins[]` at the top of the sketch (for example `{24, 25, 26}`). All
BD20s share G. The test reports each one separately.

## Not covered

This test does not check the BD20 at full DCC track voltage or with the booster's current through
the hole. Confirm each detector on the layout once the CSB1 is replaced: a loco or resistor wheelset on
the block gives OCCUPIED, and lifting it gives CLEAR (`firmware/arduino/kitt_mega/README.md`, bench
check 3).
