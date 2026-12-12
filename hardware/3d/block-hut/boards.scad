// Board outlines and mounting holes for the block hut.
// Every number here comes from the maker's drawing or board file (sources per board).
// Units: mm. Origin: the board's lower-left corner seen from the top, x along the long edge.
// Each board's USB connector is on its x = 0 edge, except the Maestros, where it is on the
// top (y = max) edge as in Pololu's drawings.

// ---- Arduino Mega 2560 Rev3 ---------------------------------------------------------------
// Source: Arduino board file MEGA2560_Rev3e.brd (content.arduino.cc/assets/MEGA2560_Rev3e.zip):
// outline on layer 20, <hole> elements, packages PN61729 (USB-B, X2) and POWERSUPPLY_DC-21MM (X1).
MEGA_L      = 101.6;
MEGA_W      = 53.34;
MEGA_PCB    = 1.6;
MEGA_HOLE_D = 3.2;
MEGA_HOLES  = [[13.97, 2.54], [15.24, 50.8], [66.04, 7.62], [66.04, 35.56],
               [90.17, 50.8], [96.52, 2.54]];
// USB-B body: x -6.34 .. 9.41, y 32.20 .. 44.00 (overhangs the x = 0 edge by 6.34).
MEGA_USB    = [[-6.34, 32.20], [9.41, 44.00]];
// DC jack body: x -1.80 .. 11.68, y 3.30 .. 12.29.
MEGA_DC     = [[-1.80, 3.30], [11.68, 12.29]];

// ---- Arduino Nano Every (ABX00028) ---------------------------------------------------------
// Source: Arduino Nano Every datasheet, section 7.1 "Board Outline and Mounting Holes":
// 43.18 x 17.78, holes 1.65 dia, 1.27 from each edge (40.64 x 15.24 apart).
// The micro-USB overhang is not dimensioned in the datasheet; NANO_USB_OVERHANG is a keep-out
// allowance only (drawing scaled ~1.5 mm), not a measured value.
NANO_L      = 43.18;
NANO_W      = 17.78;
NANO_PCB    = 1.6;
NANO_HOLE_D = 1.65;
NANO_HOLES  = [[1.27, 1.27], [41.91, 1.27], [1.27, 16.51], [41.91, 16.51]];
NANO_USB_OVERHANG = 3.0;

// ---- Pololu Mini Maestro 12 (1352/1353) ------------------------------------------------------
// Source: Pololu dimension drawing usc03a, 2017-07-10 (pololu.com/file/0J1173):
// board 27.9 x 36.1 [1100 x 1420 mil], 2 holes 2.18 dia [86 mil] for #2 or M2 screws at
// (2.5, 2.5) and (27.9-12.7, 36.1-3.0) = [100,100] and [600,1300] mil.
// Mini-USB on the top edge, x 2.2 .. 10.1, overhanging to 36.8 overall.
// Heights above the PCB: USB 4.2, through-hole headers 8.5. PCB 1.57.
MM12_L      = 27.94;          // x, 1100 mil
MM12_W      = 36.07;          // y, 1420 mil
MM12_PCB    = 1.57;
MM12_HOLE_D = 2.18;
MM12_HOLES  = [[2.54, 2.54], [15.24, 33.02]];
MM12_USB    = [[2.2, 36.07], [10.1, 36.8]];
MM12_HEADER_H = 8.5;

// ---- Pololu Micro Maestro 6 (1350/1351) ------------------------------------------------------
// Source: Pololu dimension drawing usc02a, 2017-07-10 (pololu.com/file/0J1172):
// board 21.6 x 30.5 [850 x 1200 mil], 2 holes 2.18 dia at [100,1100] and [750,525] mil.
// Mini-USB on the top edge, overhanging to 31.2 [1230 mil]; USB 7.9 wide, 2.3 from the right edge.
MM6_L       = 21.59;          // 850 mil
MM6_W       = 30.48;          // 1200 mil
MM6_PCB     = 1.57;
MM6_HOLE_D  = 2.18;
MM6_HOLES   = [[2.54, 27.94], [19.05, 13.335]];
MM6_USB     = [[11.40, 30.48], [19.30, 31.24]];
MM6_HEADER_H = 8.5;

// Board record: [length, width, pcb, hole_d, holes, usb keep-out [[x0,y0],[x1,y1]]]
function board(name) =
    name == "mega"       ? [MEGA_L, MEGA_W, MEGA_PCB, MEGA_HOLE_D, MEGA_HOLES, MEGA_USB] :
    name == "nano_every" ? [NANO_L, NANO_W, NANO_PCB, NANO_HOLE_D, NANO_HOLES,
                            [[-NANO_USB_OVERHANG, 4], [6, NANO_W - 4]]] :
    name == "maestro12"  ? [MM12_L, MM12_W, MM12_PCB, MM12_HOLE_D, MM12_HOLES, MM12_USB] :
    name == "maestro6"   ? [MM6_L, MM6_W, MM6_PCB, MM6_HOLE_D, MM6_HOLES, MM6_USB] :
    undef;

// A flat stand-in for a board, for previews and fit checks (not printed).
module board_ghost(name) {
    b = board(name);
    color("darkgreen") difference() {
        cube([b[0], b[1], b[2]]);
        for (h = b[4]) translate([h[0], h[1], -1]) cylinder(d = b[3], h = b[2] + 2, $fn = 24);
    }
    u = b[5];
    color("silver") translate([u[0][0], u[0][1], b[2]]) cube([u[1][0] - u[0][0], u[1][1] - u[0][1], 4]);
}
