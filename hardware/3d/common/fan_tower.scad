// Three-cell "cooling tower" fan module, shared by every small KITT structure
// (central control enclosure, Block Controller Hut, Turnout Stop Lights).
//
// Looks like a mechanical-draft brewery cooling tower: a louvred casing with three fan stacks on
// top. Each stack holds one 12 V fan blowing UP (exhaust). Air comes in from the host structure
// through the open bottom; the casing louvres are relief only (not cut through), so the fans pull
// air out of the structure, not from around the casing.
//
// Use:
//   use <../common/fan_tower.scad>
//   fan_tower(fan=40, thick=10, pitch=32, hole=3.4);           // whole module, assembled
//   fan_tower_seat_cutout(fan=40);                             // subtract from the host roof
//   fan_tower_seat_holes(fan=40);                              // M3 holes to subtract from host roof
//   fan_tower_part("casing" | "stack" | "guard", fan=...)     // single printable parts
//
// Printed parts: 1 casing, 3 stacks, 3 guards. Fasteners: 4 x M3 per fan (fan to casing, through
// the stack), 4 x M3 casing to host. The fan size is a parameter: nothing here assumes 40 mm.

$fn = 64;

// Footprint helpers, so a host structure can size its seat without building the module.
function ft_cell(fan)     = fan + 8;              // centre-to-centre of the fans
function ft_len(fan, n=3) = n * ft_cell(fan) + 8; // casing outside length
function ft_wid(fan)      = fan + 14;             // casing outside width
function ft_case_h(fan)   = max(18, 0.55 * fan);  // casing height above the host roof
function ft_stack_h(fan)  = max(12, 0.45 * fan);  // fan stack above the casing top
ft_wall = 2.4;
ft_m3 = 3.4;

// Bolt pattern to the host: 4 holes in the casing's bottom flange.
function ft_base_holes(fan, n=3) = [
    for (sx = [-1, 1], sy = [-1, 1]) [sx * (ft_len(fan, n) / 2 - 5), sy * (ft_wid(fan) / 2 + 4)]
];

module fan_tower_seat_cutout(fan, n=3) {
    // The opening in the host roof under the casing (air path). Centred on the origin.
    square([ft_len(fan, n) - 2 * ft_wall - 2, ft_wid(fan) - 2 * ft_wall - 2], center=true);
}
module fan_tower_seat_holes(fan, n=3) {
    for (p = ft_base_holes(fan, n)) translate(p) circle(d=ft_m3);
}

module _fan_holes(pitch, hole) {
    for (sx = [-1, 1], sy = [-1, 1]) translate([sx * pitch / 2, sy * pitch / 2]) circle(d=hole);
}

// ---- casing: louvred box, open bottom, flange to the host, three fan openings on top ----------
module ft_casing(fan, pitch, hole, n=3) {
    L = ft_len(fan, n); Wd = ft_wid(fan); Hc = ft_case_h(fan);
    difference() {
        union() {
            // shell
            translate([-L / 2, -Wd / 2, 0]) cube([L, Wd, Hc]);
            // bottom flange with the host bolts (sticks out on the long sides)
            translate([-L / 2, -Wd / 2 - 9, 0]) cube([L, Wd + 18, 2.4]);
        }
        // hollow, open bottom
        translate([-L / 2 + ft_wall, -Wd / 2 + ft_wall, -1]) cube([L - 2 * ft_wall, Wd - 2 * ft_wall, Hc - ft_wall + 1]);
        // fan openings and fan screw holes in the top deck
        for (i = [0 : n - 1]) translate([(i - (n - 1) / 2) * ft_cell(fan), 0, Hc - ft_wall - 1])
            linear_extrude(ft_wall + 2) { circle(d=fan - 2); _fan_holes(pitch, hole); }
        // host bolt holes
        translate([0, 0, -1]) linear_extrude(5) fan_tower_seat_holes(fan, n);
        // louvre relief on both long faces (0.8 mm deep, not through)
        for (side = [-1, 1]) for (z = [5 : 4 : Hc - 6])
            translate([-L / 2 + 6, side * (Wd / 2) - (side > 0 ? 0.8 : -0.8) - (side > 0 ? 0 : 0.8), z])
                cube([L - 12, 0.8 + 0.01, 1.6]);
        // cable gland on one end (2-wire fan leads, 3 fans in parallel): 6 mm hole
        translate([L / 2 - ft_wall - 1, 0, 6]) rotate([0, 90, 0]) cylinder(d=6, h=ft_wall + 2);
    }
}

// ---- fan stack: the visible cooling-tower cylinder, clamps the fan to the casing ------------
module ft_stack(fan, pitch, hole) {
    Hs = ft_stack_h(fan);
    od = fan + 6;
    difference() {
        union() {
            // square foot that clamps the fan frame
            translate([-(fan + 4) / 2, -(fan + 4) / 2, 0]) cube([fan + 4, fan + 4, 2.4]);
            // slightly flared stack
            cylinder(d1=od, d2=od + 4, h=Hs);
            // rim
            translate([0, 0, Hs - 1.6]) cylinder(d=od + 6, h=1.6);
        }
        translate([0, 0, -1]) cylinder(d1=fan - 2, d2=fan + 1, h=Hs + 2);
        translate([0, 0, -1]) linear_extrude(4) _fan_holes(pitch, hole);
    }
}

// ---- finger guard: snaps into the stack rim ---------------------------------------------------
module ft_guard(fan) {
    od = fan + 6;
    difference() {
        cylinder(d=od + 6, h=1.6);
        translate([0, 0, -1]) cylinder(d=od - 2, h=4);
    }
    // spokes and rings
    intersection() {
        cylinder(d=od, h=1.6);
        union() {
            for (a = [0 : 30 : 179]) rotate(a) translate([-(od) / 2, -0.6, 0]) cube([od, 1.2, 1.6]);
            for (r = [fan * 0.18, fan * 0.34]) difference() { cylinder(r=r + 0.6, h=1.6); translate([0, 0, -1]) cylinder(r=r - 0.6, h=4); }
        }
    }
}

// A stand-in fan so assembly renders show where the real one sits.
module ft_fan_dummy(fan, thick) {
    color("dimgray") difference() {
        translate([-fan / 2, -fan / 2, 0]) cube([fan, fan, thick]);
        translate([0, 0, -1]) cylinder(d=fan - 3, h=thick + 2);
    }
    color("black") cylinder(d=fan * 0.35, h=thick);
}

// ---- whole module, assembled ----------------------------------------------------------------
module fan_tower(fan, thick, pitch, hole, n=3, show_fans=true) {
    Hc = ft_case_h(fan);
    color("silver") ft_casing(fan, pitch, hole, n);
    for (i = [0 : n - 1]) translate([(i - (n - 1) / 2) * ft_cell(fan), 0, Hc]) {
        if (show_fans) translate([0, 0, 0]) ft_fan_dummy(fan, thick);
        color("gainsboro") translate([0, 0, thick]) ft_stack(fan, pitch, hole);
        color("dimgray") translate([0, 0, thick + ft_stack_h(fan) - 1.6]) ft_guard(fan);
    }
}

module fan_tower_part(which, fan, thick, pitch, hole, n=3) {
    if (which == "casing") ft_casing(fan, pitch, hole, n);
    if (which == "stack")  ft_stack(fan, pitch, hole);
    if (which == "guard")  ft_guard(fan);
}

// Preview when opened on its own.
fan_tower(fan=40, thick=10, pitch=32, hole=3.4);
