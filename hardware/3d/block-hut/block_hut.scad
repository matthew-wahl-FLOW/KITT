// KITT block hut: a trackside building for one block's Arduino and its PCA9685 servo/light boards.
// No Maestro (owner, 2026-12-12). The test table is "hut 0" and uses the same electronics.
// Study and decisions: docs/full-layout-block-control.md. Print plan: README.md in this folder.
//
// Parts (choose with -D 'part="..."'):
//   base   floor plate: board standoffs, interface bay, cable slot, screw holes, magnet pockets
//   shell  the four walls: door opening, vents, cable notches, corner pins (lifts off for service)
//   door   removable door panel over the Arduino's USB socket
//   roof   roof with the tower curb and air opening
//   tower_casing, tower_stack, tower_guard
//          the shared three-fan cooling tower (hardware/3d/common/fan_tower.scad, from the
//          Central Control Enclosure session): print 1 casing, 3 stacks, 3 guards
//   assembly / exploded / layout   previews with board stand-ins (not for printing)
//
// Units mm. Axes: x along the track (long side), y across, z up.
// Origin: inside corner of the walls at the top face of the base plate.

include <boards.scad>
use <../common/fan_tower.scad>

/* [Choices] */
part     = "assembly";   // base | shell | door | roof | tower_casing | tower_stack | tower_guard | assembly | exploded | layout
arduino  = "mega";       // mega | nano_every
style    = "bungalow";   // bungalow | section_house | block_building  (owner picks, Q7)

/* [Fans: CJY 12 V 0.12 A, 40 x 40 x 10 mm (owner, 2026-12-12)] */
fan_size  = 40;
fan_thk   = 10;
fan_pitch = 32;    // PLACEHOLDER (Central Control Enclosure's): screw spacing not given by the owner yet
fan_hole  = 3.4;   // PLACEHOLDER: hole size not given yet

/* [Construction] */
wall      = 2.4;   // shell wall
floor_t   = 4.0;   // base plate (deep enough for a 3 mm magnet pocket)
plinth    = 1.5;   // base plate showing outside the walls (foundation)
fit       = 0.3;   // clearance between mating printed parts
bay_d     = 30;    // interface bay along the front wall (RS-485, DCC opto, MOSFET, bucks, light connectors)
standoff  = 5;     // board standoff height
wall_h    = 48;    // inside height, base top to roof underside
corner    = 6;     // inside corner blocks (pins on top, magnet pockets below)
magnet_d  = 6.2;   // 6 x 3 mm disc magnets (optional)
magnet_h  = 3.2;
door_w    = 22;
door_h    = 30;
overhang  = 3;     // roof eaves
rim_t     = 1.6;   // base locating rim
rim_h     = 3;

// ---- layout --------------------------------------------------------------------------------
ARD = board(arduino);

ard_x = 8;                                   // leaves the Mega's 6.34 mm USB overhang clear of the wall
ard_y = bay_d;
// Driver bay beside the Arduino: room for the PCA9685 boards until their model is known (Q8).
driver_bay_L = 34;
drv_x = ard_x + ARD[0] + 6;

electronics_L = drv_x + driver_bay_L;
tower_L = ft_len(fan_size);
tower_W = ft_wid(fan_size) + 18;     // including the casing's bottom flange (9 mm each long side)

inner_L = max(electronics_L, tower_L + 2 * (overhang + 4));
inner_W = bay_d + MEGA_W + 5;
outer_L = inner_L + 2 * wall;
outer_W = inner_W + 2 * wall;

usb_mid_y = ard_y + (ARD[5][0][1] + ARD[5][1][1]) / 2;
door_y0   = min(max(usb_mid_y - door_w / 2, corner + 1), inner_W - corner - 1 - door_w);

pitch = style == "section_house" ? 30 : style == "bungalow" ? 10 : 0;   // roof pitch, degrees
eave_t = 2.0;
ridge_h = pitch == 0 ? 3 : eave_t + (outer_W / 2 + overhang) * tan(pitch);
curb_h = ridge_h + 1;

corner_c = (corner - wall) / 2;   // centre of each corner's solid, inside coordinates

function corners() = [[corner_c, corner_c], [inner_L - corner_c, corner_c],
                      [corner_c, inner_W - corner_c], [inner_L - corner_c, inner_W - corner_c]];

echo(str("block hut: inside ", inner_L, " x ", inner_W, " x ", wall_h, " mm; outside ",
         outer_L, " x ", outer_W, " mm; HO scale ", outer_L * 87 / 1000, " x ", outer_W * 87 / 1000, " m"));

// ---- base ----------------------------------------------------------------------------------
module standoffs(b, x0, y0, d_out) {
    for (h = b[4]) translate([x0 + h[0], y0 + h[1], 0]) difference() {
        cylinder(h = standoff, d = d_out, $fn = 32);
        translate([0, 0, 1]) cylinder(h = standoff, d = b[3] * 0.82, $fn = 20);   // pilot for a self-tapping screw
    }
}

// Zip-tie anchor: a small bridge a 3.6 mm tie passes under.
module tie_anchor() {
    difference() {
        translate([-4, -2.5, 0]) cube([8, 5, 4]);
        translate([-2, -3, -0.01]) cube([4, 6, 2.2]);
    }
}

module base() {
    difference() {
        union() {
            // plate (foundation), with a step out in front of the door
            translate([-wall - plinth, -wall - plinth, -floor_t])
                cube([outer_L + 2 * plinth, outer_W + 2 * plinth, floor_t]);
            translate([-wall - plinth - 8, door_y0 - 3, -floor_t]) cube([8 + 0.01, door_w + 6, floor_t]);
            // locating rim just inside the walls, between the corner blocks
            for (s = [[corner + 0.5, fit, inner_L - 2 * corner - 1, rim_t],
                      [corner + 0.5, inner_W - fit - rim_t, inner_L - 2 * corner - 1, rim_t]])
                translate([s[0], s[1], 0]) cube([s[2], s[3], rim_h]);
            for (s = [[fit, corner + 0.5, rim_t, inner_W - 2 * corner - 1],
                      [inner_L - fit - rim_t, corner + 0.5, rim_t, inner_W - 2 * corner - 1]])
                translate([s[0], s[1], 0]) cube([s[2], s[3], rim_h]);
            // board standoffs
            standoffs(ARD, ard_x, ard_y, arduino == "mega" ? 6 : 3.6);
            // zip-tie anchors along the interface bay and in the driver bay
            for (x = [inner_L * 0.62, inner_L * 0.78, inner_L * 0.92]) translate([x, bay_d * 0.68, 0]) tie_anchor();
            for (y = [ard_y + 12, ard_y + MEGA_W - 12]) translate([drv_x + driver_bay_L / 2, y, 0]) tie_anchor();
        }
        // cable slot through the floor, for wiring from under the layout
        translate([corner + 8, 7, -floor_t - 1]) hull() {
            translate([7, 7, 0]) cylinder(h = floor_t + 2, d = 14, $fn = 32);
            translate([inner_L * 0.45 - 7, 7, 0]) cylinder(h = floor_t + 2, d = 14, $fn = 32);
        }
        // countersunk holes to screw the base to the layout (#6 wood screw)
        for (p = [[inner_L * 0.56, 8], [inner_L - corner - 6, 8]])
            translate([p[0], p[1], -floor_t - 0.01]) {
                cylinder(h = floor_t + 0.02, d = 3.8, $fn = 24);
                translate([0, 0, floor_t - 2.2]) cylinder(h = 2.21, d1 = 3.8, d2 = 8, $fn = 24);
            }
        // magnet pockets under the wall corners
        for (c = corners()) translate([c[0], c[1], -magnet_h]) cylinder(h = magnet_h + 0.01, d = magnet_d, $fn = 32);
    }
}

// ---- shell ---------------------------------------------------------------------------------
module wall_texture(len, ht) {
    if (style == "bungalow") {
        // ribbed sheet metal: ribs every 4 mm (about 35 cm in HO)
        for (x = [3 : 4 : len - 3]) translate([x - 0.4, -0.5, 0]) cube([0.8, 0.5, ht]);
    } else if (style == "section_house") {
        // board and batten: battens every 3.5 mm (about 30 cm)
        for (x = [2 : 3.5 : len - 2]) translate([x - 0.35, -0.45, 0]) cube([0.7, 0.45, ht]);
    } else if (style == "block_building") {
        // concrete block coursing: a shallow groove every 2.3 mm (8 in in HO) is cut, not added
    }
}

module block_grooves(len, ht) {
    if (style == "block_building")
        for (z = [2.3 : 2.3 : ht - 1]) translate([-0.01, -0.01, z]) cube([len + 0.02, 0.3, 0.35]);
}

module shell() {
    H = wall_h;
    difference() {
        union() {
            difference() {
                translate([-wall, -wall, 0]) cube([outer_L, outer_W, H]);
                translate([0, 0, -1]) cube([inner_L, inner_W, H + 2]);
            }
            // inside corner blocks
            for (c = [[0, 0], [inner_L - corner, 0], [0, inner_W - corner], [inner_L - corner, inner_W - corner]])
                translate([c[0], c[1], 0]) cube([corner, corner, H]);
            // wall textures (front, back, ends)
            translate([-wall, -wall, 0]) wall_texture(outer_L, H);
            translate([outer_L - wall, inner_W + wall, 0]) rotate([0, 0, 180]) wall_texture(outer_L, H);
            translate([-wall, inner_W + wall, 0]) rotate([0, 0, -90]) wall_texture(outer_W, H);
            translate([inner_L + wall, -wall, 0]) rotate([0, 0, 90]) wall_texture(outer_W, H);
            // locating pins on the corner tops (into the roof)
            for (c = corners()) translate([c[0], c[1], H]) cylinder(h = 2.5, d = 2.8, $fn = 20);
            // bungalow: wall-mounted air conditioner on the far end wall
            if (style == "bungalow") translate([inner_L + wall, inner_W * 0.35, H * 0.45]) ac_unit();
            // section house: corner boards
            if (style == "section_house") for (c = [[-wall, -wall], [inner_L + wall - 2, -wall], [-wall, inner_W + wall - 2], [inner_L + wall - 2, inner_W + wall - 2]])
                translate([c[0] - 0.4, c[1] - 0.4, 0]) cube([2.8, 2.8, H]);
        }
        // block coursing grooves
        if (style == "block_building") {
            translate([-wall, -wall, 0]) block_grooves(outer_L, H);
            translate([-wall, inner_W + wall - 0.3, 0]) block_grooves(outer_L, H);
        }
        // door over the Arduino's USB socket (end wall at x = 0)
        translate([-wall - 1, door_y0, -0.01]) cube([wall + 1.5 + 0.01, door_w, door_h]);
        // intake vents, low on the front and back walls
        for (i = [0 : 2]) {
            x = inner_L * (0.3 + 0.2 * i);
            translate([x - 9, -wall - 0.6, 6]) cube([18, wall + 1.2, 9]);
            translate([x - 9, inner_W - 0.6, 6]) cube([18, wall + 1.2, 9]);
        }
        // cable notches at the bottom of the back wall, for surface wiring
        for (x = [inner_L * 0.25, inner_L * 0.75]) translate([x - 6, inner_W - 0.5, -0.01]) cube([12, wall + 1.5, 7]);
        // magnet pockets in the corner bottoms
        for (c = corners()) translate([c[0], c[1], -0.01]) cylinder(h = magnet_h + 0.01, d = magnet_d, $fn = 32);
    }
    // vent slats (left in the openings)
    for (i = [0 : 2]) {
        x = inner_L * (0.3 + 0.2 * i);
        for (z = [8.2, 11.2]) {
            translate([x - 9, -wall + 0.6, z]) cube([18, 0.8, 0.9]);
            translate([x - 9, inner_W + wall - 1.4, z]) cube([18, 0.8, 0.9]);
        }
    }
}

module ac_unit() {
    // a wall-mounted HVAC box, 12 x 16 x 7 mm (about 1 x 1.4 m), on a 45-degree bracket so it
    // prints without support
    difference() {
        cube([7, 16, 12]);
        for (z = [2 : 1.6 : 10]) translate([6.5, 1.5, z]) cube([1, 13, 0.7]);
    }
    for (y = [1, 13]) translate([0, y, 0]) rotate([90, 0, 0]) translate([0, 0, -2])
        linear_extrude(2) polygon([[0, 0], [7, 0], [0, -7]]);
}

// ---- door ----------------------------------------------------------------------------------
module door() {
    // panel that presses into the door opening from outside; the trim sits against the wall face
    w = door_w - 2 * fit; h = door_h - fit;
    cube([w, h, wall]);                                   // plug (printed lying flat, outside face up)
    translate([-1.2, 0, wall]) cube([w + 2.4, h + 1.2, 1.0]);   // trim
    // two leaves, a handle and a finger notch
    translate([w / 2 - 0.3, 0, wall + 1.0]) cube([0.6, h, 0.4]);
    translate([w / 2 + 1.5, h * 0.45, wall + 1.0]) cube([0.8, 3, 0.8]);
    translate([w / 2 - 2.3, h * 0.45, wall + 1.0]) cube([0.8, 3, 0.8]);
}

// ---- roof ----------------------------------------------------------------------------------
module roof_body() {
    Lr = outer_L + 2 * overhang;
    Wr = outer_W + 2 * overhang;
    if (pitch == 0) {
        // flat roof with a parapet
        difference() {
            translate([-wall - overhang + overhang, -wall, 0]) cube([outer_L, outer_W, 3 + 4]);
            translate([-wall + 1.6, -wall + 1.6, 3]) cube([outer_L - 3.2, outer_W - 3.2, 5]);
        }
    } else {
        translate([-wall - overhang, -wall - overhang, 0]) rotate([90, 0, 90]) linear_extrude(Lr)
            polygon([[0, 0], [Wr, 0], [Wr, eave_t], [Wr / 2, ridge_h], [0, eave_t]]);
    }
}

module roof() {
    cx = inner_L / 2; cy = inner_W / 2;
    difference() {
        union() {
            roof_body();
            // flat curb the tower bolts to
            translate([cx - tower_L / 2 - 2, cy - tower_W / 2 - 2, 0]) cube([tower_L + 4, tower_W + 4, curb_h]);
            // standing-seam ribs on a pitched metal roof
            if (style == "bungalow") for (x = [0 : 6 : outer_L]) translate([x - wall, -wall - overhang, 0])
                rotate([90, 0, 90]) linear_extrude(0.8)
                    polygon([[0, eave_t], [outer_W / 2 + overhang, ridge_h], [outer_W + 2 * overhang, eave_t],
                             [outer_W + 2 * overhang, eave_t + 0.5], [outer_W / 2 + overhang, ridge_h + 0.5], [0, eave_t + 0.5]]);
        }
        // air opening under the tower (the shared module's seat cut-out)
        translate([cx, cy, -1]) linear_extrude(curb_h + 2) fan_tower_seat_cutout(fan_size);
        // pilot holes for the tower's 4 x M3 self-tapping screws, at the module's bolt pattern
        for (p = ft_base_holes(fan_size)) translate([cx + p[0], cy + p[1], curb_h - 8]) cylinder(h = 8.1, d = 2.6, $fn = 16);
        // holes for the shell's corner pins
        for (c = corners()) translate([c[0], c[1], -0.01]) cylinder(h = 3, d = 3.2, $fn = 20);
    }
}

// ---- previews ------------------------------------------------------------------------------
module ghosts() {
    translate([ard_x, ard_y, standoff]) board_ghost(arduino);
    // driver bay outline (PCA9685 boards, model to be confirmed)
    color("orange", 0.35) translate([drv_x, ard_y, 0.2]) cube([driver_bay_L - 2, MEGA_W, 1]);
}

module tower_placed(z) {
    translate([inner_L / 2, inner_W / 2, z]) {
        fan_tower(fan_size, fan_thk, fan_pitch, fan_hole);
    }
}

module assembly(explode = 0) {
    color("gray") base();
    ghosts();
    color("tan") translate([0, 0, explode * 1.0]) shell();
    // door: its plug fills the wall from x = 0 (inside) to x = -wall, trim outside
    color("sienna") translate([-explode * 0.6, door_y0 + fit, explode * 1.0]) mirror([1, 0, 0]) rotate([90, 0, 90]) door();
    color("dimgray") translate([0, 0, wall_h + explode * 2]) roof();
    tower_placed(wall_h + curb_h + explode * 3);
}

if (part == "base")      base();
else if (part == "shell") shell();
else if (part == "door")  door();
else if (part == "roof")  roof();
else if (part == "tower_casing") fan_tower_part("casing", fan_size, fan_thk, fan_pitch, fan_hole);
else if (part == "tower_stack")  fan_tower_part("stack", fan_size, fan_thk, fan_pitch, fan_hole);
else if (part == "tower_guard")  fan_tower_part("guard", fan_size, fan_thk, fan_pitch, fan_hole);
else if (part == "exploded") assembly(25);
else if (part == "layout") { color("gray") base(); ghosts(); }
else assembly(0);
