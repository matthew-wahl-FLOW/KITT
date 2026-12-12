// Three-fan "cooling tower" module for KITT's small structures.
// The owner, 2026-12-12: "make all the little structures have three [fans]". Three 12 V fans side by
// side, read as the cells of an industrial cooling tower, switched by the Arduino from a temperature
// sensor.
//
// This is a standalone module so the Central Control Enclosure, the block huts and any later
// structure can share it. Include it, set the fan parameters, call fan_tower().
//
// FAN SIZE IS NOT KNOWN YET. The owner's fan is a CJY brushless DC 12 V 0.12 A; its frame size and
// thickness have not been measured. FAN_SIZE / FAN_THK below are placeholders so the model renders.
// Don't print until they are measured (block-hut README, question Q6).
//
// Axes: x along the row of fans, y across, z up. Origin: the centre of the tower's footprint,
// on the bottom face. Units: mm.

FAN_SIZE = 40;      // PLACEHOLDER: frame width of one fan (square), to be measured
FAN_THK  = 10;      // PLACEHOLDER: frame thickness, to be measured
FAN_N    = 3;       // the owner's three fans

// Screw spacing for common square fan sizes (industry-standard patterns; check against the real fan).
function fan_hole_spacing(s) =
    s == 25 ? 20 : s == 30 ? 24 : s == 40 ? 32 : s == 50 ? 40 :
    s == 60 ? 50 : s == 70 ? 60 : s == 80 ? 71.5 : s * 0.8;

TW        = 2.0;    // tower wall and partition thickness
FAN_FIT   = 0.6;    // clearance added to the fan pocket (total, not per side)
DECK      = 2.0;    // top deck the fans screw up against
FLANGE    = 4.0;    // mounting flange width around the bottom
FLANGE_T  = 2.0;
FAN_SCREW_D = 3.4;  // clearance for the fan's own screws

function tower_cell_pitch(fs = FAN_SIZE) = fs + FAN_FIT + TW;
function tower_len(fs = FAN_SIZE, n = FAN_N) = n * tower_cell_pitch(fs) + TW;
function tower_wid(fs = FAN_SIZE) = fs + FAN_FIT + 2 * TW;
function tower_body_h(fs = FAN_SIZE, ft = FAN_THK) = ft + 0.4 + DECK;
function tower_stack_h(fs = FAN_SIZE) = 0.3 * fs;
// Bottom opening the structure's roof must leave clear (the tower's inside footprint).
function tower_opening(fs = FAN_SIZE, n = FAN_N) = [tower_len(fs, n) - 2 * TW, tower_wid(fs) - 2 * TW];
// Mounting screw positions, relative to the tower origin (for pilot holes in the roof).
function tower_mount_holes(fs = FAN_SIZE, n = FAN_N) =
    let(x = tower_len(fs, n) / 2 + FLANGE / 2, y = tower_wid(fs) / 2 + FLANGE / 2)
    [[-x, -y], [x, -y], [-x, y], [x, y]];

module fan_tower(fs = FAN_SIZE, ft = FAN_THK, n = FAN_N, grille = true, louvres = true) {
    L = tower_len(fs, n);
    W = tower_wid(fs);
    H = tower_body_h(fs, ft);
    P = tower_cell_pitch(fs);
    hs = fan_hole_spacing(fs);
    sh = tower_stack_h(fs);

    difference() {
        union() {
            // body (plenum with one cell per fan)
            translate([-L / 2, -W / 2, 0]) cube([L, W, H]);
            // bottom mounting flange
            translate([-L / 2 - FLANGE, -W / 2 - FLANGE, 0]) cube([L + 2 * FLANGE, W + 2 * FLANGE, FLANGE_T]);
            // fan stacks: short flared cylinders, one per cell
            for (i = [0 : n - 1]) translate([cell_x(i, n, P), 0, H])
                difference() {
                    cylinder(h = sh, d1 = fs - 1, d2 = fs + 3, $fn = 72);
                    translate([0, 0, -0.01]) cylinder(h = sh + 0.02, d1 = fs - 4, d2 = fs, $fn = 72);
                }
            // decorative horizontal louvres on the long faces
            if (louvres) for (side = [-1, 1]) for (z = [FLANGE_T + 1.5 : 2.2 : H - 1.5])
                translate([-L / 2 + 1, side > 0 ? W / 2 - 0.01 : -W / 2 - 0.8 + 0.01, z])
                    cube([L - 2, 0.8, 0.8]);
        }
        // fan pockets, open underneath, a deck left on top
        for (i = [0 : n - 1]) translate([cell_x(i, n, P), 0, 0]) {
            translate([-(fs + FAN_FIT) / 2, -(fs + FAN_FIT) / 2, -0.01]) cube([fs + FAN_FIT, fs + FAN_FIT, H - DECK + 0.01]);
            // air hole through the deck
            translate([0, 0, H - DECK - 0.1]) cylinder(h = DECK + 0.2, d = fs - 4, $fn = 72);
            // fan screws through the deck
            for (sx = [-1, 1], sy = [-1, 1]) translate([sx * hs / 2, sy * hs / 2, H - DECK - 0.1])
                cylinder(h = DECK + 0.2, d = FAN_SCREW_D, $fn = 20);
        }
        // mounting holes in the flange
        for (p = tower_mount_holes(fs, n)) translate([p[0], p[1], -0.1]) cylinder(h = FLANGE_T + 0.2, d = 2.8, $fn = 20);
    }
    // fan guard grille across the top of each stack
    if (grille) for (i = [0 : n - 1]) translate([cell_x(i, n, P), 0, H + sh - 1.2]) {
        // straight bars only, so each one is a plain bridge from wall to wall
        for (a = [0, 60, 120]) rotate([0, 0, a]) translate([-(fs + 1) / 2, -0.6, 0]) cube([fs + 1, 1.2, 1.2]);
        cylinder(h = 1.2, d = 5, $fn = 24);
    }
}

function cell_x(i, n, P) = (i - (n - 1) / 2) * P;

// A stand-in fan, for previews and fit checks.
module fan_ghost(fs = FAN_SIZE, ft = FAN_THK) {
    color("dimgray") difference() {
        translate([-fs / 2, -fs / 2, 0]) cube([fs, fs, ft]);
        translate([0, 0, -1]) cylinder(h = ft + 2, d = fs - 3, $fn = 48);
    }
}

fan_tower();
