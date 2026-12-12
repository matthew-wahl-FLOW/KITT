# Test table wiring: as-is picture and routing proposal

Status 2026-12-12: **proposal for the owner's review. Do not wire from it.** Every route is drawn on the
4' x 8' plan (`kitt/layouts/oval-4x8`), not on the real table. Nothing has been measured.

- Drawing and wire list: [`hardware/wiring/test-table-routing.svg`](../hardware/wiring/test-table-routing.svg)
- Data: [`hardware/wiring/test-table-routing.toml`](../hardware/wiring/test-table-routing.toml)
- Check and redraw: `python3 -m services.pi_services.table_routing [--write]`

The owner's brief (2026-12-12): manage the real test table wiring with the other sessions. The wiring
lies on the table top for easy review and change. Suggest routing. The central control enclosure sits
inside the test table on the west curve.

## 1. What is known now

| Fact | Source | Status |
|---|---|---|
| Black = outside (longer) rail, red = inside rail | owner, 2026-12-10 | known |
| Only the black wire passes through the BD20 | owner, 2026-12-10 | known |
| Inside rails of T1 and T4 are cut (gapped) | owner, 2026-12-10 | known |
| B1 black rail already gapped at both ends | owner, 2026-12-10 | known |
| B1's BD20 is not wired right now | owner, 2026-12-11 | known |
| B5 shorts with T3/T4 closed, B6 with T3/T4 thrown | owner, reported 2026-12-10/11 | not confirmed fixed |
| One Mega 2560 holds every sensor and light | owner rule | known |
| Turnout servos run from a PCA9685 on the Mega's I2C (Mini Maestro dropped) | owner, 2026-12-12 | known; breakout model, servo model and supply not known |
| Control enclosure inside the west curve | owner, 2026-12-12 | known; size and position not known |
| HO, 22" radius curves | owner, 2026-12-09 | known |
| Table size 4' x 8', 16 gaps, prog track at table centre | the plan only | **not known** |
| Feeder positions, gauges, colours, lengths | - | **not known** |
| Whether B1's red rail has its own feed | - | **not known** |

Cirkitt's pin-level model (`hardware/wiring/test-track.toml`) has six wires (W001-W006), all
placeholders. Cirkitt PRs 96 and 98 (open) place the Mega, BD20, temperature bar and lamp; this proposal
leaves those files alone.

## 2. Proposed routing

Groups, each in its own labelled clip or channel: **DCC** (red), **logic** (blue), **servo** (orange),
**power entry** (green), **USB** (purple). The drawing colours are for the drawing only.

1. **Everything starts at the enclosure, one downspout per group.** The Central Control Enclosure's draft
   (494 x 287 mm, long side east-west, east edge where T1/T4 start, front facing south; not yet confirmed
   by the owner) has U-channel downspouts to table level. Proposed use: the east downspout carries DCC
   (track bus); the rear downspouts carry logic (230 mm from the west end), servo (360 mm) and B1's feed
   (40 mm); the power bar cord leaves at the rear-west corner. USB, the 12 V fan, EPICAC, the Pi temp bar
   and the track-power lamp stay inside the box (the lights are on its tower front).
2. **All BD20s inside the enclosure** (owner's call; the enclosure has a spare bay of about 96 x 90 mm in
   its front-east corner). The CSB1's track A goes to a DCC distribution strip. Each block's
   black wire passes through its own BD20's sense hole and runs home to its block; one red common runs
   with each trunk. Detector logic then never leaves the box, and a BD20 can be checked without crawling
   round the table. (The alternative, a BD20 beside each block with a logic lead back to the Mega, adds
   six logic runs crossing DCC.)
3. **DCC trunks run 3" inside the inner track** (north trunk at y 5.5", south at y 39"), splitting at
   x 40" from the run out of the east downspout, so feeder drops stay a few inches long. 16 AWG
   red/black, the heaviest the CSB1 terminals take: every run stays under 0.25 V drop per conductor at
   the CSB1's 5 A trip (worst: the B2 spur, 2.5 m, 0.16 V). Nine conductors share the downspout.
4. **Logic spine** (y 11"), with a branch at right angles to each turnout's frog end for the
   IR foul sensor, turnout stop light and the block-entrance signals there. 22 AWG.
5. **Servo spine beside it** (y 14"), one 3-wire extension per turnout. 22 AWG. The spines are routes, not cables: every
   cable tied along a spine counts toward its derating (four servo leads = 8 current-carrying conductors
   together at the enclosure, so 22 AWG is good for 2.28 A per conductor there, not 3 A). The bundle factors are
   provisional: `cirkitt_wire.py` marks them unconfirmed (MIL-W-5088 via a secondary source).
6. **DCC and low voltage stay 3" apart** where they run alongside, and **cross only at right angles**.
   The checker enforces both on the drawing.
7. **4" service loop at each end** of every run. Label both ends (Equipment Tags session's labels).
8. **Board power** (owner go-ahead, 2026-12-12). Every Arduino gets its own supply, on the same power bar as
   the CSB1's: the Mega's feeds its barrel/VIN or 5 V input (`P-MEGA`; the owner confirms which and the
   supply before buying). USB to the Mega becomes data only once the swap is done; until then it is still
   power and data. The swap is a hardware step that needs the owner's yes. The PCA9685 servo and LED
   driver boards share their own 5 V supply on their V+ terminal (`P-5V`), never the Mega's regulator.
   These runs stay inside the enclosure, with the other low-voltage power, apart from DCC.

The checks use Cirkitt's own gauge table and thresholds (`cirkitt_wire`, `cirkitt_wirechecks`). Where a
current is not known (logic, servos), the check says how much the run could carry instead of guessing:
for example the longest logic branch (2.2 m of 22 AWG) can carry 0.64 A before a 1.5% drop on 5 V.

## 3. B5/B6 shorts and the feeders (not confirmed)

The reported pattern is that **whichever south track is lined up shorts**. That fits power-routing
(live-frog) turnouts: the lined-up track takes polarity through the frog at each end, so a feeder with red
and black swapped, or a missing gap at T3 (only T1 and T4 are recorded as gapped), puts opposite polarity
on the same rail. This is a hypothesis from the description only. The photos of T3 and T4 below would
settle it. Until then, no feeder is proposed beyond what the plan shows, and B5/B6 feeders need gaps at
both ends (both rails) if they are to have their own BD20s.

## 4. What I need from the owner

References, not choices:

1. **Photos**: the whole table top from above; close-ups of T1-T4 showing the gaps and any feeders;
   how wires cross the track today; the underside if anything goes through the table.
2. **A sketch with dimensions**: table length and width, the enclosure's size and place on the west curve,
   and where the power outlet is (which side power enters).
3. **Turnout make and model** (live/power-routing frog or insulated frog).
4. **Wire on hand**: a photo of the spools or labels (gauge, colour).
5. **Servo model and which PCA9685 breakout**, if the Turnout Servos session doesn't have them.
6. Is the 1 ft programming track on this table?
7. **BD20s and a DCC strip in the enclosure's spare bay:** yes or no. If yes, the BD20's size (a photo
   with a ruler) so the enclosure can fit six.

Once the photos and sketch arrive, the paths are redrawn from them, each run the owner confirms becomes
`known`, and the confirmed runs go into Cirkitt's wiring model (`test-track.toml`) in a PR coordinated
with Cirkitt Designer. Printable labelled clips follow, matched to the enclosure's downspouts (U-channel about 16 mm wide with
snap-on covers), one colour per group.
