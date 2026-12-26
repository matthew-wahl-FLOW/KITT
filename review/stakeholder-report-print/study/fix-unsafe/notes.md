# Repair of the unsafe cases: work notes (simulation only)

Nothing was measured on a real layout. The night shift was only read. Nothing is installed: page and planner in use are unchanged.

## Files
- `patch_map.py in.html out.html`: repairs of the map page. `index.html` = the repaired page. `before.html` = `map-live/index.html`, md5 24bea4a3.
- `patch_study.py variants_in.py variants_out.py`: repairs of `optimization/variants.py` (study layouts and Creston turn; not in the page).
- `traffic_planner.py`: repaired full copy. `tests/unit/test_traffic_planner_turn_round.py`: new unit tests.
- `variants_repaired.py`: variants.py with patch_study.
- `sim-before`: logic of the page as tested by the night shift. `sim-page`: with patch_map only. `sim-after`: with both patches (called `sim-end2` in the result files). Made by `mapkit*/adopt_map.py`.
- `replay.mjs`, `trace.mjs`, `at.mjs`, `moves.mjs`, `ways.mjs`, `rest.mjs`, `offown.mjs`: replays of map cases, whole and step by step.
- `flips.mjs`: changes the phase 40 times per run. `sweep.mjs`: random runs. `times.mjs`: beer times.
- `replay_planner.py`, `hist_planner.py`, `sweep_planner.py`: the same for the planner. `fixed/planner`: planner folder with the repair.
- `six*`: six-beer trains of the hatch study. `replay/`: results.

## Unsafe, map: one cause, 11 cases
- When Phase 3 starts, the planner takes over from the simple running (`settle`); on the way back `setPhase` does the reverse.
- At that moment a train kept only the track it needs to brake. A turnout group could be cut in half.
- The signal in front of the moving train went back to red, and the way behind it could change. The train passed the red signal.
- 5710476 is the same: the train stopped dead at the change, 5 units too far, and was counted when it left.
- Repair: a group is kept whole, and the new way has to run over it.

## Unsafe, planner: one cause, 3 cases
- A beer train is asked to run the other end first only when it is clear of the turnouts. That was checked once.
- Right after a turn it was asked to turn back. The next report showed it on the turnout detector. The request stood for up to 50 s and was carried out.
- Repair: `_clear` is asked at every report while the request stands; otherwise the request is taken back.

## Beer never arrives
- Page: three trains on the wellness loop. The limit of two was not checked when a train is put on the track (5710065, 5711143), nor when it sets the loop turnout aside from further back than N1 (5910145, six-beer jam of the hatch study).
- Study code: a beer train that made the Creston turn drove off against the others when it could not turn back.
- Study code: a train past the loading stop at Creston was held there for ever (5912269).

## Long train never moves
- Study code. Without siding NS a long train was sent to rest in NS (5310017). All 208 saved cases are on layouts without NS or SS.
- A resting place that is not built: with NS or SS missing the long trains now do not take turns resting; they keep running laps.

## Program error (study code)
- A passing train handed track to a beer train that was already off the track (5510217, 5912181). Repaired. 5910527 is a different error, not repaired.

## Results (simulated)
- All 11 unsafe map cases: fault before, none after, on the page alone (`final/unsafe-page.txt`) and with both patches (`final/unsafe-both.txt`).
- All 3 unsafe planner cases: fault before, all orders delivered after (`replay/a-*.txt`).
- Phase changed 40 times per run: before 16 signal faults in 8200 changes, after 0 in 3280 (final build).
- Same 111 random runs (seeds from map-stress-4): before 10 x long train, 1 x beer; after none.
- Same 54 planner runs: no class changed. 10 orders that never arrive are still there.
- Phase 2, 160 runs, 800 beers: middle 251 s before, 252 s after; slow tenth 735 s before, 648 s after; FREIGHT-01 217 m per hour before, 185 after.
- Six-beer trains, 80 runs: 1 jam before, 0 after.
- Planner unit tests: 82 pass (77 there before, 5 new). The new ones fail on the old planner.
- In 21 runs PASS-01 was missing at 9 checks after a phase change, before 6: it waits until the planner has taken over.

## Open
- Short leg layout (study only): jams of beer trains at N2 and the short leg remain (5310435, 5510561). Cause not established. The other seven saved cases were not finished.
- Planner: orders that never arrive (about 4 % of runs with today's search) not looked at.
- 5710185 (does not end within its time limit) and 5910527 not looked at.
- Seen in the planner replays: a beer train is asked to turn back right after a turn. Now harmless, but it costs up to 50 s each time.
- Next: review, then `patch_map.py` on the page in use, `variants_repaired.py` to `optimization/`, and the planner file with its test to a branch. Then rebuild the night shift engine so that it tests the new version.

# Proof runs (second helper), folder `verify/`
- `build.py` makes the simulators again from `before.html` and the repaired page. `raw-*` = the page alone. `track-*`, `blocks-*` = the page after a click on one of its two proposals; both still fit the repaired page. `study-*` = with the layout switches, equal to `sim-before` and `sim-after`.
- `jobs.py` writes the job lists, `pool.mjs <jobs> <out> <workers>` plays them and goes on where it stopped, `worker.mjs` plays one job.
- `planner.py` plays the random runs of the planner; `planner-old`, `planner-new` = fresh copies of the planner folder. Kind `sharp` = Phase 3 with a slow turn (50 s) in every run.
- Results in `verify/res/`. Seeds: map 7,900,000 to 7,905,119 (buttons), 7,910,000 to 7,911,059 (phase changes), 7,920,000 to 7,920,139 (times); planner 7,930,000 to 7,930,311 and 7,940,000 to 7,940,239.
- test_map.py on the repaired page: 6 of 6 good. Unit tests on the repaired planner: 82 of 82.
- FREIGHT-01 covers less distance in Phase 2 (measured with a counter in a copy of the page, copy deleted): the limit of two trains on the wellness loop holds it about 10 % of the time, mostly while one beer train is parked at loading and the other one runs round. Beers are not slower.
- `lost.mjs`: on a change from Phase 2 to Phase 1 FREIGHT-01 sometimes finds no room and then stays away until a person puts it back: old page 11 of 2400 changes, repaired page 6 of 2400. An old gap, not repaired.
- `verify/look.py unsafe|time|flips|stress|planner` prints the counts. `grid.py`: the moment of the planner fault, forced in every section and at every distance: old planner 288 of 640 on a turnout, repaired 0.
- Rest of `grid.py`: 20 of 640 touch JA, JB or JC. Those are plain joints inside one block, not turnouts. The simulated railway counts them as a fault because it wants exactly one piece of track under the train. The rule was left as it is.
- Seed 7,930,018: found by the proof, unsafe with the old planner, clean with the repaired one.
- The track proposal of the page (not decided) has program errors at phase changes, in the old page too (10 of 20 runs old, 8 of 59 new), and some runs that do not end within 900 s.

## Final counts of the proof (26 December 2026, simulated)
| Test | Old | Repaired |
|---|---|---|
| Saved unsafe map cases, 13 (11, and 6110759 and 6111153, found by the night shift since) | 13 unsafe | 0 |
| Saved unsafe planner cases, 3 | 3 unsafe | 0, all orders delivered |
| Page alone, phase changed 12,000 times in 300 runs | 22 signal faults | 0 |
| Random buttons on the map, 840 new runs | not played | 0 unsafe |
| Planner, 306 new runs (49, 41 and 216 in Phases 1, 2, 3) | 1 unsafe (7930018) | 0 unsafe |
| Planner fault forced, 640 places | 288 on a turnout | 0 |
| Planner unit tests | 77 of 77 | 82 of 82 |
| test_map.py | not played | 6 of 6 |

- 840 runs: page alone 420, with the study layouts 320, blocks proposal 50, track proposal 50. 4 runs of the track proposal did not end within 900 s and 1 stopped with a program error; the old page does the same on the same 5 seeds.
- Random buttons find this fault rarely (the night shift: about 1 in 500 runs), so the 12,000 phase changes are the stronger proof.
- Planner: in 305 of the 306 runs the new check never acted, so the run is the same with the old planner.
- Extra planner runs with a slow turn (7,940,000 and up): 135 played, 0 unsafe, stopped to free the processor.

| Beer times, page alone, same seeds | beers | mean, old / new | middle | slow tenth | FREIGHT-01 laps per h | PASS-01 laps per h |
|---|---|---|---|---|---|---|
| Phase 1 | 640 | 126 / 126 s | 100 / 100 s | 187 / 187 s | 18.2 / 18.2 | - |
| Phase 2 | 1600 | 350 / 322 s | 244 / 247 s | 701 / 636 s | 6.56 / 6.05 | - |
| Phase 2, two beer trains only | 800 | 355 / 319 s | 244 / 251 s | 727 / 624 s | 6.54 / 5.84 | - |
| Phase 3 | 797 | 369 / 369 s | 162 / 162 s | 894 / 894 s | 1.61 / 1.61 | 2.07 / 2.07 |

## Still open after the proof
- Orders that never arrive in the planner: 41 of 306 runs, 20 of 159 with today's search, 9 of 20 in Phase 2 with today's search. The "about 4 %" above is too low. The night shift has 149 of 1538 with today's search on the old planner.
- Page as drawn, Phase 3, seed 7900377: FREIGHT-01 and PASS-01 stand for 90 min without orders. The old page does the same. Cause not looked for.
- Study layout without SS, seed 7902210: PASS-01 stands for 90 min (old version: both long trains).
- FREIGHT-01 can stay away after a change to Phase 1 (`lost.mjs`), old and new.
- The planner file is not in the local copy of origin/main, so the merged version of pull request 288 could not be compared (no network). Compare before the pull request.
