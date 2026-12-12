// KITT central control enclosure: shared parameters.
// All sizes in millimetres. Change a number here and every part follows.
//
// Rule for this file: a size is either SOURCED (a datasheet or an owner measurement, cited on
// the same line) or it is a SPACE ALLOWANCE, named *_allow, meaning "room we leave", not "the size
// of the part". Allowances are replaced by real sizes when the owner sends them.

// ---- scale and the Columbia Brewery massing ------------------------------------------------
// The brewery plan (artifact GCxmpzYESxBdUNLs2HpSub, 2026-12-04) is 1:87, estimated from a photo.
// The owner wrote 1:86. OWNER TO CONFIRM which; 86 makes everything 1.2 % bigger.
scale_den = 87;
S = 1000 / scale_den;          // model mm per full-size metre

// Building in full-size metres (plan estimates, not measurements).
bld_w  = 35;  bld_d  = 25;  bld_h  = 20;   // main block
twr_w  = 10;  twr_d  = 10;  twr_h  = 25;   // tower, front-east corner
anx_w  =  8;  anx_d  = 15;  anx_h  = 10;   // annex, rear-east

W  = bld_w * S;   D  = bld_d * S;   H  = bld_h * S;     // 402.3 x 287.4 x 229.9
TW = twr_w * S;   TD = twr_d * S;   TH = twr_h * S;     // 114.9 x 114.9, top 287.4
AW = anx_w * S;   AD = anx_d * S;   AH = anx_h * S;     //  92.0 x 172.4 x 114.9
AY0 = D - AD;                                            // annex starts this far from the front

// ---- construction ---------------------------------------------------------------------------
wall      = 3.0;     // printed wall panels (3 perimeters at 0.4 mm + infill, or solid)
post      = 12;      // square corner / joint posts that the panels slot into
groove    = 3.4;     // panel slot width in the posts (panel 3.0 + 0.4 clearance)
floor_t   = 4;       // base plate
deck_t    = 4;       // electronics deck tiles
lid_t     = 3;       // removable roof lids
lid_lip   = 8;       // how far the lid's locating lip drops inside the walls
bed       = 220;     // printer bed (square); every part must fit inside bed - 2*margin
bed_margin = 5;

// Storeys. The enclosure splits at the deck: power storey below, electronics storey above.
// power_room_h is an ALLOWANCE until the power bar and supplies are measured: it has to clear the
// tallest wall-wart standing in the power bar plus its cord bend.
power_room_h_allow = 96;
deck_z   = floor_t + power_room_h_allow;        // underside of the deck tiles
deck_top = deck_z + deck_t;                     // boards sit on sleds on top of this

// Fixed rear roof strip that carries the cooling-tower module; the rest of the roof lifts off.
rear_strip_d = 78;

// ---- fasteners (the only non-printed parts) -------------------------------------------------
m3_clear  = 3.4;     // M3 clearance hole
m3_tap    = 2.8;     // M3 screwed straight into plastic (fine for parts that are rarely opened)
m3_nut_af = 5.5;     // M3 hex nut across flats, for printed nut pockets
m3_nut_h  = 2.4;
m25_tap   = 2.2;     // M2.5 into a printed standoff (Pi 5, Mega)
m2_tap    = 1.7;     // M2 into a printed standoff (CSB1)
sled_grid = 20;      // deck tiles carry M3 nut pockets on this grid, so any sled bolts anywhere

// ---- boards (SOURCED from official drawings; see README "Measurements" table) ---------------
// Raspberry Pi 5: 85 x 56 mm, 4 x Ø2.7 holes on 58 x 49 mm centres, left holes 3.5 mm from the
// left edge. Source: raspberry-pi-5-mechanical-drawing.pdf (RP-008347-DS-1), plan view.
// The drawing does not dimension the holes' offset from the long edges; 3.5 = (56 - 49) / 2 is
// arithmetic that assumes they are centred. CHECK against the official STEP (RP-010083-CA).
pi_l = 85;    pi_w = 56;
pi_hole_d = 2.7;
pi_holes = [[3.5, 3.5], [3.5 + 58, 3.5], [3.5, 3.5 + 49], [3.5 + 58, 3.5 + 49]];
pi_h_allow = 30;     // height NOT in the drawing (take it from the STEP); allowance with Active Cooler

// Arduino Mega 2560 Rev3: 101.6 x 53.34 mm. SIX holes, Ø3.2 drill, origin lower-left with USB-B and
// the barrel jack on the left short edge. Source: official CAD zip A000067-cad-files.zip,
// MEGA2560_Rev3e.brd. USB-B sticks out 6.3 mm past the left edge, the jack 1.8 mm (silkscreen).
mega_l = 101.6;  mega_w = 53.34;
mega_hole_d = 3.2;
mega_holes = [[13.97, 2.54], [15.24, 50.80], [66.04, 7.62], [66.04, 35.56], [90.17, 50.80], [96.52, 2.54]];
mega_usb_overhang = 6.3;
mega_stack_h_allow = 45;   // Mega + sensor shield + plugs: no maker drawing exists; owner to measure

// Mini Maestro 12: DROPPED from every design (owner 2026-12-12, memory no-maestro-pca9685-hut0). Servos
// and lights run from PCA9685 boards on the Mega's I2C (D20/D21); the test table is "hut 0". Which PCA9685
// breakout is not recorded yet, so its size is an ALLOWANCE (ask, never guess).
pca9685_allow = [65, 30, 15];       // servo board; owner/Datasheets to name the breakout
dcc_opto_allow = [40, 30, 15];      // DCC accessory-decoder optocoupler input for the Mega; board not chosen

// DCC-EX EX-CSB1 (Rev B): 65.9 x 52.9 mm, PCB 1.6 mm, 4 x Ø2.2 (M2) plated holes. Barrel jack and
// both track terminals on the left edge, USB-C on the right edge, booster-in on the top edge.
// Source: github.com/DCC-EX/EX-CSB1 KiCad + EdgeCuts gerber (2024-09-10). No height published.
// The EX-MotorShield8874 has the same 65.9 x 52.9 outline and stacks straight on top of the CSB1.
csb1_l = 65.9;  csb1_w = 52.9;
csb1_hole_d = 2.2;
csb1_holes = [[3.00, 50.00], [17.00, 7.00], [56.00, 46.50], [56.00, 28.00]];
csb1_stack_h_allow = 45;   // CSB1 + future MotorShield8874 stacked; read it off the shield STEP

// ---- things only the owner can measure (ALLOWANCES) ----------------------------------------
usb_hub_allow   = [110, 40, 25];     // each of 2 hubs; owner: model or L x W x H
power_bar_allow = [330, 60, 45];     // owner: L x W x H and which end the cord leaves
psu_brick_allow = [75, 50, 85];      // each supply standing in the bar; owner: models / sizes

// ---- status face: every status light on one removable panel in the tower's front ------------
// Owner 2026-12-12 (via Mom): the enclosure carries the Pi temperature bar and the track-power lamp
// as well as EPICAC, where someone at the table sees them at a glance. The face is a separate
// panel screwed on from inside the tower, so changing LEDs means reprinting only the face.
// LED size is NOT known (owner's kit, Amazon B073QMYKDM): led_d = 0 draws coloured dots and no
// holes. led_pitch 10 is EPICAC's proposal (5 mm LEDs on 10 mm); it changes with the LED size.
led_d      = 0;
led_pitch  = 10;
face_mx    = 4;                  // face panel inset from the tower's side edges
face_z0    = 112;                // bottom of the face (just above the deck, behind the intake row)
face_z1    = 278;                // top of the face (just under the tower cap)
// Pi temperature bar: 10 LEDs, LED 1 (coolest) at the bottom: 2 blue, 2 green, 3 yellow, 3 red.
// Mega D2..D11 in that order (D12, D13 spare). Pin map PR 85.
bar_colours = ["blue", "blue", "green", "green", "yellow", "yellow", "yellow", "red", "red", "red"];
bar_pitch   = 14;
// Track-power lamp: Mega D33 green, D32 red, D31 yellow (220 ohm each). Confirmed working.
lamp_colours = ["green", "red", "yellow"];
// EPICAC (PR 102 proposal): 8 x 8 activity grid plus a row of 8 blue beer-order lights.
epicac_cols = 8;
epicac_rows = 8;
epicac_blue = 8;

// ---- cooling-tower fans --------------------------------------------------------------------
// CJY brushless 12 V 0.12 A fan: 40 x 40 x 10 mm (owner 2026-12-12, to the Block Hut session; memory
// no-maestro-pca9685-hut0). Screw-hole pitch and hole diameter are NOT known yet: the two values below are
// PLACEHOLDERS until the owner measures them (question 3).
fan_size  = 40;
fan_thick = 10;
fan_hole_pitch_placeholder = 32;
fan_hole_d_placeholder     = 3.4;
