# Full layout: turnout nodes (proposed)

**Status: proposal, 2026-12-16. Not built and not approved.** This page sets out how the full layout
(a loop of about 100 ft) could be controlled and wired with a small microcontroller node at each
turnout, instead of running every servo, relay, LED, detector and reader wire back to one board. The test oval ([installation.md](installation.md)) stays as it is.

Printable version: [KITT full layout wiring page](https://claude.ai/artifact/QH7g62MkLHLEqJwTYLxR38).

## Overview

![Full layout, proposed: example track plan with turnouts T1 to T4, each with a node, servo, frog relay, signal LEDs and the BD20s of the blocks next to it; B6 as the fridge and elevator service block; track bus, CAN bus and 12 V accessory bus](img/full-layout-nodes.svg)

The track plan is an example: the test oval layout (two bypasses, four turnouts, blocks B1 to B6)
stretched to full length, with B6 on the south bypass as the fridge and elevator service block. That
block is a black box until it is designed. **TO CONFIRM: the full layout track plan.** Each turnout
on the real plan gets its own node, and each block's BD20 is read by the node nearest it. Which node
reads which BD20 is an example.

| Level | Equipment | Role |
|---|---|---|
| 1 | Raspberry Pi 5 | Governs the system. Authorizes moves; never drives motors, servos or relays directly |
| 2 | EX-CSB1 command station | Drives the trains, track power and turnouts. Sends turnout commands as DCC on the rails |
| 2 | Arduino Mega | Sensor hub and CAN gateway. Collects node reports over CAN and passes them to the Pi over USB |
| 3 | Turnout nodes | One at each turnout, beside it under the table. Takes the turnout command and operates that turnout's servo, frog relay and signal LEDs; reads the BD20s of the blocks next to it, and any IR foul sensor or RFID reader there. A long block with no turnout near it gets a node of the same kind |
| 3 | Service block (B6) | Fridge and elevator, with their own nodes and BD20. A black box until it is designed. The repo already plans ESP32 controllers for the lift, fridge and elevator (`hardware/wiring/inventory.toml`, `firmware/README.md`) |

The Pi connects to the CSB1 and to the Mega over USB, each through a USB isolator.

## Turnout authority

The EX-CSB1 stays the only authority for track power and turnouts, as the safety rules in
`CLAUDE.md` require. Each turnout node acts as a DCC accessory decoder: it reads the DCC signal from its
own rails through an optoisolator, and moves its turnout when the CSB1 sends a command for it.
Turnout commands need no wire of their own, and EX-RAIL keeps working with the Pi or the Mega offline.

Each turnout node also refuses to throw a turnout while that turnout's IR foul sensor reads fouled, so
the foul check is enforced at the turnout.

The alternative, where the Mega commands the turnout nodes over CAN, makes the Mega the turnout
authority and stops the turnouts when the Mega or the Pi is offline. It needs the owner's approval
and a change to the safety rules. **TO CONFIRM: which approach is used.**

## Why this approach

- **Turnout commands on the rails.** An Arduino Nano running the
  [NmraDcc](https://github.com/mrrwa/NmraDcc) library is a common, proven DCC accessory decoder for
  servos, relays and LEDs. It reads the DCC signal already on the track, so turnout commands need no
  extra wiring and the CSB1 stays the turnout authority.
- **Sensor reports on CAN.** DCC accessory commands are one-way, so BD20 readings need their own path
  back. CAN is what the NMRA LCC and [MERG CBUS](https://merg.org.uk/resources/cbus2) layout buses
  use: 125 kbit/s, good for about 300 m
  ([OpenLCB CAN physical layer](https://openlcb.sourceforge.net/trunk/srpdrafts/CanPhysicalTN_201107.pdf)),
  terminated at the two ends only, with short stubs to each node.
- **Not I2C.** DCC-EX connects remote sensors over I2C
  ([DCC-EX I/O and HAL](https://dcc-ex.com/reference/developers/hal-config.html)). At 100 ft that
  needs bus extenders, and the common extender chip is listed as discontinued by
  [NXP](https://www.nxp.com/products/P82B715PN). It also puts field wiring on the CSB1.
- **Not a central detector panel.** Running every block feeder back to one board near the CSB1 makes
  100 ft feeder runs, with voltage drop that can stop the short protection tripping.

## Buses

| Bus | Route | Notes |
|---|---|---|
| Track bus (red, black) | CSB1 to the block feeders, around the layout | 12 to 14 AWG; 20 to 22 AWG feeders. Each block keeps its own gaps, feeders and one BD20 on the red feeder, read by the local node |
| CAN bus | Mega to every node, one chain | Cat5e, node to node, never a star or branches. 120 Ω terminator at the two ends only. Isolated CAN transceiver at each node. See [CAN bus cabling](#can-bus-cabling) |
| 12 V accessory bus and 0 V | 12 V supply to every node | Each node has its own 12 V to 5 V regulator for the node, servos, relays and LEDs. Wire size TO CONFIRM |

The buses are open lines, not closed rings. I2C (used on the test oval for the servo driver and the
MCP23017) only reaches a few feet, so on the full layout it stays inside a node.

## CAN bus cabling

- **Cable:** Cat5e, one cable with four twisted pairs. Wires land in screw terminals at each node;
  RJ45 jacks are optional.
- **One chain:** the cable runs node to node, from the Mega through every node to the last one.
  Never a star or branches.
- **Termination:** a 120 Ω resistor across CAN-H and CAN-L at the two far ends of the chain only.
- **Workmanship:** keep the blue pair twisted to within about 1 cm of the terminal. Label each cable
  end with the node it goes to.
- **No power on the Cat5e:** it is for CAN, ground and low-current signals only. The 12 V accessory
  power runs on its own heavier wire.
- **Isolated CAN transceiver at each node,** so a fault at one node does not travel along the bus to
  the others (the 2026-12-15 surge travelled over USB). Common MCP2515 boards are usually not
  isolated: check when buying. TO CONFIRM: transceiver model and bit rate.

Colour rule, the same at every node:

| Wire | Use |
|---|---|
| Blue | CAN-H |
| White/blue | CAN-L |
| Brown and white/brown | Ground (both together) |
| Orange and green pairs | Spare, left unconnected |

## Commissioning and maintenance: CAN bus check

With power off, a meter across CAN-H and CAN-L reads about 60 Ω (the two 120 Ω terminators in
parallel). Any other reading means a terminator is missing or extra.

- **Commissioning:** do the bus check before the first power-up of the chain, after the bench test of
  the Mega and two nodes on 100 ft of Cat5e.
- **Maintenance:** repeat the bus check after any change to the CAN wiring: a node added, moved or
  replaced, or a cable re-terminated.

## Turnout node

![Turnout node, proposed: DCC input, BD20s, IR foul sensors and RFID reader in; servo, frog relay and signal LEDs out; isolated CAN transceiver and 12 V to 5 V regulator](img/turnout-node.svg)

- Board: Arduino Nano-class. TO CONFIRM: model.
- Frog relays follow the test oval rule: COM to the frog, NO and NC to the block feeders on the track
  side of that block's BD20.
- Each node sends a heartbeat on the CAN bus. If a node goes silent, the Mega marks every sensor on
  that node UNKNOWN, and KITT treats UNKNOWN as occupied.

## Role of the Mega

- It is the buffer between the layout wiring and the Pi: the CAN bus and every node connect to the
  Mega, which reaches the Pi through a USB isolator.
- It keeps the existing serial interface: the Mega turns CAN reports into the `OCC` and `TAG` lines
  that `mega_feed` and the occupancy engine already read on `/dev/ttyACM0`.
- It watches node heartbeats in real time.
- It can also be the node for anything wired near the Pi.

The Pi could join the CAN bus directly with an isolated CAN interface and drop the Mega. That puts
the Pi on the layout's field bus and needs `mega_feed` rewritten. Decide once the nodes are proven.

## Open items

- Turnout authority (above).
- The full layout track plan, and so the number of turnout nodes and which blocks each node reads.
- The service block design: fridge, elevator and lift, and whether their nodes are the planned ESP32
  controllers.
- The current owner rule puts all sensor and light work on the Mega (`hardware/wiring/inventory.toml`).
  This design moves it to the nodes, so it needs the owner's OK.
- Node board model, isolated CAN transceiver model, CAN bit rate and message format.
- 12 V supply size, bus wire size and the common ground point.
- Booster need for the full layout.
- Whether DCC-EX can talk to CAN nodes directly. This design does not rely on it.
