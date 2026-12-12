// Look options for the three-head turnout signal (pictures only, not print files).
//   look = "B": stacked. Points head on top facing one way; main head (upper) and siding head
//               (lower) stacked on the other face, like a two-head railway home signal.
//   look = "C": separate. A mast with the points head only, plus a low dwarf head beside each leg.
// Look A (heads M and S side by side) is turnout_signal.scad's own assembly.
include <turnout_signal.scad>
part = "none";
look = "B";

module led_set(x0, yface, zbase, s) {
    cols = ["red", "gold", "lime"];
    for (i = [0 : 2]) color(cols[i]) translate([x0, s * yface, zbase + lens_z(i)])
        rotate([s > 0 ? -90 : 90, 0, 0]) {
            cylinder(d = led_d, h = lens_out - led_d / 2);
            translate([0, 0, lens_out - led_d / 2]) sphere(d = led_d);
        }
}
module base_and_mast(extra) {
    color("dimgray") footing();
    color("slategray") translate([0, 0, plate_t + cap_lift]) cap();
    color("darkgray") translate([0, 0, plate_t + cap_lift + cap_h - mast_in_cap]) cylinder(d = mast_od, h = mast_len + extra);
}
mz = plate_t + cap_lift + cap_h - mast_in_cap;

if (look == "B") {
    extra = head_h + 2;
    base_and_mast(extra);
    top = mz + mast_len + extra - mast_in_head;
    low = mz + mast_len - mast_in_head;
    translate([0, 0, top]) rotate([0, 0, -90]) {
        color("black") shell(1); led_set(0, shell_d, 0, 1);            // P
        color("black") mirror([0, 1, 0]) shell(1); led_set(0, shell_d, 0, -1);   // M (upper)
    }
    translate([0, 0, low]) rotate([0, 0, -90]) {
        color("black") translate([-head_w / 2, 0, 0]) cube([head_w, shell_d, head_h]);  // plain back
        color("black") mirror([0, 1, 0]) shell(1); led_set(0, shell_d, 0, -1);   // S (lower)
    }
}
if (look == "C") {
    base_and_mast(0);
    hz = mz + mast_len - mast_in_head;
    translate([0, 0, hz]) rotate([0, 0, -90]) {
        color("black") shell(1); led_set(0, shell_d, 0, 1);
        color("black") translate([-head_w / 2, -shell_d, 0]) cube([head_w, shell_d, head_h]);
    }
    // two dwarf heads on low plinths, one beside each leg, facing the legs (-x)
    for (dy = [-14, 14]) translate([-16, dy, 0]) {
        color("slategray") translate([-6, -5, 0]) cube([12, 10, 4]);
        translate([0, 0, 4 - sock_h]) rotate([0, 0, -90]) {
            color("black") mirror([0, 1, 0]) shell(1); led_set(0, shell_d, 0, -1);
            color("black") translate([-head_w / 2, 0, sock_h]) cube([head_w, 2, head_h - sock_h]);
        }
    }
}
