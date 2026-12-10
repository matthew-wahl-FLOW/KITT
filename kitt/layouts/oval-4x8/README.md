# 4' x 8' oval layout

Generated from this description: *an oval on a 4' x 8' table with the curves as separate
blocks. Both straightaways have a pair of turnouts with a bypass. The track inside the
turnouts is isolated on both sides.*

![Track plan](track-plan.svg)

This is a plan, not the flashed configuration. `kitt/ex-csb1/myAutomation.ino` is still the
sketch on the CSB1 and is unchanged.

## Files

| File | What it is |
|---|---|
| `track-plan.svg` | To-scale plan (6 px = 1 inch) with blocks, turnouts, gaps and a signal lamp at each block entrance |
| `myAutomation.ino` | Candidate EX-RAIL definitions: 6 blocks, 4 turnouts, 4 alignment routes |
| `map.toml` | Dispatch map for those blocks, cross-checked against the candidate sketch |
| `diagram.toml` | Text drawing for the KITT Link Monitor's track diagram ([docs](../../../docs/link-monitor.md#locomotives-and-the-path-ahead)) |
| `block_signals.toml` | Draft layout for the block signal controller: how blocks and turnouts join, the signal heads and the drivers. The Link Monitor follows the connections in this file to show a loco's path ahead |

Check the map against the sketch (no hardware):

```bash
python3 -m services.pi_services.dispatch_map --map kitt/layouts/oval-4x8/map.toml --sketch kitt/layouts/oval-4x8/myAutomation.ino
```

## Assumptions

- **HO scale, 22" radius curves** (confirmed 2026-12-09). Curve centres 46" apart, so each
  straight is about 46" long, with roughly 2" between the track centre line and the table edge.

Still to check against the real table and turnouts:

- **Bypasses on the inside** of each straight at 2" track centres. With #4 or #5 turnouts about
  9" long, the isolated sections between the turnouts are about 22" long, enough for one
  short loco or a loco and a car or two. Measure your loco 6313 and train before cutting gaps.
- **"Isolated on both sides"** is read as gaps in **both rails** at **both ends** of the main
  and the bypass between each turnout pair. That isolates both tracks of each straight.
- **Turnouts belong to the curve blocks.** The gaps are just past each turnout frog, on the
  straight side, so each turnout and its short leads are wired with the adjacent curve.

## Blocks

| Block | EX-RAIL alias | ID | Track |
|---|---|---|---|
| B1 | `BLOCK_WEST_CURVE` | 1 | West curve, turnouts T1 and T4 |
| B2 | `BLOCK_EAST_CURVE` | 2 | East curve, turnouts T2 and T3 |
| B3 | `BLOCK_NORTH_MAIN` | 3 | North straight, main track between T1 and T2 |
| B4 | `BLOCK_NORTH_BYPASS` | 4 | North straight, bypass between T1 and T2 |
| B5 | `BLOCK_SOUTH_MAIN` | 5 | South straight, main track between T4 and T3 |
| B6 | `BLOCK_SOUTH_BYPASS` | 6 | South straight, bypass between T4 and T3 |

## Turnouts and routes

| Turnout | ID | Closed | Thrown |
|---|---|---|---|
| T1 north-west | 1 | north main | north bypass |
| T2 north-east | 2 | north main | north bypass |
| T3 south-east | 3 | south main | south bypass |
| T4 south-west | 4 | south main | south bypass |

The routes set both turnouts of one straight together, so a train cannot enter a bypass that
the far turnout does not lead out of:

| Route | Sets |
|---|---|
| 11 | North straight: main (CLOSE T1, T2) |
| 12 | North straight: bypass (THROW T1, T2) |
| 13 | South straight: main (CLOSE T4, T3) |
| 14 | South straight: bypass (THROW T4, T3) |

The turnouts are `VIRTUAL_TURNOUT` placeholders, so flashing this would move nothing. Replace
each with the real definition (`TURNOUT` for a DCC accessory decoder, `SERVO_TURNOUT` or
`PIN_TURNOUT`) once the turnout hardware is chosen.

## Insulated gaps (16)

Both rails at each position:

| Straight | Track | West end (after T1 or T4) | East end (before T2 or T3) |
|---|---|---|---|
| North | main | 2 gaps | 2 gaps |
| North | bypass | 2 gaps | 2 gaps |
| South | main | 2 gaps | 2 gaps |
| South | bypass | 2 gaps | 2 gaps |

With these 16 gaps the two curve blocks are also separated from each other: every path from
B1 to B2 passes through one of the isolated straight sections.

- Each block gets its own feed from the CSB1 track output. With a detector per block (for
  example an NCE BD20 on one rail's feed), the block shows occupancy.
- With power-routing (live) frogs, gaps just past each frog are needed anyway, so these gaps
  can double as the frog gaps.
- A loco bridging a gap between blocks is normal in DCC: all blocks carry the same DCC signal.
  The gaps are for detection and isolation, not for stopping trains by cutting power.

## Not done yet

- **Occupancy sensors.** No block has a detector VPIN, so the map leaves `occupancy_sensor`
  unset and the dispatcher refuses any live move through these blocks.
- **Targets.** The map has none: the candidate sketch has no route that moves a train.
- **Lap test.** The candidate sketch has no ROUTE 101 / SEQUENCE 201. Merge those in (with
  `BLOCK_MAIN_LOOP` replaced by the blocks a lap passes through) before flashing anything
  built from this file.
- **Programming track.** A 1 ft piece at the exact centre of the table, drawn parallel to the
  straights (orientation assumed). It is not connected to the oval.
- **Signal lamps.** The plan shows where the 12 block-entrance lamps go (grey here; the Link
  Monitor lights them). The lamp hardware is not done. The block signal controller's layout for this
  oval is a draft in `block_signals.toml`, and the Link Monitor reads its connections from there.
- Live tests on the full-size layout need two people and e-stop access; on the test track,
  one person.
