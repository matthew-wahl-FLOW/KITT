// Board outlines and mounting holes for the block hut.
// Every number here comes from the maker's drawing or board file (sources per board).
// Units: mm. Origin: the board's lower-left corner seen from the top, x along the long edge.
// Each board's USB connector is on its x = 0 edge.
// The PCA9685 servo/light boards will be added here once their exact model and drawing are known
// (owner question Q8); nothing is guessed.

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

// Board record: [length, width, pcb, hole_d, holes, usb keep-out [[x0,y0],[x1,y1]]]
function board(name) =
    name == "mega"       ? [MEGA_L, MEGA_W, MEGA_PCB, MEGA_HOLE_D, MEGA_HOLES, MEGA_USB] :
    name == "nano_every" ? [NANO_L, NANO_W, NANO_PCB, NANO_HOLE_D, NANO_HOLES,
                            [[-NANO_USB_OVERHANG, 4], [6, NANO_W - 4]]] :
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
