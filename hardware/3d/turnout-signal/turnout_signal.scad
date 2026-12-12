// KITT turnout stop light: three 3-aspect heads on one mast, on a plug-in relay-box base.
// Head P faces trains coming from the points; on the other face, two heads side by side
// face trains leaving the main leg and the siding leg (owner, 2026-12-12: "separate set of
// signal light for trains in b3 and b4 heading into b2. for all main/sidings"). The footing is hot-glued to the plywood; the signal plugs into it.
// Design notes, wiring and print plan: README.md in this folder.
//
// Render one part to STL, for example:
//   openscad -D 'part="shell_p"' -D led_size=3 -o stl/led3/shell_p.stl turnout_signal.scad
// Parts: "shell_p" (points head), "shell_l" (the two leg heads), "mast", "cap", "footing", "plate" (all parts of one
// signal laid out for printing), "assembly" (preview only, not for printing).
//
// Units: mm. Scale: HO (1:87). The LED sizes force the heads to be bigger than a real
// HO head (a 3 mm LED is about 26 cm across in HO); everything else follows from the LED.

part = "assembly";

// ---- the owner's LEDs (Amazon B073QMYKDM) ---------------------------------------------
// NOT KNOWN YET. The numbers below are the common T-1 (3 mm) and T-1 3/4 (5 mm) sizes,
// used only until the owner's LEDs are measured. Measure one LED with calipers and set
// led_d, led_flange_d, led_flange_t and led_len before printing a batch.
led_size = 3;                                   // 3 or 5
led_d        = led_size == 5 ? 5.0 : 3.0;       // body diameter
led_flange_d = led_size == 5 ? 5.8 : 3.8;       // rim at the base of the body
led_flange_t = 1.0;                             // rim thickness
led_len      = led_size == 5 ? 8.6 : 5.3;       // rim bottom to dome tip

// ---- head ----------------------------------------------------------------------------
hooded       = true;    // visor over each lens (railway look); false = flat face
target_plate = false;   // black backplate around the lenses (US railway look)
wall_side    = 1.2;
t_face       = led_size == 5 ? 2.5 : 2.0;       // face plate the LED body passes through
cav          = led_size == 5 ? 3.0 : 2.5;       // wiring space behind the LEDs, per shell
pitch        = led_flange_d + 0.9;              // lens spacing
sock_h       = 4.5;                             // solid block under the lenses that takes the mast
floor_t      = 1.0;
top_t        = 1.2;

// ---- mast ----------------------------------------------------------------------------
mast_od      = 4.0;     // also fits 5/32" (3.97 mm) brass tube instead of the printed mast
mast_bore    = 2.4;     // 10 wires of 30 AWG wire-wrap (Kynar) wire pass through
mast_exposed = 30;      // visible mast between relay box and head
mast_in_head = 3.5;
mast_in_cap  = 3.5;

// ---- plug: 2x5 pin header, 2.54 mm pitch ------------------------------------------------
hdr_pins     = 5;       // pins per row
hdr_l        = hdr_pins * 2.54;   // header body length
hdr_w        = 5.08;    // 2 rows
hdr_fit      = 0.2;     // added to each body size for a press fit
fhdr_h       = 8.5;     // female header body height (in the footing)
mhdr_h       = 2.5;     // male header plastic (in the cap)
tail_room    = 4.5;     // above the male header: pin tails, solder joints, heat shrink
boss_wall    = 1.2;
key_c        = 2.0;     // chamfered corner: the cap only fits one way round
fit_gap      = 0.2;     // cap over footing boss, each side
cap_wall     = 1.2;
cap_top_t    = 4.0;
cap_lift     = 0.3;     // the headers bottom out, not the cap rim
plate_t      = 1.6;     // footing plate, hot-glued to the plywood
plate_margin = 3.5;
slot_l       = hdr_l - 1.3;   // through the plate, under the female header (pin tails + wires)
slot_w       = 3.7;

$fn = 48;
eps = 0.01;

// ---- derived ---------------------------------------------------------------------------
head_w  = led_flange_d + 2 * wall_side;           // one lens column
col_pitch = head_w + 0.8;                          // two columns on the leg side
function shell_w(cols) = head_w + (cols - 1) * col_pitch;
function col_x(cols) = cols == 1 ? [0] : [-col_pitch / 2, col_pitch / 2];
z_lens0 = sock_h + floor_t;                       // bottom of the lens zone
head_h  = z_lens0 + 3 * pitch + top_t;
shell_d = cav + t_face;
lens_out  = led_len - led_flange_t - t_face;      // how far the dome stands proud of the face
visor_len = lens_out + 0.3;
function lens_z(i) = z_lens0 + pitch / 2 + i * pitch;   // i = 0 bottom, 2 top

pocket_l = hdr_l + hdr_fit;
pocket_w = hdr_w + hdr_fit;
boss_l   = pocket_l + 2 * boss_wall;
boss_w   = pocket_w + 2 * boss_wall;
boss_h   = fhdr_h;
cap_in_l = boss_l + 2 * fit_gap;
cap_in_w = boss_w + 2 * fit_gap;
cap_l    = cap_in_l + 2 * cap_wall;
cap_w    = cap_in_w + 2 * cap_wall;
cap_low  = boss_h - cap_lift;                     // cavity over the boss, from the rim
cap_h    = cap_low + mhdr_h + tail_room + cap_top_t;
chamber_l = slot_l + 0.1;
chamber_w = slot_w + 0.2;
plate_l  = cap_l + 2 * plate_margin;
plate_w  = cap_w + 2 * plate_margin;
mast_len = mast_exposed + mast_in_head + mast_in_cap;

// ---- helpers ---------------------------------------------------------------------------
// Rectangle with one chamfered corner (+x, +y): the keying shape.
module keyed_rect(l, w, c) {
    polygon([[-l/2, -w/2], [l/2, -w/2], [l/2, w/2 - c], [l/2 - c, w/2], [-l/2, w/2]]);
}

module rounded_rect(l, w, r) {
    offset(r = r) square([l - 2 * r, w - 2 * r], center = true);
}

// ---- head shells (P: one 3-aspect head; L: two side by side; glued back to back) --------
// Assembly coordinates: x across the head, y from the glue plane (0) to the face (shell_d),
// z up from the bottom of the head.
module visor(x, zc) {
    r_in  = led_d / 2 + 0.35;
    r_out = r_in + 0.8;   // two 0.4 mm lines
    translate([x, shell_d - eps, zc]) rotate([-90, 0, 0])
        intersection() {
            difference() {
                cylinder(r = r_out, h = visor_len + eps);
                translate([0, 0, -1]) cylinder(r = r_in, h = visor_len + 2);
            }
            // keep the top of the ring (rotated frame: -y is up)
            translate([-r_out - 1, -r_out - 1, -1]) cube([2 * r_out + 2, r_out + 1 + r_in * 0.35, visor_len + 2]);
        }
}

module shell(cols = 1) {
    w = shell_w(cols);
    difference() {
        union() {
            translate([-w / 2, 0, 0]) cube([w, shell_d, head_h]);
            if (target_plate) for (x = col_x(cols))
                translate([x, shell_d - 0.8, z_lens0 + 1.5 * pitch]) rotate([-90, 0, 0])
                    linear_extrude(0.8) rounded_rect(head_w + 3.5, 3 * pitch + 3.5, 1.8);
        }
        // wiring cavity across all columns, open at the glue plane
        translate([-(w / 2 - wall_side), -eps, z_lens0])
            cube([w - 2 * wall_side, cav + eps, 3 * pitch]);
        // LED bores through the face; the LED rim sits on the cavity side of the face
        for (x = col_x(cols)) for (i = [0 : 2])
            translate([x, cav - 1, lens_z(i)]) rotate([-90, 0, 0])
                cylinder(d = led_d + 0.25, h = t_face + 2);
        // half of the mast socket (the other shell has the other half)
        translate([0, 0, -eps]) cylinder(d = mast_od + 0.25, h = mast_in_head + eps);
        // wire hole from the mast up into the cavity
        cylinder(d = mast_bore, h = z_lens0 + 1);
    }
    if (hooded) for (x = col_x(cols)) for (i = [0 : 2]) visor(x, lens_z(i));
}

// ---- mast ----------------------------------------------------------------------------
module mast() {
    difference() {
        cylinder(d = mast_od, h = mast_len);
        translate([0, 0, -1]) cylinder(d = mast_bore, h = mast_len + 2);
    }
}

// ---- cap: relay box that carries the mast and the male header (plugs onto the footing) --
// z = 0 at the cap rim.
module cap() {
    difference() {
        translate([-cap_l / 2, -cap_w / 2, 0]) cube([cap_l, cap_w, cap_h]);
        // over the footing boss (keyed)
        translate([0, 0, -eps]) linear_extrude(cap_low + eps)
            offset(delta = fit_gap) keyed_rect(boss_l, boss_w, key_c);
        // male header body, pressed in from below, pins down
        translate([-pocket_l / 2, -pocket_w / 2, cap_low - eps]) cube([pocket_l, pocket_w, mhdr_h + 2 * eps]);
        // pin tails and solder joints; its smaller size makes the ledge the header stops on
        translate([-chamber_l / 2, -chamber_w / 2, cap_low + mhdr_h]) cube([chamber_l, chamber_w, tail_room + eps]);
        // mast socket and wire hole into the chamber
        translate([0, 0, cap_h - mast_in_cap]) cylinder(d = mast_od + 0.25, h = mast_in_cap + 1);
        translate([0, 0, cap_h - cap_top_t - 1]) cylinder(d = mast_bore + 0.4, h = cap_top_t + 2);
        // pin-1 mark on the outside, on the -x end, low on the -y side
        translate([-cap_l / 2 + 2, -cap_w / 2 - eps, 2]) rotate([-90, 0, 0]) cylinder(d = 1.0, h = 0.4);
        // door seams on both long sides (cosmetic)
        for (s = [-1, 1]) translate([-0.2, s * cap_w / 2 - 0.2, 3]) cube([0.4, 0.4, cap_h - 4.5]);
    }
}

// ---- footing: glued to the plywood, holds the female header ------------------------------
// z = 0 at the plywood.
module footing() {
    difference() {
        union() {
            linear_extrude(plate_t) rounded_rect(plate_l, plate_w, 2);
            translate([0, 0, plate_t - eps]) linear_extrude(boss_h + eps) keyed_rect(boss_l, boss_w, key_c);
        }
        // female header pocket (the header body rests on the plate)
        translate([-pocket_l / 2, -pocket_w / 2, plate_t]) cube([pocket_l, pocket_w, boss_h + 1]);
        // pin tails and wires go down through the plate into the plywood hole
        translate([-slot_l / 2, -slot_w / 2, -1]) cube([slot_l, slot_w, plate_t + 2]);
        // pin-1 mark on the boss top, at the -x, -y corner
        translate([-boss_l / 2 + boss_wall / 2, -boss_w / 2 + boss_wall / 2, plate_t + boss_h - 0.4])
            cylinder(d = 0.7, h = 1);
    }
}

// ---- layouts ---------------------------------------------------------------------------
// Print orientations:
//   shell:   face up (visors print straight up, LED bores vertical)
//   mast:    standing, with a brim (or use 5/32" brass tube)
//   cap:     upside down (top on the bed, no overhangs)
//   footing: plate on the bed
module shell_print(cols) { rotate([90, 0, 0]) shell(cols); }   // glue plane on the bed, face up
module cap_print()   { translate([0, 0, cap_h]) rotate([180, 0, 0]) cap(); }

module plate_layout() {
    shell_print(1);
    translate([head_w / 2 + 4 + shell_w(2) / 2, 0, 0]) shell_print(2);
    x2 = head_w / 2 + 8 + shell_w(2);
    translate([x2 + 2, -head_h / 2, 0]) mast();
    translate([x2 + 8 + cap_l / 2, -head_h / 2, 0]) cap_print();
    translate([shell_w(2) / 2, -head_h - plate_w / 2 - 4, 0]) footing();
}

module assembly() {
    color("dimgray") footing();
    color("slategray") translate([0, 0, plate_t + cap_lift]) cap();
    mz = plate_t + cap_lift + cap_h - mast_in_cap;
    color("darkgray") translate([0, 0, mz]) mast();
    hz = mz + mast_len - mast_in_head;
    // The heads face along the relay box's long side, so the narrow side of the box and
    // footing is the one across the track. Head P (+x) faces trains coming from the points
    // (trunk) side; the two leg heads (-x) face trains leaving the main and the siding.
    translate([0, 0, hz]) rotate([0, 0, -90]) {
        color("black") shell(1);
        color("black") mirror([0, 1, 0]) shell(2);
        // LEDs, for the picture only. Top to bottom: green, yellow, red (railway order).
        cols = ["red", "gold", "lime"];
        for (s = [1, -1]) for (x = col_x(s > 0 ? 1 : 2)) for (i = [0 : 2])
            color(cols[i]) translate([x, s * (cav + t_face), lens_z(i)]) rotate([s > 0 ? -90 : 90, 0, 0]) {
                cylinder(d = led_d, h = lens_out - led_d / 2);
                translate([0, 0, lens_out - led_d / 2]) sphere(d = led_d);
            }
    }
}

if (part == "shell_p")  shell_print(1);
if (part == "shell_l")  shell_print(2);
if (part == "mast")     mast();
if (part == "cap")      cap_print();
if (part == "footing")  footing();
if (part == "plate")    plate_layout();
if (part == "assembly") assembly();

echo(str("KITT turnout signal, ", led_size, " mm LEDs: heads ", shell_w(2), " wide (leg side), ", head_w, " (points side), ", 2 * shell_d, " deep, ", head_h, " tall",
         " mm; relay box ", cap_l, " x ", cap_w, " x ", cap_h, " mm; footing ", plate_l, " x ", plate_w,
         " mm; total height above plywood ",
         plate_t + cap_lift + cap_h + mast_exposed + head_h, " mm; mast ", mast_len, " mm"));
