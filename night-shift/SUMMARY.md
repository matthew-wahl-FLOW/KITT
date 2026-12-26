# Night shift: summary

Written by a program, not by Claude, at **2026-12-26 21:41 UTC** (14:41 Vancouver).

- Sent to GitHub about every 3 hours. If this page is older than 7 hours, the night shift is off or has no connection.
- Everything here is **simulation**. Nothing goes live without a review.
- Every number belongs to the job named beside it. Details: `results/<job>.<version>.json`.

## Now

- Works on: **planner-stress-5** (150 of 1280 runs), **map-stress-5** (1202 of 3000 runs).
- Since the first start on 2026-12-25 23:50 UTC: 108328 cases, 347.0 hours of processor time, 5 starts, round 5 of the list.
- Uses 2 of 20 threads at the lowest priority; 14 GB of memory free; 0.1 GB on disk.
- Runs until 2027-01-04 07:59 UTC, then it ends by itself.

## Faults

- **Unsafe: 16.** Other (stuck, never ends, program error): 700.
- Unsafe: map-stress-3, case 5710242, version 2821fddc-97e9, found 2026-12-26 08:59 UTC, the same when repeated: yes.
- Unsafe: map-stress-3, case 5710476, version 2821fddc-97e9, found 2026-12-26 09:08 UTC, the same when repeated: yes.
- Unsafe: map-stress-3, case 5710568, version 2821fddc-97e9, found 2026-12-26 09:12 UTC, the same when repeated: yes.
- Unsafe: map-stress-3, case 5711405, version 2821fddc-97e9, found 2026-12-26 09:38 UTC, the same when repeated: yes.
- Unsafe: map-stress-3, case 5711480, version 2821fddc-97e9, found 2026-12-26 09:40 UTC, the same when repeated: yes.
- Unsafe: map-stress-4, case 5910213, version 2821fddc-97e9, found 2026-12-26 13:44 UTC, the same when repeated: yes.
- Unsafe: map-stress-4, case 5910672, version 2821fddc-97e9, found 2026-12-26 14:02 UTC, the same when repeated: yes.
- Unsafe: map-stress-4, case 5911195, version 2821fddc-97e9, found 2026-12-26 14:21 UTC, the same when repeated: yes.
- Unsafe: map-stress-4, case 5911465, version 2821fddc-97e9, found 2026-12-26 14:30 UTC, the same when repeated: yes.
- Unsafe: planner-stress-4, case 5800577, version 1c911a77-1210, found 2026-12-26 15:59 UTC, the same when repeated: yes.
- Unsafe: map-stress-5, case 6110759, version 2821fddc-97e9, found 2026-12-26 20:40 UTC, the same when repeated: yes.
- Unsafe: map-stress-5, case 6111153, version 2821fddc-97e9, found 2026-12-26 21:25 UTC, the same when repeated: yes.
- Lists and examples: `results/faults.json`.

## Results so far

### Stress test of the real planner (Python): random orders, faults, nonsense reports, wrong speeds, all direction mixes

- Job `planner-stress-5`, version `1c911a77-1210`: running, 150 of 1280 runs.
- 150 runs, 174 simulated hours, 1658 orders.
- Faults: 17 x an order never arrives (only with a smaller search or older rules than today) (11.3 %), 4 x an order never arrives (2.7 %). Unsafe: **0**.

### Stress test of the map logic: random buttons in all phases

- Job `map-stress-5`, version `2821fddc-97e9`: running, 1202 of 3000 runs.
- 1202 runs, 4257 simulated hours, 34255 orders.
- Faults: 2 x unsafe (0.2 %), 75 x a long train never moves again (6.2 %), 2 x a beer never arrives (0.2 %). Unsafe: **2**.

### Repeats old cases: same case, same version, same result

- Job `drift-4`, version `all`: finished (240 cases repeated), 240 of up to 240 cases.
- 240 of 240 old cases gave exactly the same result again.

### A day at the office, over and over: quiet mornings, busy evenings

- Job `compare-week-4`, version `2821fddc-97e9`: finished (the most runs that were planned (80 per set-up and kind of order)), round 80 of at most 80.
- Fastest so far: **no siding at C**. Unsafe runs: **0**.
- 2 beer trains, stops 30 s: middle 2.8 min, slow tenth 10.1 min, 3852 beers, long trains 22 scale km per hour, slower than the best by 0.9 % (-3.3 to 5.3 %), not a clear difference
- 1 beer train: middle 9.7 min, slow tenth 44.1 min, 3852 beers, long trains 23 scale km per hour, slower than the best by 236.0 % (202.5 to 273.3 %)
- 3 beer trains: middle 3.0 min, slow tenth 9.9 min, 3852 beers, long trains 21 scale km per hour, slower than the best by 0.2 % (-6.0 to 6.9 %), not a clear difference
- no siding at C: middle 2.7 min, slow tenth 10.2 min, 3852 beers, long trains 22 scale km per hour
- short leg: middle 2.5 min, slow tenth 10.5 min, 3852 beers, long trains 19 scale km per hour, slower than the best by 0.9 % (-4.4 to 6.4 %), not a clear difference

### Phase 2: one or two beer trains

- Job `compare-phase2-4`, version `2821fddc-97e9`: finished (more runs do not change the answer), round 40 of at most 320.
- Fastest so far: **2 beer trains**. Unsafe runs: **0**.
- 1 beer train: middle 23.1 min, slow tenth 67.9 min, 1874 beers, long trains 28 scale km per hour, not delivered 9, slower than the best by 78.2 % (53.4 to 107.1 %)
- 2 beer trains: middle 5.9 min, slow tenth 20.1 min, 1883 beers, long trains 21 scale km per hour

### 24 beers at once: trains with 1 to 6 beer cars

- Job `rush-24-4`, version `rush`: finished (the most runs that were planned (64 per set-up and kind of order)), round 64 of at most 64.
- Fastest so far: **3 trains, 5 cars, unloading takes all cans at once**. Unsafe runs: **0**.
- 2 trains, 1 car, lifts as designed: middle 41.3 min, slow tenth 74.3 min, 1536 beers, long trains 23 scale km per hour, slower than the best by 102.4 % (95.3 to 109.8 %)
- 2 trains, 1 car, unloading takes all cans at once: middle 41.3 min, slow tenth 74.3 min, 1536 beers, long trains 24 scale km per hour, slower than the best by 102.6 % (95.2 to 110.3 %)
- 2 trains, 2 cars, lifts as designed: middle 31.7 min, slow tenth 56.2 min, 1536 beers, long trains 21 scale km per hour, slower than the best by 56.4 % (51.5 to 61.3 %)
- 2 trains, 2 cars, unloading takes all cans at once: middle 27.9 min, slow tenth 49.0 min, 1536 beers, long trains 21 scale km per hour, slower than the best by 35.1 % (30.8 to 39.5 %)
- 2 trains, 3 cars, lifts as designed: middle 30.4 min, slow tenth 52.4 min, 1536 beers, long trains 17 scale km per hour, slower than the best by 42.2 % (37.6 to 46.9 %)
- 2 trains, 3 cars, unloading takes all cans at once: middle 25.0 min, slow tenth 42.8 min, 1536 beers, long trains 19 scale km per hour, slower than the best by 15.3 % (11.6 to 19.1 %)
- 2 trains, 4 cars, lifts as designed: middle 29.2 min, slow tenth 50.8 min, 1536 beers, long trains 17 scale km per hour, slower than the best by 38.2 % (33.0 to 43.6 %)
- 2 trains, 4 cars, unloading takes all cans at once: middle 23.6 min, slow tenth 41.2 min, 1536 beers, long trains 19 scale km per hour, slower than the best by 10.8 % (6.1 to 15.7 %)
- 2 trains, 5 cars, lifts as designed: middle 30.2 min, slow tenth 49.7 min, 1536 beers, long trains 14 scale km per hour, slower than the best by 37.0 % (31.4 to 42.8 %)
- 2 trains, 5 cars, unloading takes all cans at once: middle 23.3 min, slow tenth 39.0 min, 1536 beers, long trains 17 scale km per hour, slower than the best by 8.0 % (4.1 to 12.1 %)
- 2 trains, 6 cars, lifts as designed: middle 30.0 min, slow tenth 51.7 min, 1536 beers, long trains 14 scale km per hour, slower than the best by 36.9 % (31.3 to 42.6 %)
- 2 trains, 6 cars, unloading takes all cans at once: middle 24.2 min, slow tenth 39.6 min, 1536 beers, long trains 15 scale km per hour, slower than the best by 3.4 % (-0.7 to 7.8 %), not a clear difference
- 3 trains, 1 car, lifts as designed: middle 33.5 min, slow tenth 60.1 min, 1536 beers, long trains 20 scale km per hour, slower than the best by 66.3 % (59.9 to 73.0 %)
- 3 trains, 1 car, unloading takes all cans at once: middle 33.0 min, slow tenth 59.0 min, 1536 beers, long trains 21 scale km per hour, slower than the best by 65.3 % (58.5 to 72.3 %)
- 3 trains, 2 cars, lifts as designed: middle 27.0 min, slow tenth 47.4 min, 1536 beers, long trains 17 scale km per hour, slower than the best by 32.1 % (27.0 to 37.3 %)
- 3 trains, 2 cars, unloading takes all cans at once: middle 22.9 min, slow tenth 40.5 min, 1536 beers, long trains 18 scale km per hour, slower than the best by 12.9 % (8.2 to 17.8 %)
- 3 trains, 3 cars, lifts as designed: middle 26.2 min, slow tenth 46.2 min, 1536 beers, long trains 15 scale km per hour, slower than the best by 26.7 % (21.8 to 31.8 %)
- 3 trains, 3 cars, unloading takes all cans at once: middle 22.4 min, slow tenth 37.2 min, 1536 beers, long trains 17 scale km per hour, slower than the best by 1.2 % (-2.9 to 5.3 %), not a clear difference
- 3 trains, 4 cars, lifts as designed: middle 27.4 min, slow tenth 46.8 min, 1536 beers, long trains 14 scale km per hour, slower than the best by 25.3 % (19.1 to 31.8 %)
- 3 trains, 4 cars, unloading takes all cans at once: middle 22.4 min, slow tenth 38.1 min, 1536 beers, long trains 16 scale km per hour, slower than the best by 0.1 % (-4.6 to 5.1 %), not a clear difference
- 3 trains, 5 cars, lifts as designed: middle 28.1 min, slow tenth 49.8 min, 1536 beers, long trains 13 scale km per hour, slower than the best by 31.3 % (25.9 to 36.9 %)
- 3 trains, 5 cars, unloading takes all cans at once: middle 22.9 min, slow tenth 37.1 min, 1536 beers, long trains 14 scale km per hour
- 3 trains, 6 cars, lifts as designed: middle 30.2 min, slow tenth 52.9 min, 1536 beers, long trains 12 scale km per hour, slower than the best by 38.3 % (32.3 to 44.7 %)
- 3 trains, 6 cars, unloading takes all cans at once: middle 23.0 min, slow tenth 39.8 min, 1536 beers, long trains 13 scale km per hour, slower than the best by 0.1 % (-4.2 to 4.6 %), not a clear difference

### Trains that run slower or faster than the program believes

- Job `compare-speeds-4`, version `2821fddc-97e9`: finished (more runs do not change the answer), round 40 of at most 240.
- Fastest so far: **faster by up to 30 %**. Unsafe runs: **0**.
- as believed: middle 4.7 min, slow tenth 11.0 min, 973 beers, long trains 22 scale km per hour, slower than the best by 19.4 % (11.5 to 27.8 %)
- slower by up to 10 %: middle 8.8 min, slow tenth 31.8 min, 948 beers, long trains 24 scale km per hour, slower than the best by 121.0 % (90.0 to 157.0 %)
- faster by up to 10 %: middle 4.2 min, slow tenth 10.1 min, 973 beers, long trains 23 scale km per hour, slower than the best by 10.2 % (4.3 to 16.4 %)
- slower by up to 30 %: middle 12.8 min, slow tenth 46.8 min, 966 beers, long trains 21 scale km per hour, not delivered 1, slower than the best by 208.7 % (163.3 to 261.9 %)
- faster by up to 30 %: middle 3.7 min, slow tenth 9.1 min, 973 beers, long trains 25 scale km per hour
- mixed by up to 30 %: middle 8.7 min, slow tenth 25.7 min, 973 beers, long trains 20 scale km per hour, slower than the best by 109.0 % (84.4 to 136.8 %)

### Stops at the lifts of 20, 30 and 45 s

- Job `compare-stops-4`, version `2821fddc-97e9`: finished (more runs do not change the answer), round 40 of at most 240.
- Fastest so far: **20 s**. Unsafe runs: **0**.
- 20 s: middle 10.7 min, slow tenth 37.4 min, 1869 beers, long trains 22 scale km per hour
- 30 s: middle 13.3 min, slow tenth 43.3 min, 1869 beers, long trains 21 scale km per hour, slower than the best by 18.1 % (12.2 to 24.4 %)
- 45 s: middle 14.7 min, slow tenth 50.8 min, 1869 beers, long trains 20 scale km per hour, slower than the best by 39.1 % (30.8 to 47.9 %)

### Layouts of Phase 3 that are still in question

- Job `compare-layouts-4`, version `2821fddc-97e9`: finished (more runs do not change the answer), round 472 of at most 480.
- Fastest so far: **short leg**. Unsafe runs: **0**.
- as drawn: middle 3.7 min, slow tenth 11.0 min, 12681 beers, long trains 22 scale km per hour, slower than the best by 0.7 % (-1.1 to 2.5 %), not a clear difference
- no siding at C: middle 3.9 min, slow tenth 11.6 min, 12681 beers, long trains 22 scale km per hour, slower than the best by 2.2 % (0.2 to 4.2 %)
- short leg: middle 3.6 min, slow tenth 11.1 min, 12681 beers, long trains 20 scale km per hour
- no north siding: middle 5.3 min, slow tenth 13.8 min, 12681 beers, long trains 17 scale km per hour, slower than the best by 59.6 % (53.8 to 65.6 %)
- no south siding: middle 4.5 min, slow tenth 11.9 min, 12626 beers, long trains 21 scale km per hour, not delivered 4, slower than the best by 22.5 % (18.4 to 26.7 %)

### One, two or three beer trains in Phase 3

- Job `compare-trains-4`, version `2821fddc-97e9`: finished (more runs do not change the answer), round 40 of at most 320.
- Fastest so far: **3 beer trains**. Unsafe runs: **0**.
- 1 beer train: middle 31.2 min, slow tenth 89.0 min, 2372 beers, long trains 23 scale km per hour, not delivered 237, slower than the best by 170.4 % (136.8 to 208.8 %)
- 2 beer trains: middle 9.1 min, slow tenth 38.6 min, 2609 beers, long trains 21 scale km per hour, slower than the best by 11.1 % (3.1 to 19.8 %)
- 3 beer trains: middle 7.9 min, slow tenth 24.9 min, 2609 beers, long trains 19 scale km per hour

### Better settings for the dispatcher, layout: short leg

- Job `tune-leg-4`, version `study-ef8c7cc7`: finished (no more gain in 6 tries in a row), try 6 of at most 48, 6 in a row without gain (ends at 6).
- Best settings: **score 96.9** (95 % range 94.6 to 99.2), today = 100, lower is better. Beer times 97.0 (94.6 to 99.4), long trains run 101 % of today's laps. Checked on 288 cases that were not used for the search.
- Changed: avsid 20.9 (today 12), depth 12.0 (today 11), det 122.0 (today 60), roam 0 (today 1), wberth 0.0481 (today 0.03). Computing time per plan 19.8 ms (today 18.1 ms).

### Stress test of the real planner (Python): random orders, faults, nonsense reports, wrong speeds, all direction mixes

- Job `planner-stress-4`, version `1c911a77-1210`: finished (1280 runs), 1280 of 1280 runs.
- 1280 runs, 1431 simulated hours, 13825 orders.
- Faults: 1 x unsafe (0.1 %), 111 x an order never arrives (only with a smaller search or older rules than today) (8.7 %), 52 x an order never arrives (4.1 %). Unsafe: **1**.

### Phase 1, FREIGHT-01 against BEER-01: how long the freight train rests between two passes

- Job `compare-against-4`, version `2821fddc-97e9`: finished (more runs do not change the answer), round 40 of at most 480.
- Fastest so far: **rest 600 s**. Unsafe runs: **0**.
- rest 0 s: middle 1.9 min, slow tenth 5.1 min, 1074 beers, long trains 19 scale km per hour, slower than the best by 2.5 % (1.1 to 3.9 %)
- rest 60 s: middle 1.9 min, slow tenth 5.1 min, 1074 beers, long trains 19 scale km per hour, slower than the best by 2.5 % (1.1 to 3.9 %)
- rest 120 s: middle 2.0 min, slow tenth 5.1 min, 1074 beers, long trains 17 scale km per hour, slower than the best by 3.5 % (2.0 to 5.0 %)
- rest 300 s: middle 1.7 min, slow tenth 5.0 min, 1074 beers, long trains 10 scale km per hour, slower than the best by 1.0 % (-0.4 to 2.5 %), not a clear difference
- rest 600 s: middle 1.7 min, slow tenth 5.1 min, 1074 beers, long trains 6 scale km per hour

### Better settings for the dispatcher, layout: no siding at C

- Job `tune-noC-4`, version `study-ef8c7cc7`: finished (no more gain in 6 tries in a row), try 6 of at most 48, 6 in a row without gain (ends at 6).
- No better settings found so far (6 tries): today's dispatcher stays the best.

### Better settings for the dispatcher, layout: as drawn

- Job `tune-drawn-4`, version `study-ef8c7cc7`: finished (no more gain in 6 tries in a row), try 6 of at most 48, 6 in a row without gain (ends at 6).
- No better settings found so far (6 tries): today's dispatcher stays the best.

### Stress test of the map logic: random buttons in all phases

- Job `map-stress-4`, version `2821fddc-97e9`: finished (2400 runs), 2400 of 2400 runs.
- 2400 runs, 8528 simulated hours, 68991 orders.
- Faults: 4 x unsafe (0.2 %), 147 x a long train never moves again (6.1 %), 9 x a beer never arrives (0.4 %), 2 x the program of the run stops with an error (0.1 %). Unsafe: **4**.

### A day at the office, over and over: quiet mornings, busy evenings

- Job `compare-week-3`, version `2821fddc-97e9`: finished (the most runs that were planned (60 per set-up and kind of order)), round 60 of at most 60.
- Fastest so far: **no siding at C**. Unsafe runs: **0**.
- 2 beer trains, stops 30 s: middle 2.6 min, slow tenth 9.8 min, 2831 beers, long trains 22 scale km per hour, slower than the best by 2.4 % (-2.5 to 7.5 %), not a clear difference
- 1 beer train: middle 8.3 min, slow tenth 34.7 min, 2831 beers, long trains 23 scale km per hour, slower than the best by 209.7 % (178.3 to 244.6 %)
- 3 beer trains: middle 2.9 min, slow tenth 9.1 min, 2831 beers, long trains 21 scale km per hour, slower than the best by 3.3 % (-4.3 to 11.4 %), not a clear difference
- no siding at C: middle 2.6 min, slow tenth 9.4 min, 2831 beers, long trains 21 scale km per hour
- short leg: middle 2.4 min, slow tenth 9.7 min, 2831 beers, long trains 19 scale km per hour, slower than the best by 0.3 % (-5.3 to 6.2 %), not a clear difference

### Repeats old cases: same case, same version, same result

- Job `drift-3`, version `all`: finished (180 cases repeated), 180 of up to 180 cases.
- 180 of 180 old cases gave exactly the same result again.

### Phase 2: one or two beer trains

- Job `compare-phase2-3`, version `2821fddc-97e9`: finished (more runs do not change the answer), round 40 of at most 240.
- Fastest so far: **2 beer trains**. Unsafe runs: **0**.
- 1 beer train: middle 25.1 min, slow tenth 74.9 min, 1928 beers, long trains 28 scale km per hour, not delivered 37, slower than the best by 75.1 % (50.1 to 104.1 %)
- 2 beer trains: middle 6.1 min, slow tenth 22.3 min, 1965 beers, long trains 20 scale km per hour

### 24 beers at once: trains with 1 to 6 beer cars

- Job `rush-24-3`, version `rush`: finished (the most runs that were planned (48 per set-up and kind of order)), round 48 of at most 48.
- Fastest so far: **3 trains, 6 cars, unloading takes all cans at once**. Unsafe runs: **0**.
- 2 trains, 1 car, lifts as designed: middle 41.6 min, slow tenth 75.3 min, 1152 beers, long trains 23 scale km per hour, slower than the best by 108.0 % (99.9 to 116.4 %)
- 2 trains, 1 car, unloading takes all cans at once: middle 41.6 min, slow tenth 74.9 min, 1152 beers, long trains 24 scale km per hour, slower than the best by 106.2 % (97.6 to 115.1 %)
- 2 trains, 2 cars, lifts as designed: middle 32.3 min, slow tenth 56.6 min, 1152 beers, long trains 21 scale km per hour, slower than the best by 58.6 % (52.5 to 64.9 %)
- 2 trains, 2 cars, unloading takes all cans at once: middle 28.7 min, slow tenth 49.7 min, 1152 beers, long trains 22 scale km per hour, slower than the best by 38.7 % (32.6 to 45.0 %)
- 2 trains, 3 cars, lifts as designed: middle 29.9 min, slow tenth 51.4 min, 1152 beers, long trains 18 scale km per hour, slower than the best by 43.0 % (37.7 to 48.5 %)
- 2 trains, 3 cars, unloading takes all cans at once: middle 24.9 min, slow tenth 42.8 min, 1152 beers, long trains 18 scale km per hour, slower than the best by 16.0 % (11.4 to 20.9 %)
- 2 trains, 4 cars, lifts as designed: middle 29.4 min, slow tenth 50.6 min, 1152 beers, long trains 17 scale km per hour, slower than the best by 40.2 % (33.8 to 46.9 %)
- 2 trains, 4 cars, unloading takes all cans at once: middle 23.9 min, slow tenth 41.5 min, 1152 beers, long trains 19 scale km per hour, slower than the best by 10.9 % (6.0 to 15.9 %)
- 2 trains, 5 cars, lifts as designed: middle 29.4 min, slow tenth 50.8 min, 1152 beers, long trains 15 scale km per hour, slower than the best by 40.1 % (33.9 to 46.5 %)
- 2 trains, 5 cars, unloading takes all cans at once: middle 23.2 min, slow tenth 37.9 min, 1152 beers, long trains 18 scale km per hour, slower than the best by 6.6 % (2.9 to 10.5 %)
- 2 trains, 6 cars, lifts as designed: middle 29.9 min, slow tenth 52.2 min, 1152 beers, long trains 15 scale km per hour, slower than the best by 42.3 % (36.5 to 48.4 %)
- 2 trains, 6 cars, unloading takes all cans at once: middle 23.0 min, slow tenth 39.0 min, 1152 beers, long trains 15 scale km per hour, slower than the best by 4.1 % (-0.4 to 8.9 %), not a clear difference
- 3 trains, 1 car, lifts as designed: middle 32.6 min, slow tenth 60.1 min, 1152 beers, long trains 20 scale km per hour, slower than the best by 68.7 % (60.2 to 77.8 %)
- 3 trains, 1 car, unloading takes all cans at once: middle 32.5 min, slow tenth 59.9 min, 1152 beers, long trains 21 scale km per hour, slower than the best by 66.7 % (58.0 to 75.9 %)
- 3 trains, 2 cars, lifts as designed: middle 27.9 min, slow tenth 47.0 min, 1152 beers, long trains 17 scale km per hour, slower than the best by 35.1 % (28.2 to 42.3 %)
- 3 trains, 2 cars, unloading takes all cans at once: middle 23.8 min, slow tenth 41.2 min, 1152 beers, long trains 18 scale km per hour, slower than the best by 17.4 % (10.6 to 24.6 %)
- 3 trains, 3 cars, lifts as designed: middle 27.4 min, slow tenth 46.2 min, 1152 beers, long trains 15 scale km per hour, slower than the best by 26.5 % (20.1 to 33.2 %)
- 3 trains, 3 cars, unloading takes all cans at once: middle 22.5 min, slow tenth 38.2 min, 1152 beers, long trains 16 scale km per hour, slower than the best by 4.3 % (-1.2 to 10.2 %), not a clear difference
- 3 trains, 4 cars, lifts as designed: middle 27.4 min, slow tenth 47.3 min, 1152 beers, long trains 15 scale km per hour, slower than the best by 30.1 % (22.9 to 37.7 %)
- 3 trains, 4 cars, unloading takes all cans at once: middle 22.3 min, slow tenth 37.5 min, 1152 beers, long trains 17 scale km per hour, slower than the best by 2.7 % (-3.7 to 9.6 %), not a clear difference
- 3 trains, 5 cars, lifts as designed: middle 28.6 min, slow tenth 48.9 min, 1152 beers, long trains 13 scale km per hour, slower than the best by 31.1 % (24.7 to 37.7 %)
- 3 trains, 5 cars, unloading takes all cans at once: middle 23.9 min, slow tenth 36.9 min, 1152 beers, long trains 15 scale km per hour, slower than the best by 0.6 % (-4.0 to 5.3 %), not a clear difference
- 3 trains, 6 cars, lifts as designed: middle 30.6 min, slow tenth 52.0 min, 1152 beers, long trains 10 scale km per hour, slower than the best by 37.5 % (31.6 to 43.6 %)
- 3 trains, 6 cars, unloading takes all cans at once: middle 23.6 min, slow tenth 38.2 min, 1152 beers, long trains 11 scale km per hour

### Trains that run slower or faster than the program believes

- Job `compare-speeds-3`, version `2821fddc-97e9`: finished (more runs do not change the answer), round 40 of at most 180.
- Fastest so far: **faster by up to 30 %**. Unsafe runs: **0**.
- as believed: middle 4.7 min, slow tenth 11.9 min, 967 beers, long trains 22 scale km per hour, slower than the best by 21.9 % (15.9 to 28.3 %)
- slower by up to 10 %: middle 8.7 min, slow tenth 29.7 min, 967 beers, long trains 24 scale km per hour, slower than the best by 109.9 % (82.4 to 141.5 %)
- faster by up to 10 %: middle 4.2 min, slow tenth 11.5 min, 967 beers, long trains 23 scale km per hour, slower than the best by 14.4 % (9.3 to 19.8 %)
- slower by up to 30 %: middle 12.0 min, slow tenth 37.9 min, 964 beers, long trains 21 scale km per hour, not delivered 3, slower than the best by 190.9 % (149.9 to 238.7 %)
- faster by up to 30 %: middle 3.6 min, slow tenth 9.7 min, 967 beers, long trains 24 scale km per hour
- mixed by up to 30 %: middle 8.9 min, slow tenth 24.9 min, 954 beers, long trains 19 scale km per hour, slower than the best by 111.4 % (86.6 to 139.5 %)

### Stops at the lifts of 20, 30 and 45 s

- Job `compare-stops-3`, version `2821fddc-97e9`: finished (more runs do not change the answer), round 40 of at most 180.
- Fastest so far: **20 s**. Unsafe runs: **0**.
- 20 s: middle 9.9 min, slow tenth 38.0 min, 1915 beers, long trains 22 scale km per hour
- 30 s: middle 12.3 min, slow tenth 43.2 min, 1915 beers, long trains 21 scale km per hour, slower than the best by 17.0 % (9.4 to 25.1 %)
- 45 s: middle 14.9 min, slow tenth 50.9 min, 1915 beers, long trains 21 scale km per hour, slower than the best by 41.6 % (30.5 to 53.7 %)

### One, two or three beer trains in Phase 3

- Job `compare-trains-3`, version `2821fddc-97e9`: finished (more runs do not change the answer), round 40 of at most 240.
- Fastest so far: **3 beer trains**. Unsafe runs: **0**.
- 1 beer train: middle 27.1 min, slow tenth 80.4 min, 2391 beers, long trains 22 scale km per hour, not delivered 131, slower than the best by 180.0 % (143.3 to 222.4 %)
- 2 beer trains: middle 7.8 min, slow tenth 28.1 min, 2522 beers, long trains 21 scale km per hour, slower than the best by 12.0 % (4.8 to 19.7 %)
- 3 beer trains: middle 6.6 min, slow tenth 18.8 min, 2522 beers, long trains 18 scale km per hour

### Layouts of Phase 3 that are still in question

- Job `compare-layouts-3`, version `2821fddc-97e9`: finished (the most runs that were planned (360 per set-up and kind of order)), round 360 of at most 360.
- Fastest so far: **short leg**. Unsafe runs: **0**.
- as drawn: middle 3.4 min, slow tenth 10.9 min, 9617 beers, long trains 22 scale km per hour, slower than the best by 1.5 % (-0.7 to 3.7 %), not a clear difference
- no siding at C: middle 3.7 min, slow tenth 10.9 min, 9617 beers, long trains 22 scale km per hour, slower than the best by 1.8 % (-0.4 to 4.0 %), not a clear difference
- short leg: middle 3.5 min, slow tenth 10.8 min, 9617 beers, long trains 20 scale km per hour
- no north siding: middle 5.4 min, slow tenth 12.7 min, 9612 beers, long trains 18 scale km per hour, slower than the best by 61.7 % (54.7 to 69.1 %)
- no south siding: middle 4.2 min, slow tenth 11.3 min, 9598 beers, long trains 21 scale km per hour, slower than the best by 22.4 % (18.0 to 27.1 %)

### Better settings for the dispatcher, layout: short leg

- Job `tune-leg-3`, version `study-ef8c7cc7`: finished (no more gain in 6 tries in a row), try 6 of at most 40, 6 in a row without gain (ends at 6).
- Best settings: **score 96.9** (95 % range 94.6 to 99.2), today = 100, lower is better. Beer times 97.0 (94.6 to 99.4), long trains run 101 % of today's laps. Checked on 288 cases that were not used for the search.
- Changed: avsid 20.9 (today 12), depth 12.0 (today 11), det 122.0 (today 60), roam 0 (today 1), wberth 0.0481 (today 0.03). Computing time per plan 19.8 ms (today 18.1 ms).

### Phase 1, FREIGHT-01 against BEER-01: how long the freight train rests between two passes

- Job `compare-against-3`, version `2821fddc-97e9`: finished (more runs do not change the answer), round 40 of at most 360.
- Fastest so far: **rest 600 s**. Unsafe runs: **0**.
- rest 0 s: middle 1.9 min, slow tenth 6.0 min, 1103 beers, long trains 19 scale km per hour, slower than the best by 2.3 % (1.3 to 3.4 %)
- rest 60 s: middle 1.9 min, slow tenth 6.0 min, 1103 beers, long trains 19 scale km per hour, slower than the best by 2.3 % (1.3 to 3.4 %)
- rest 120 s: middle 2.0 min, slow tenth 6.0 min, 1103 beers, long trains 17 scale km per hour, slower than the best by 3.2 % (1.8 to 4.5 %)
- rest 300 s: middle 1.8 min, slow tenth 5.9 min, 1103 beers, long trains 10 scale km per hour, slower than the best by 1.7 % (0.4 to 3.1 %)
- rest 600 s: middle 1.7 min, slow tenth 5.8 min, 1103 beers, long trains 6 scale km per hour

### Better settings for the dispatcher, layout: no siding at C

- Job `tune-noC-3`, version `study-ef8c7cc7`: finished (no more gain in 6 tries in a row), try 6 of at most 40, 6 in a row without gain (ends at 6).
- No better settings found so far (6 tries): today's dispatcher stays the best.

### Stress test of the real planner (Python): random orders, faults, nonsense reports, wrong speeds, all direction mixes

- Job `planner-stress-3`, version `1c911a77-1210`: finished (960 runs), 960 of 960 runs.
- 960 runs, 1073 simulated hours, 10413 orders.
- Faults: 74 x an order never arrives (only with a smaller search or older rules than today) (7.7 %), 41 x an order never arrives (4.3 %). Unsafe: **0**.

### Better settings for the dispatcher, layout: as drawn

- Job `tune-drawn-3`, version `study-ef8c7cc7`: finished (no more gain in 6 tries in a row), try 6 of at most 40, 6 in a row without gain (ends at 6).
- No better settings found so far (6 tries): today's dispatcher stays the best.

### Stress test of the map logic: random buttons in all phases

- Job `map-stress-3`, version `2821fddc-97e9`: finished (1800 runs), 1800 of 1800 runs.
- 1800 runs, 6378 simulated hours, 52533 orders.
- Faults: 5 x unsafe (0.3 %), 92 x a long train never moves again (5.1 %), 7 x a beer never arrives (0.4 %), 1 x the run does not end within its time limit (0.1 %). Unsafe: **5**.

### Repeats old cases: same case, same version, same result

- Job `drift-2`, version `all`: finished (120 cases repeated), 120 of up to 120 cases.
- 120 of 120 old cases gave exactly the same result again.

### A day at the office, over and over: quiet mornings, busy evenings

- Job `compare-week-2`, version `2821fddc-97e9`: finished (the most runs that were planned (40 per set-up and kind of order)), round 40 of at most 40.
- Fastest so far: **3 beer trains**. Unsafe runs: **0**.
- 2 beer trains, stops 30 s: middle 3.1 min, slow tenth 10.3 min, 1997 beers, long trains 21 scale km per hour, slower than the best by 5.8 % (-3.0 to 15.4 %), not a clear difference
- 1 beer train: middle 12.2 min, slow tenth 44.0 min, 1997 beers, long trains 23 scale km per hour, slower than the best by 277.8 % (213.9 to 354.6 %)
- 3 beer trains: middle 2.9 min, slow tenth 9.1 min, 1997 beers, long trains 21 scale km per hour
- no siding at C: middle 2.9 min, slow tenth 10.3 min, 1997 beers, long trains 22 scale km per hour, slower than the best by 4.3 % (-4.2 to 13.7 %), not a clear difference
- short leg: middle 2.6 min, slow tenth 10.3 min, 1997 beers, long trains 20 scale km per hour, slower than the best by 3.8 % (-4.1 to 12.3 %), not a clear difference

### Phase 2: one or two beer trains

- Job `compare-phase2-2`, version `2821fddc-97e9`: finished (more runs do not change the answer), round 40 of at most 160.
- Fastest so far: **2 beer trains**. Unsafe runs: **0**.
- 1 beer train: middle 23.8 min, slow tenth 77.0 min, 1878 beers, long trains 28 scale km per hour, not delivered 25, slower than the best by 79.3 % (54.3 to 108.4 %)
- 2 beer trains: middle 5.7 min, slow tenth 23.0 min, 1903 beers, long trains 21 scale km per hour

### 24 beers at once: trains with 1 to 6 beer cars

- Job `rush-24-2`, version `rush`: finished (the most runs that were planned (32 per set-up and kind of order)), round 32 of at most 32.
- Fastest so far: **3 trains, 4 cars, unloading takes all cans at once**. Unsafe runs: **0**.
- 2 trains, 1 car, lifts as designed: middle 42.1 min, slow tenth 75.7 min, 768 beers, long trains 23 scale km per hour, slower than the best by 106.8 % (94.4 to 120.0 %)
- 2 trains, 1 car, unloading takes all cans at once: middle 42.0 min, slow tenth 75.2 min, 768 beers, long trains 23 scale km per hour, slower than the best by 105.3 % (92.4 to 118.9 %)
- 2 trains, 2 cars, lifts as designed: middle 31.9 min, slow tenth 56.6 min, 768 beers, long trains 20 scale km per hour, slower than the best by 56.4 % (47.9 to 65.5 %)
- 2 trains, 2 cars, unloading takes all cans at once: middle 28.2 min, slow tenth 50.1 min, 768 beers, long trains 21 scale km per hour, slower than the best by 37.7 % (29.0 to 47.0 %)
- 2 trains, 3 cars, lifts as designed: middle 30.2 min, slow tenth 52.6 min, 768 beers, long trains 17 scale km per hour, slower than the best by 44.2 % (35.5 to 53.5 %)
- 2 trains, 3 cars, unloading takes all cans at once: middle 24.6 min, slow tenth 41.8 min, 768 beers, long trains 19 scale km per hour, slower than the best by 16.8 % (9.9 to 24.0 %)
- 2 trains, 4 cars, lifts as designed: middle 29.6 min, slow tenth 50.9 min, 768 beers, long trains 17 scale km per hour, slower than the best by 39.9 % (31.2 to 49.3 %)
- 2 trains, 4 cars, unloading takes all cans at once: middle 24.2 min, slow tenth 40.6 min, 768 beers, long trains 18 scale km per hour, slower than the best by 10.2 % (3.6 to 17.2 %)
- 2 trains, 5 cars, lifts as designed: middle 29.1 min, slow tenth 51.3 min, 768 beers, long trains 15 scale km per hour, slower than the best by 41.3 % (32.0 to 51.3 %)
- 2 trains, 5 cars, unloading takes all cans at once: middle 23.1 min, slow tenth 39.4 min, 768 beers, long trains 17 scale km per hour, slower than the best by 7.7 % (1.4 to 14.3 %)
- 2 trains, 6 cars, lifts as designed: middle 31.2 min, slow tenth 52.0 min, 768 beers, long trains 14 scale km per hour, slower than the best by 38.1 % (30.3 to 46.4 %)
- 2 trains, 6 cars, unloading takes all cans at once: middle 24.2 min, slow tenth 39.3 min, 768 beers, long trains 14 scale km per hour, slower than the best by 3.1 % (-2.7 to 9.2 %), not a clear difference
- 3 trains, 1 car, lifts as designed: middle 33.0 min, slow tenth 60.0 min, 753 beers, long trains 18 scale km per hour, not delivered 15, slower than the best by 62.6 % (52.9 to 72.9 %)
- 3 trains, 1 car, unloading takes all cans at once: middle 31.8 min, slow tenth 58.4 min, 761 beers, long trains 20 scale km per hour, not delivered 7, slower than the best by 58.9 % (49.7 to 68.7 %)
- 3 trains, 2 cars, lifts as designed: middle 29.0 min, slow tenth 48.2 min, 768 beers, long trains 16 scale km per hour, slower than the best by 35.6 % (27.5 to 44.2 %)
- 3 trains, 2 cars, unloading takes all cans at once: middle 22.8 min, slow tenth 39.7 min, 768 beers, long trains 18 scale km per hour, slower than the best by 12.2 % (5.8 to 18.9 %)
- 3 trains, 3 cars, lifts as designed: middle 27.1 min, slow tenth 47.0 min, 768 beers, long trains 16 scale km per hour, slower than the best by 27.1 % (17.9 to 36.9 %)
- 3 trains, 3 cars, unloading takes all cans at once: middle 21.7 min, slow tenth 38.0 min, 768 beers, long trains 15 scale km per hour, slower than the best by 4.5 % (-4.1 to 13.8 %), not a clear difference
- 3 trains, 4 cars, lifts as designed: middle 28.1 min, slow tenth 47.0 min, 768 beers, long trains 14 scale km per hour, slower than the best by 26.3 % (18.8 to 34.3 %)
- 3 trains, 4 cars, unloading takes all cans at once: middle 22.6 min, slow tenth 36.2 min, 768 beers, long trains 17 scale km per hour
- 3 trains, 5 cars, lifts as designed: middle 27.7 min, slow tenth 50.5 min, 768 beers, long trains 14 scale km per hour, slower than the best by 34.3 % (24.3 to 45.2 %)
- 3 trains, 5 cars, unloading takes all cans at once: middle 22.9 min, slow tenth 36.5 min, 768 beers, long trains 14 scale km per hour, slower than the best by 0.4 % (-6.1 to 7.2 %), not a clear difference
- 3 trains, 6 cars, lifts as designed: middle 31.7 min, slow tenth 54.6 min, 768 beers, long trains 11 scale km per hour, slower than the best by 41.5 % (31.1 to 52.7 %)
- 3 trains, 6 cars, unloading takes all cans at once: middle 24.3 min, slow tenth 38.9 min, 768 beers, long trains 11 scale km per hour, slower than the best by 3.4 % (-2.6 to 9.7 %), not a clear difference

### Trains that run slower or faster than the program believes

- Job `compare-speeds-2`, version `2821fddc-97e9`: finished (more runs do not change the answer), round 40 of at most 120.
- Fastest so far: **faster by up to 30 %**. Unsafe runs: **0**.
- as believed: middle 4.0 min, slow tenth 10.4 min, 913 beers, long trains 22 scale km per hour, slower than the best by 19.5 % (12.3 to 27.2 %)
- slower by up to 10 %: middle 6.8 min, slow tenth 22.4 min, 897 beers, long trains 24 scale km per hour, not delivered 1, slower than the best by 96.2 % (69.1 to 127.5 %)
- faster by up to 10 %: middle 3.5 min, slow tenth 9.2 min, 913 beers, long trains 23 scale km per hour, slower than the best by 9.8 % (3.3 to 16.7 %)
- slower by up to 30 %: middle 9.6 min, slow tenth 30.4 min, 913 beers, long trains 20 scale km per hour, slower than the best by 156.4 % (119.5 to 199.5 %)
- faster by up to 30 %: middle 2.9 min, slow tenth 8.0 min, 913 beers, long trains 24 scale km per hour
- mixed by up to 30 %: middle 7.2 min, slow tenth 19.0 min, 913 beers, long trains 19 scale km per hour, slower than the best by 95.1 % (72.7 to 120.5 %)

### Stops at the lifts of 20, 30 and 45 s

- Job `compare-stops-2`, version `2821fddc-97e9`: finished (more runs do not change the answer), round 40 of at most 120.
- Fastest so far: **20 s**. Unsafe runs: **0**.
- 20 s: middle 10.4 min, slow tenth 32.9 min, 1858 beers, long trains 23 scale km per hour
- 30 s: middle 11.9 min, slow tenth 36.6 min, 1858 beers, long trains 21 scale km per hour, slower than the best by 15.9 % (10.5 to 21.7 %)
- 45 s: middle 14.3 min, slow tenth 43.0 min, 1858 beers, long trains 20 scale km per hour, slower than the best by 39.7 % (30.4 to 49.6 %)

### One, two or three beer trains in Phase 3

- Job `compare-trains-2`, version `2821fddc-97e9`: finished (more runs do not change the answer), round 40 of at most 160.
- Fastest so far: **3 beer trains**. Unsafe runs: **0**.
- 1 beer train: middle 36.2 min, slow tenth 85.6 min, 2429 beers, long trains 23 scale km per hour, not delivered 193, slower than the best by 196.4 % (160.1 to 237.8 %)
- 2 beer trains: middle 8.8 min, slow tenth 37.4 min, 2622 beers, long trains 22 scale km per hour, slower than the best by 15.6 % (8.2 to 23.6 %)
- 3 beer trains: middle 8.0 min, slow tenth 22.2 min, 2622 beers, long trains 19 scale km per hour

### Better settings for the dispatcher, layout: short leg

- Job `tune-leg-2`, version `study-ef8c7cc7`: finished (no more gain in 6 tries in a row), try 8 of at most 32, 6 in a row without gain (ends at 6).
- Best settings: **score 96.9** (95 % range 94.6 to 99.2), today = 100, lower is better. Beer times 97.0 (94.6 to 99.4), long trains run 101 % of today's laps. Checked on 288 cases that were not used for the search.
- Changed: avsid 20.9 (today 12), depth 12.0 (today 11), det 122.0 (today 60), roam 0 (today 1), wberth 0.0481 (today 0.03). Computing time per plan 19.8 ms (today 18.1 ms).

### Layouts of Phase 3 that are still in question

- Job `compare-layouts-2`, version `2821fddc-97e9`: finished (the most runs that were planned (240 per set-up and kind of order)), round 240 of at most 240.
- Fastest so far: **short leg**. Unsafe runs: **0**.
- as drawn: middle 4.0 min, slow tenth 11.0 min, 6493 beers, long trains 22 scale km per hour, slower than the best by 1.2 % (-1.2 to 3.7 %), not a clear difference
- no siding at C: middle 3.9 min, slow tenth 11.3 min, 6493 beers, long trains 22 scale km per hour, slower than the best by 2.3 % (-0.4 to 5.1 %), not a clear difference
- short leg: middle 3.9 min, slow tenth 11.7 min, 6493 beers, long trains 20 scale km per hour
- no north siding: middle 5.6 min, slow tenth 14.3 min, 6493 beers, long trains 18 scale km per hour, slower than the best by 60.5 % (52.5 to 69.1 %)
- no south siding: middle 4.4 min, slow tenth 11.9 min, 6439 beers, long trains 21 scale km per hour, not delivered 2, slower than the best by 22.6 % (17.3 to 28.2 %)

### Phase 1, FREIGHT-01 against BEER-01: how long the freight train rests between two passes

- Job `compare-against-2`, version `2821fddc-97e9`: finished (more runs do not change the answer), round 40 of at most 240.
- Fastest so far: **rest 600 s**. Unsafe runs: **0**.
- rest 0 s: middle 2.0 min, slow tenth 5.5 min, 1053 beers, long trains 19 scale km per hour, slower than the best by 1.9 % (0.6 to 3.1 %)
- rest 60 s: middle 2.0 min, slow tenth 5.5 min, 1053 beers, long trains 19 scale km per hour, slower than the best by 1.9 % (0.6 to 3.1 %)
- rest 120 s: middle 2.1 min, slow tenth 5.8 min, 1053 beers, long trains 17 scale km per hour, slower than the best by 4.9 % (2.9 to 6.9 %)
- rest 300 s: middle 1.8 min, slow tenth 5.5 min, 1053 beers, long trains 10 scale km per hour, slower than the best by 0.9 % (-0.2 to 2.1 %), not a clear difference
- rest 600 s: middle 1.7 min, slow tenth 5.5 min, 1053 beers, long trains 6 scale km per hour

### Better settings for the dispatcher, layout: no siding at C

- Job `tune-noC-2`, version `study-ef8c7cc7`: finished (no more gain in 6 tries in a row), try 6 of at most 32, 6 in a row without gain (ends at 6).
- No better settings found so far (6 tries): today's dispatcher stays the best.

### Stress test of the real planner (Python): random orders, faults, nonsense reports, wrong speeds, all direction mixes

- Job `planner-stress-2`, version `1c911a77-1210`: finished (640 runs), 640 of 640 runs.
- 640 runs, 733 simulated hours, 7070 orders.
- Faults: 58 x an order never arrives (only with a smaller search or older rules than today) (9.1 %), 31 x an order never arrives (4.8 %). Unsafe: **0**.

### Better settings for the dispatcher, layout: as drawn

- Job `tune-drawn-2`, version `study-ef8c7cc7`: finished (no more gain in 6 tries in a row), try 6 of at most 32, 6 in a row without gain (ends at 6).
- No better settings found so far (6 tries): today's dispatcher stays the best.

### Stress test of the map logic: random buttons in all phases

- Job `map-stress-2`, version `2821fddc-97e9`: finished (1200 runs), 1200 of 1200 runs.
- 1200 runs, 4247 simulated hours, 34282 orders.
- Faults: 2 x unsafe (0.2 %), 60 x a long train never moves again (5.0 %), 3 x a beer never arrives (0.2 %), 1 x the program of the run stops with an error (0.1 %). Unsafe: **2**.

### Repeats old cases: same case, same version, same result

- Job `drift-1`, version `all`: finished (60 cases repeated), 60 of up to 60 cases.
- 60 of 60 old cases gave exactly the same result again.

### A day at the office, over and over: quiet mornings, busy evenings

- Job `compare-week-1`, version `2821fddc-97e9`: finished (the most runs that were planned (20 per set-up and kind of order)), round 20 of at most 20.
- Fastest so far: **3 beer trains**. Unsafe runs: **0**.
- 2 beer trains, stops 30 s: middle 2.8 min, slow tenth 11.0 min, 994 beers, long trains 22 scale km per hour, slower than the best by 3.2 % (-9.1 to 17.3 %), not a clear difference
- 1 beer train: middle 11.7 min, slow tenth 39.2 min, 994 beers, long trains 22 scale km per hour, slower than the best by 243.8 % (177.4 to 326.1 %)
- 3 beer trains: middle 3.0 min, slow tenth 10.2 min, 994 beers, long trains 21 scale km per hour
- no siding at C: middle 2.8 min, slow tenth 11.4 min, 994 beers, long trains 22 scale km per hour, slower than the best by 4.6 % (-9.6 to 21.0 %), not a clear difference
- short leg: middle 2.5 min, slow tenth 11.0 min, 994 beers, long trains 19 scale km per hour, slower than the best by 0.4 % (-12.9 to 15.6 %), not a clear difference

### Phase 2: one or two beer trains

- Job `compare-phase2-1`, version `2821fddc-97e9`: finished (more runs do not change the answer), round 40 of at most 80.
- Fastest so far: **2 beer trains**. Unsafe runs: **0**.
- 1 beer train: middle 21.6 min, slow tenth 74.0 min, 1877 beers, long trains 28 scale km per hour, not delivered 8, slower than the best by 73.7 % (50.0 to 101.2 %)
- 2 beer trains: middle 5.9 min, slow tenth 20.1 min, 1885 beers, long trains 20 scale km per hour

### Trains that run slower or faster than the program believes

- Job `compare-speeds-1`, version `2821fddc-97e9`: finished (more runs do not change the answer), round 40 of at most 60.
- Fastest so far: **faster by up to 30 %**. Unsafe runs: **0**.
- as believed: middle 4.5 min, slow tenth 11.6 min, 944 beers, long trains 22 scale km per hour, slower than the best by 21.6 % (14.7 to 28.9 %)
- slower by up to 10 %: middle 7.4 min, slow tenth 25.9 min, 944 beers, long trains 22 scale km per hour, slower than the best by 97.7 % (71.4 to 127.9 %)
- faster by up to 10 %: middle 3.9 min, slow tenth 10.2 min, 944 beers, long trains 23 scale km per hour, slower than the best by 9.5 % (3.9 to 15.3 %)
- slower by up to 30 %: middle 10.6 min, slow tenth 39.3 min, 944 beers, long trains 20 scale km per hour, slower than the best by 171.9 % (132.2 to 218.4 %)
- faster by up to 30 %: middle 3.2 min, slow tenth 9.2 min, 944 beers, long trains 24 scale km per hour
- mixed by up to 30 %: middle 7.6 min, slow tenth 21.8 min, 944 beers, long trains 19 scale km per hour, slower than the best by 96.7 % (73.9 to 122.6 %)

### 24 beers at once: trains with 1 to 6 beer cars

- Job `rush-24-1`, version `rush`: finished (the most runs that were planned (16 per set-up and kind of order)), round 16 of at most 16.
- Fastest so far: **3 trains, 4 cars, unloading takes all cans at once**. Unsafe runs: **0**.
- 2 trains, 1 car, lifts as designed: middle 40.7 min, slow tenth 75.6 min, 384 beers, long trains 23 scale km per hour, slower than the best by 110.4 % (97.1 to 124.5 %)
- 2 trains, 1 car, unloading takes all cans at once: middle 40.6 min, slow tenth 74.7 min, 384 beers, long trains 24 scale km per hour, slower than the best by 108.7 % (95.0 to 123.3 %)
- 2 trains, 2 cars, lifts as designed: middle 31.5 min, slow tenth 55.3 min, 384 beers, long trains 21 scale km per hour, slower than the best by 59.5 % (51.6 to 67.9 %)
- 2 trains, 2 cars, unloading takes all cans at once: middle 28.0 min, slow tenth 49.0 min, 384 beers, long trains 21 scale km per hour, slower than the best by 39.6 % (30.7 to 49.0 %)
- 2 trains, 3 cars, lifts as designed: middle 29.6 min, slow tenth 53.0 min, 384 beers, long trains 16 scale km per hour, slower than the best by 45.8 % (36.7 to 55.5 %)
- 2 trains, 3 cars, unloading takes all cans at once: middle 24.9 min, slow tenth 44.2 min, 384 beers, long trains 19 scale km per hour, slower than the best by 21.8 % (16.4 to 27.4 %)
- 2 trains, 4 cars, lifts as designed: middle 28.6 min, slow tenth 51.0 min, 384 beers, long trains 18 scale km per hour, slower than the best by 40.1 % (30.7 to 50.2 %)
- 2 trains, 4 cars, unloading takes all cans at once: middle 23.6 min, slow tenth 40.5 min, 384 beers, long trains 20 scale km per hour, slower than the best by 12.2 % (2.6 to 22.6 %)
- 2 trains, 5 cars, lifts as designed: middle 28.1 min, slow tenth 50.1 min, 384 beers, long trains 14 scale km per hour, slower than the best by 40.9 % (29.9 to 52.9 %)
- 2 trains, 5 cars, unloading takes all cans at once: middle 23.8 min, slow tenth 39.7 min, 384 beers, long trains 17 scale km per hour, slower than the best by 11.9 % (4.2 to 20.1 %)
- 2 trains, 6 cars, lifts as designed: middle 30.2 min, slow tenth 50.7 min, 384 beers, long trains 14 scale km per hour, slower than the best by 38.3 % (24.7 to 53.4 %)
- 2 trains, 6 cars, unloading takes all cans at once: middle 23.8 min, slow tenth 38.9 min, 384 beers, long trains 14 scale km per hour, slower than the best by 2.8 % (-5.9 to 12.4 %), not a clear difference
- 3 trains, 1 car, lifts as designed: middle 34.8 min, slow tenth 62.4 min, 384 beers, long trains 22 scale km per hour, slower than the best by 74.0 % (61.4 to 87.6 %)
- 3 trains, 1 car, unloading takes all cans at once: middle 33.7 min, slow tenth 59.5 min, 384 beers, long trains 22 scale km per hour, slower than the best by 70.7 % (56.3 to 86.4 %)
- 3 trains, 2 cars, lifts as designed: middle 26.4 min, slow tenth 48.7 min, 384 beers, long trains 18 scale km per hour, slower than the best by 39.5 % (27.0 to 53.3 %)
- 3 trains, 2 cars, unloading takes all cans at once: middle 21.8 min, slow tenth 39.3 min, 384 beers, long trains 17 scale km per hour, slower than the best by 11.2 % (-0.1 to 23.6 %), not a clear difference
- 3 trains, 3 cars, lifts as designed: middle 27.4 min, slow tenth 45.9 min, 384 beers, long trains 14 scale km per hour, slower than the best by 31.0 % (20.8 to 42.1 %)
- 3 trains, 3 cars, unloading takes all cans at once: middle 22.3 min, slow tenth 38.1 min, 373 beers, long trains 12 scale km per hour, not delivered 11, slower than the best by 3.1 % (-6.2 to 13.3 %), not a clear difference
- 3 trains, 4 cars, lifts as designed: middle 26.6 min, slow tenth 47.8 min, 384 beers, long trains 13 scale km per hour, slower than the best by 28.3 % (20.0 to 37.1 %)
- 3 trains, 4 cars, unloading takes all cans at once: middle 21.5 min, slow tenth 36.8 min, 384 beers, long trains 16 scale km per hour
- 3 trains, 5 cars, lifts as designed: middle 27.6 min, slow tenth 49.4 min, 384 beers, long trains 13 scale km per hour, slower than the best by 33.6 % (23.7 to 44.2 %)
- 3 trains, 5 cars, unloading takes all cans at once: middle 22.8 min, slow tenth 36.5 min, 384 beers, long trains 15 scale km per hour, slower than the best by 1.9 % (-6.5 to 11.1 %), not a clear difference
- 3 trains, 6 cars, lifts as designed: middle 31.6 min, slow tenth 55.8 min, 384 beers, long trains 11 scale km per hour, slower than the best by 50.7 % (40.9 to 61.2 %)
- 3 trains, 6 cars, unloading takes all cans at once: middle 23.7 min, slow tenth 41.4 min, 384 beers, long trains 14 scale km per hour, slower than the best by 7.2 % (-1.4 to 16.6 %), not a clear difference

### Stops at the lifts of 20, 30 and 45 s

- Job `compare-stops-1`, version `2821fddc-97e9`: finished (more runs do not change the answer), round 40 of at most 60.
- Fastest so far: **20 s**. Unsafe runs: **0**.
- 20 s: middle 10.9 min, slow tenth 34.4 min, 1874 beers, long trains 21 scale km per hour
- 30 s: middle 12.5 min, slow tenth 36.4 min, 1874 beers, long trains 20 scale km per hour, slower than the best by 18.6 % (11.2 to 26.5 %)
- 45 s: middle 16.0 min, slow tenth 43.7 min, 1873 beers, long trains 20 scale km per hour, not delivered 1, slower than the best by 41.9 % (32.3 to 52.3 %)

### One, two or three beer trains in Phase 3

- Job `compare-trains-1`, version `2821fddc-97e9`: finished (more runs do not change the answer), round 40 of at most 80.
- Fastest so far: **3 beer trains**. Unsafe runs: **0**.
- 1 beer train: middle 28.1 min, slow tenth 83.3 min, 2335 beers, long trains 22 scale km per hour, not delivered 109, slower than the best by 164.0 % (128.5 to 205.1 %)
- 2 beer trains: middle 8.4 min, slow tenth 28.3 min, 2444 beers, long trains 22 scale km per hour, slower than the best by 12.8 % (4.5 to 21.8 %)
- 3 beer trains: middle 6.9 min, slow tenth 18.8 min, 2444 beers, long trains 19 scale km per hour

### Layouts of Phase 3 that are still in question

- Job `compare-layouts-1`, version `2821fddc-97e9`: finished (the most runs that were planned (120 per set-up and kind of order)), round 120 of at most 120.
- Fastest so far: **short leg**. Unsafe runs: **0**.
- as drawn: middle 3.4 min, slow tenth 11.4 min, 3170 beers, long trains 22 scale km per hour, slower than the best by 1.6 % (-2.1 to 5.4 %), not a clear difference
- no siding at C: middle 3.5 min, slow tenth 11.6 min, 3170 beers, long trains 22 scale km per hour, slower than the best by 3.1 % (-0.5 to 6.8 %), not a clear difference
- short leg: middle 3.3 min, slow tenth 11.4 min, 3170 beers, long trains 20 scale km per hour
- no north siding: middle 5.7 min, slow tenth 14.6 min, 3169 beers, long trains 17 scale km per hour, not delivered 1, slower than the best by 69.3 % (57.1 to 82.5 %)
- no south siding: middle 4.5 min, slow tenth 12.4 min, 3164 beers, long trains 21 scale km per hour, not delivered 1, slower than the best by 30.1 % (21.5 to 39.3 %)

### Better settings for the dispatcher, layout: short leg

- Job `tune-leg-1`, version `study-ef8c7cc7`: finished (no more gain in 6 tries in a row), try 6 of at most 24, 6 in a row without gain (ends at 6).
- No better settings found so far (6 tries): today's dispatcher stays the best.

### Phase 1, FREIGHT-01 against BEER-01: how long the freight train rests between two passes

- Job `compare-against-1`, version `2821fddc-97e9`: finished (more runs do not change the answer), round 40 of at most 120.
- Fastest so far: **rest 600 s**. Unsafe runs: **0**.
- rest 0 s: middle 2.0 min, slow tenth 5.3 min, 1048 beers, long trains 20 scale km per hour, slower than the best by 2.9 % (1.6 to 4.3 %)
- rest 60 s: middle 2.0 min, slow tenth 5.3 min, 1048 beers, long trains 20 scale km per hour, slower than the best by 2.9 % (1.6 to 4.3 %)
- rest 120 s: middle 2.0 min, slow tenth 5.3 min, 1048 beers, long trains 17 scale km per hour, slower than the best by 3.4 % (1.7 to 5.1 %)
- rest 300 s: middle 1.8 min, slow tenth 5.4 min, 1048 beers, long trains 10 scale km per hour, slower than the best by 2.5 % (1.0 to 3.9 %)
- rest 600 s: middle 1.7 min, slow tenth 5.3 min, 1048 beers, long trains 6 scale km per hour

### Better settings for the dispatcher, layout: no siding at C

- Job `tune-noC-1`, version `study-ef8c7cc7`: finished (no more gain in 6 tries in a row), try 6 of at most 24, 6 in a row without gain (ends at 6).
- No better settings found so far (6 tries): today's dispatcher stays the best.

### Better settings for the dispatcher, layout: as drawn

- Job `tune-drawn-1`, version `study-ef8c7cc7`: finished (no more gain in 6 tries in a row), try 6 of at most 24, 6 in a row without gain (ends at 6).
- No better settings found so far (6 tries): today's dispatcher stays the best.

### Stress test of the real planner (Python): random orders, faults, nonsense reports, wrong speeds, all direction mixes

- Job `planner-stress-1`, version `1c911a77-1210`: finished (320 runs), 320 of 320 runs.
- 320 runs, 362 simulated hours, 3344 orders.
- Faults: 2 x unsafe (0.6 %), 31 x an order never arrives (only with a smaller search or older rules than today) (9.7 %), 18 x an order never arrives (5.6 %). Unsafe: **2**.

### Stress test of the map logic: random buttons in all phases

- Job `map-stress-1`, version `2821fddc-97e9`: finished (600 runs), 600 of 600 runs.
- 600 runs, 2130 simulated hours, 17051 orders.
- Faults: 28 x a long train never moves again (4.7 %), 5 x a beer never arrives (0.8 %). Unsafe: **0**.

## What a Ron should do with it

- **First: look at the unsafe cases.** `results/faults.json` has the case; the same case and version give the same run again. Find the rule that failed, repair it in the planner or the map, add the case as a test, and send it through the normal review.
- Stuck cases are not dangerous, but a beer does not arrive: look at the kinds in `results/faults.json` and whether one cause explains many.
- Better settings are a **proposal**. Compare them with today's on the map in all phases, then propose them in a pull request. Do not copy them into the live map without a review.
- Finished comparisons (compare-against-1, compare-layouts-1, compare-trains-1, rush-24-1, compare-stops-1, compare-speeds-1, compare-week-1, compare-phase2-1, compare-against-2, compare-layouts-2, compare-trains-2, rush-24-2, compare-stops-2, compare-speeds-2, compare-week-2, compare-phase2-2, compare-against-3, compare-layouts-3, compare-trains-3, rush-24-3, compare-stops-3, compare-speeds-3, compare-week-3, compare-phase2-3, compare-against-4, compare-layouts-4, compare-trains-4, rush-24-4, compare-stops-4, compare-speeds-4, compare-week-4, compare-phase2-4) may go to the host as they are, with the word simulation.
- To ask for something: `requests.json`, see `README.md`.

## Still to come

- `training-continue-1`: Goes on from the best settings of the training study (waits for from-training.json: the training study has not said that it still improves)
- `tune-drawn-5`: Better settings for the dispatcher, layout: as drawn
- `tune-noC-5`: Better settings for the dispatcher, layout: no siding at C
- `tune-leg-5`: Better settings for the dispatcher, layout: short leg
- `compare-against-5`: Phase 1, FREIGHT-01 against BEER-01: how long the freight train rests between two passes
- `compare-layouts-5`: Layouts of Phase 3 that are still in question
- `compare-trains-5`: One, two or three beer trains in Phase 3
- `optimization-close-5`: Set-ups of the layout study that were too close to call
- `rush-24-5`: 24 beers at once: trains with 1 to 6 beer cars
- `compare-stops-5`: Stops at the lifts of 20, 30 and 45 s
- `compare-speeds-5`: Trains that run slower or faster than the program believes
- `compare-week-5`: A day at the office, over and over: quiet mornings, busy evenings
- `compare-phase2-5`: Phase 2: one or two beer trains
- `drift-5`: Repeats old cases: same case, same version, same result
- After that a new round begins by itself, with new seeds and longer runs.

## Versions

- Map: `2821fddc`, in use since 2026-12-25 23:50 UTC.
- Planner: `1c911a77`, the same as on the main branch. Main branch, commit 3e7817e7: planner version 1c911a77.
- Settings search: works on a copy of the map logic of 2026-12-25 (`study-ef8c7cc7`). A new map does not change it; a Ron has to rebuild it then.
