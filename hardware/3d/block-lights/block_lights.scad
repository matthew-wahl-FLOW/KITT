// KITT block occupancy lights: one trackside fixture per block, five LEDs in a horizontal row.
//
// Owner, 2026-12-12: three lights per block, "white, white, white", "track side but positioned
// horizontally" (the coloured signal lights stand vertical on a post; these lie in a row, so the two
// are never confused). Seen from the aisle, left to right:
//   1  current draw  (wired to the block's NCE BD20 lamp driver, terminals 4 and 3)
//   2  sensor        (Arduino Mega, block_lights.py)
//   3  logic         (Arduino Mega, block_lights.py)
//   4  red: Pi lost   (blinks; Mega, through the PCA9685)
//   5  red: Mega lost (a self-flashing LED, powered when the Mega lets go of the PCA9685)
// Owner 2026-12-12: lights 4 and 5 added ("a fourth light (red) that blinks when pi is lost",
// "a 5th (red) light that blinks when mega is lost"). A wider gap separates the white group from the red.
// The numbers 1-5 are engraved under the LEDs and the block label (B1..B6) on top.
//
// Parts (OpenSCAD 2021.01; see README.md for the export commands):
//   part = "body"   base plate + hollow riser + light head, open at the back for wiring
//   part = "cover"  the back cover of the head (press fit, or a drop of glue)
//   part = "both"   both, laid out for printing
//
// NOT KNOWN YET (change the parameter once the owner confirms, never guess):
//   led_d    the LED body diameter of the owner's kit (Amazon B073QMYKDM). 5 mm assumed; 3 mm also fits
//            (led_d = 3, pitch = 7). Measure one LED before printing.
//   screw_d  the screws that hold the base to the table. 2.2 mm clearance holes suit #2 / M2 wood screws.

part = "both";          // "body", "cover" or "both"
label = "B1";           // block label on top of the head ("" for none)

led_d = 5.0;            // LED body diameter (mm)
led_clear = 0.25;       // extra on the hole diameter, for a snug push fit
flange_d = 5.9;         // the LED's rim at its base sits in a counterbore from the back
flange_h = 1.0;
pitch = 9.0;            // LED centre to centre
count = 5;
group_gap = 3.0;        // extra space between the three white LEDs and the two red ones
white = 3;              // the first three are white

wall = 1.6;
head_h = 13.0;          // head height (Z)
head_d = 10.0;          // head depth, front to back (Y)
head_w = count * pitch + group_gap + 2 * wall + 2;   // head width (X)

riser = 8.0;            // riser outside size (square)
channel = 5.0;          // wire channel inside the riser
riser_h = 18.0;         // from the top of the base plate to the bottom of the head

base_w = head_w + 2;   // as wide as the head, so the fixture can't tip
base_d = 18.0;
base_t = 2.4;
screw_d = 2.2;
wire_hole = 6.0;        // through the base, under the riser, for the wires into the table

engrave = 0.6;          // depth of the numbers and the label
cover_t = 1.2;
fit = 0.2;              // clearance between the cover and the opening

$fn = 48;

head_z = base_t + riser_h;               // bottom of the head
led_z = head_z + head_h - wall - (flange_d + led_clear) / 2 - 0.6;   // LED centre, above the numbers

function led_x(i) = (i - (count - 1) / 2) * pitch + (i < white ? -group_gap / 2 : group_gap / 2);

module base() {
    difference() {
        translate([-base_w / 2, -base_d / 2, 0]) cube([base_w, base_d, base_t]);
        for (sx = [-1, 1]) translate([sx * (base_w / 2 - 4), 0, -1]) cylinder(d = screw_d, h = base_t + 2);
        translate([0, 0, -1]) cylinder(d = wire_hole, h = base_t + 2);
    }
}

module riser_post() {
    difference() {
        translate([-riser / 2, -riser / 2, base_t - 0.01]) cube([riser, riser, riser_h + 0.02]);
        translate([-channel / 2, -channel / 2, 0]) cube([channel, channel, head_z + 1]);
    }
}

module head() {
    difference() {
        translate([-head_w / 2, -head_d / 2, head_z]) cube([head_w, head_d, head_h]);
        // the hollow inside, open at the back (+Y) for the LEDs' legs and the cover
        translate([-head_w / 2 + wall, -head_d / 2 + wall, head_z + wall])
            cube([head_w - 2 * wall, head_d, head_h - 2 * wall]);
        // the wire channel from the riser into the head
        translate([-channel / 2, -channel / 2, head_z - 1]) cube([channel, channel, wall + 2]);
        for (i = [0 : count - 1]) {
            // LED holes through the front (-Y) wall
            translate([led_x(i), -head_d / 2 - 1, led_z]) rotate([-90, 0, 0]) cylinder(d = led_d + led_clear, h = wall + 2);
            // counterbore for the LED's rim, from inside
            translate([led_x(i), -head_d / 2 + wall - flange_h + 0.01, led_z]) rotate([-90, 0, 0])
                cylinder(d = flange_d + led_clear, h = flange_h + 0.02);
            // the light's number under it, on the front face
            translate([led_x(i), -head_d / 2 + engrave - 0.01, head_z + 1.0]) rotate([90, 0, 0])
                linear_extrude(engrave + 0.02) text(str(i + 1), size = 2.2, halign = "center", valign = "bottom");
        }
        if (label != "")
            translate([0, 0, head_z + head_h - engrave + 0.01]) linear_extrude(engrave + 0.02)
                text(label, size = 4, halign = "center", valign = "center");
    }
}

module body() {
    base();
    riser_post();
    head();
}

// The cover fills the back opening of the head. The wires leave through the riser, not the cover.
module cover() {
    w = head_w - 2 * wall - 2 * fit;
    h = head_h - 2 * wall - 2 * fit;
    translate([-w / 2, -h / 2, 0]) cube([w, h, cover_t]);                     // plug
    translate([-head_w / 2, -head_h / 2, 0]) cube([head_w, head_h, 0.8]);       // outer lip
}

if (part == "body") {
    body();
} else if (part == "cover") {
    cover();
} else {
    body();
    translate([0, base_d / 2 + head_h / 2 + 6, 0]) cover();
}

echo(str("LED centre height above the table: ", led_z, " mm; head ", head_w, " x ", head_d, " x ", head_h, " mm"));
