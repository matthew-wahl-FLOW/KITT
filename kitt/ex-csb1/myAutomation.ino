// Minimal production EX-RAIL skeleton for EX-CSB1.
// Keep this file deterministic: no dynamic memory, no networking, no Pi/JMRI logic.
// EX-RAIL macros compile into static tables; edit IDs to match your layout plan.
// The IDs below align with the KITT layout scaffold (main loop, staging siding, delivery spur).

// ---- Track Sections (Blocks) -------------------------------------------------
// Blocks are logical reservations used by RESERVE/FREE to keep trains separated.
// Update IDs/descriptions to match your physical occupancy plan.

// These are logical blocks only; occupancy sensors are optional and configured elsewhere.
// There is intentionally no runtime sensor wiring here.
ALIAS(BLOCK_MAIN_LOOP, 1)
ALIAS(BLOCK_STAGING_SIDING, 2)
ALIAS(BLOCK_DELIVERY_SPUR, 3)

// ---- Sensors (Optional) -------------------------------------------------------
// Sensor IDs are VPINs. Update to match your wiring/JMRI table when used.
ALIAS(SENSOR_LOOP_EXIT, 40)
ALIAS(SENSOR_STAGING_EXIT, 41)
ALIAS(SENSOR_DELIVERY_EXIT, 42)

// ---- Turnouts ----------------------------------------------------------------
// Turnouts are declared so routes can set safe paths.
// First parameter is the EX-RAIL turnout ID; addr/subaddr are DCC accessory addresses.

TURNOUT(1, 100, 0, "Main loop to staging siding")
TURNOUT(2, 101, 0, "Staging siding to delivery spur")

// ---- Routes ------------------------------------------------------------------
// Routes are reusable, deterministic turnout alignments.

ROUTE(1, "Route: Main loop")
  // Main loop path: keep turnouts aligned to the loop.
  CLOSE(1)
  CLOSE(2)
DONE

ROUTE(2, "Route: Staging siding")
  // Staging path: diverge from the main loop, keep the spur closed.
  THROW(1)
  CLOSE(2)
DONE

ROUTE(3, "Route: Delivery spur")
  // Delivery path: diverge from the main loop and enter the spur.
  THROW(1)
  THROW(2)
DONE

// ---- Lap test: loco 6313 -----------------------------------------------------
// One lap of the main loop with lights and bell on, after three horn blasts.
// Started by ROUTE(101). The Pi lap scheduler (services/pi_services/lap_scheduler.py)
// asks the dispatcher to start route 101 at 08:00, 12:00 and 17:00. By hand, send
// </ START 101> on the CSB1 serial console (WiFi is off in myConfig.h, so
// Engine Driver / WiThrottle cannot reach it).
//
// The route takes the main-loop block with IFRESERVE, which never waits: if the
// block is already held (another automation, a lap still running, or a lap that
// was killed without </ FREE 1>), the start is dropped and the loco is not touched.
// A dropped lap is not retried. Sequence 201 frees the block when the lap ends.
//
// Start only route 101, never sequence 201 directly. Sequence 201 gets its loco
// from SENDLOCO, so a bare </ START 201> drives nothing, but its FREE would
// still release the main-loop block, and with no loco its MOMENTUM lines would
// change the default momentum for every loco.
//
// LAP_TIME_MS stands in for a real lap until train location can be sensed.
// When the RFID tags and NCE BD20 detectors work, replace DELAY(LAP_TIME_MS)
// with ATTIMEOUT(SENSOR_LOOP_EXIT, <a few laps in ms>) IFTIMEOUT ... ENDIF that
// stops the loco, so a missed sensor cannot leave the train circling. ATTIMEOUT
// ends at once if the loco starts on the sensor, so pass it first (AFTER).
// Changing either value means reflashing the CSB1.
#define LAP_TIME_MS 45000   // ms, plain integer literal only (DELAY does not parenthesize);
                            // max 3276700; 30000 and up is rounded down to 100 ms steps
#define LAP_SPEED 25        // EX-RAIL speed: 0 stop, 1 ESTOP, 2-127 = DCC steps 1-126

// Horn blasts (F2). 6313's Tsunami2 sounded only two of three blasts at 400 ms on / 300 ms off
// and again at 500 / 700 (2026-12-10), although the CSB1 sent all three on/off pairs each time:
// a blast that starts while the previous one's release sound is still playing merges into it.
// The gap must outlast that release. Plain integers only.
#define HORN_ON_MS 500      // each blast
#define HORN_GAP_MS 1500    // silence between blasts

// Momentum is applied by the command station (CommandStation-EX 5.5.1+), per loco, in ms per DCC
// speed step, stored in 7 ms units. The decoder's own momentum stays off (6313: CV3 = 0, CV4 = 0),
// so the command station always knows the real speed and nothing in the decoder can stretch a stop.
// - Emergency stop always skips the ramp: speed 1 / ESTOP, <!>, KILL ALL and the task's own end
//   (DONE e-stops its loco) are instant whatever is set here (DCC.cpp: momentum && tSpeed!=1).
// - Values live in RAM only. After a restart every loco has no momentum, so stops are abrupt.
// - Every sequence that moves a loco sets its own momentum first, with decel given explicitly:
//   MOMENTUM(accel) alone copies accel into decel.
// - A sequence resets its momentum only if it runs to the end. KILL ALL or an abort skips that, so
//   the Pi's supervised clear and stop steps also send <m 6313 0 0> (supervised_lap.MOMENTUM_RESET).
// - Delivery runs use MOMENTUM(ACCEL_MS, 0), so STOP takes effect with no ramp. Set it at
//   the start and again just before the stopping STOP, so a gentle value left by another run
//   cannot carry over.
// - MOMENTUM in a task with no loco sets the default for ALL locos. Use it only after SENDLOCO or
//   SETLOCO has given the task a loco.
// Keep each value under 1785 (255 x 7), or MOMENTUM is silently ignored.
#define ACCEL_MS 120        // gentle start: 0 to LAP_SPEED in about 2.5-3 s
#define LAP_DECEL_MS 56     // gentle stop on the test lap: about 1.6 s from LAP_SPEED; must finish
                            // inside the DELAY(2000) after STOP (and supervised_lap STOP_SETTLE_S)

ROUTE(101, "Lap test (6313)")
  IFRESERVE(BLOCK_MAIN_LOOP) // take the main loop only if free; never wait
    CLOSE(1)                 // align the main loop, same turnouts as ROUTE(1)
    CLOSE(2)
    SENDLOCO(6313, 201)      // start sequence 201 as a new task driving loco 6313
  ENDIF
DONE

// Function map for 6313: F0 lights, F1 bell, F2 horn (read from the decoder on
// 2026-12-09: Tsunami2 extended map CV 16.1.257/258 = 0, 298 = 1, 297 = 2).
// No SETLOCO here on purpose: the loco comes from SENDLOCO in ROUTE 101.
SEQUENCE(201)
  // Lights (F0) and bell (F1) on
  FON(0)
  FON(1)
  DELAY(1500)

  // Horn (F2): three short blasts before moving
  FON(2)
  DELAY(HORN_ON_MS)
  FOFF(2)
  DELAY(HORN_GAP_MS)
  FON(2)
  DELAY(HORN_ON_MS)
  FOFF(2)
  DELAY(HORN_GAP_MS)
  FON(2)
  DELAY(HORN_ON_MS)
  FOFF(2)
  DELAY(1000)

  // One lap, bell and lights still on. Gentle start and gentle stop on the test lap.
  MOMENTUM(ACCEL_MS, LAP_DECEL_MS)
  FWD(LAP_SPEED)
  DELAY(LAP_TIME_MS)
  STOP
  DELAY(2000)              // let the loco come to rest before the bell stops
  MOMENTUM(ACCEL_MS, 0)    // back to abrupt stops (runs only if the lap is not killed first)

  // Horn (F2): three short blasts at the end of the lap, with the loco stopped
  FON(2)
  DELAY(HORN_ON_MS)
  FOFF(2)
  DELAY(HORN_GAP_MS)
  FON(2)
  DELAY(HORN_ON_MS)
  FOFF(2)
  DELAY(HORN_GAP_MS)
  FON(2)
  DELAY(HORN_ON_MS)
  FOFF(2)

  // Leave the loco in a known state
  FOFF(1)                  // bell off
  FOFF(0)                  // lights off
  FREE(BLOCK_MAIN_LOOP)     // taken by IFRESERVE in ROUTE 101
DONE

// ---- Automation --------------------------------------------------------------
// Automations should only coordinate safe movement on the command station.
// They must not depend on Pi services or network messages.

AUTOMATION(10, "Interlock: main loop")
  // Reserve the main loop before setting the loop route.
  RESERVE(BLOCK_MAIN_LOOP)
  CLOSE(1)                 // main loop path, same turnouts as ROUTE(1)
  CLOSE(2)
  // Release only after the train clears the loop exit.
  AFTER(SENSOR_LOOP_EXIT)
  FREE(BLOCK_MAIN_LOOP)
DONE

AUTOMATION(20, "Interlock: staging siding")
  // Reserve the shared loop plus the staging block before entry.
  RESERVE(BLOCK_MAIN_LOOP)
  RESERVE(BLOCK_STAGING_SIDING)
  THROW(1)                 // staging path, same turnouts as ROUTE(2)
  CLOSE(2)
  AFTER(SENSOR_STAGING_EXIT)
  FREE(BLOCK_STAGING_SIDING)
  FREE(BLOCK_MAIN_LOOP)
DONE

AUTOMATION(30, "Interlock: delivery spur")
  // Reserve the shared loop plus the delivery block before entry.
  RESERVE(BLOCK_MAIN_LOOP)
  RESERVE(BLOCK_DELIVERY_SPUR)
  THROW(1)                 // delivery path, same turnouts as ROUTE(3)
  THROW(2)
  AFTER(SENSOR_DELIVERY_EXIT)
  FREE(BLOCK_DELIVERY_SPUR)
  FREE(BLOCK_MAIN_LOOP)
DONE

// ---- Startup Safety ----------------------------------------------------------
// Startup keeps the track safe and predictable. Leave power off until manually enabled.

AUTOSTART
// POWEROFF
DONE
