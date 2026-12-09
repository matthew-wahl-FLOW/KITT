// Candidate EX-RAIL definitions for the 4' x 8' oval (kitt/layouts/oval-4x8/README.md).
// NOT the flashed sketch: kitt/ex-csb1/myAutomation.ino is. This file defines blocks,
// turnouts and turnout-alignment routes only. It drives no loco, turns no power on and
// has no AUTOSTART. It also has no lap test (ROUTE 101 / SEQUENCE 201): flashing it as is
// would make the lap scheduler's lap_test target fail its sketch check.
//
// Turnouts are VIRTUAL_TURNOUT placeholders, so nothing moves until the real turnout
// hardware is known. Replace each with TURNOUT(id, addr, subaddr, "...") for DCC accessory
// decoders, SERVO_TURNOUT(...) or PIN_TURNOUT(...). Convention: CLOSE = main, THROW = bypass.

// ---- Blocks ------------------------------------------------------------------
// Six electrically separate sections. Each curve block includes the two turnouts at its
// ends. Each straight has a main and a bypass between its turnouts, both isolated with
// gaps in both rails at both ends (16 gaps in all).
ALIAS(BLOCK_WEST_CURVE, 1)      // B1: west curve, turnouts T1 and T4
ALIAS(BLOCK_EAST_CURVE, 2)      // B2: east curve, turnouts T2 and T3
ALIAS(BLOCK_NORTH_MAIN, 3)      // B3: north straight, main track between T1 and T2
ALIAS(BLOCK_NORTH_BYPASS, 4)    // B4: north straight, bypass between T1 and T2
ALIAS(BLOCK_SOUTH_MAIN, 5)      // B5: south straight, main track between T4 and T3
ALIAS(BLOCK_SOUTH_BYPASS, 6)    // B6: south straight, bypass between T4 and T3

// ---- Occupancy sensors -------------------------------------------------------
// TODO: one detector (for example NCE BD20) per block. Add SENSOR_ aliases here once the
// detector VPINs are wired. Until a block has a sensor the dispatcher refuses live moves
// through it (refused:no_occupancy_sensor).

// ---- Turnouts ----------------------------------------------------------------
ALIAS(T_NORTH_WEST, 1)
ALIAS(T_NORTH_EAST, 2)
ALIAS(T_SOUTH_EAST, 3)
ALIAS(T_SOUTH_WEST, 4)
VIRTUAL_TURNOUT(T_NORTH_WEST, "T1 north-west: main / north bypass")   // TODO: real turnout
VIRTUAL_TURNOUT(T_NORTH_EAST, "T2 north-east: main / north bypass")   // TODO: real turnout
VIRTUAL_TURNOUT(T_SOUTH_EAST, "T3 south-east: main / south bypass")   // TODO: real turnout
VIRTUAL_TURNOUT(T_SOUTH_WEST, "T4 south-west: main / south bypass")   // TODO: real turnout

// ---- Alignment routes --------------------------------------------------------
// Set both turnouts of one straight together, so a train never runs from the main into
// a bypass that the far turnout does not lead out of. These only move turnouts; they
// reserve no block and are not dispatch targets.
ROUTE(11, "North straight: main")
  CLOSE(T_NORTH_WEST)
  CLOSE(T_NORTH_EAST)
DONE

ROUTE(12, "North straight: bypass")
  THROW(T_NORTH_WEST)
  THROW(T_NORTH_EAST)
DONE

ROUTE(13, "South straight: main")
  CLOSE(T_SOUTH_WEST)
  CLOSE(T_SOUTH_EAST)
DONE

ROUTE(14, "South straight: bypass")
  THROW(T_SOUTH_WEST)
  THROW(T_SOUTH_EAST)
DONE
