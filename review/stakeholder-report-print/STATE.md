# State of the report, 2026-12-25 18:20 Vancouver

This file wins over HANDOVER.md where they differ. Newest details: the end of `study/diary.md`.

**HOST, 26 December, on the sample and the 27 detailed pages: "terrible. you write corporate fluff and talk to us like we're retarded. i told you you are writing to engineers."** No question titles, no answer sentence under the title, no reassurance. A second try, a sheet of fragments, symbols and signal names, was "also terrible": the host wants the middle ground, normal engineering prose that explains the mechanism with the numbers in the sentences, a dimensioned drawing, short list of what is unresolved. The third version (prose about the physics of the can) was rejected too: "WE WENT TO SCHOOL... explain the logic of the system. we don't need engineering fundamentals... don't show shit we already know." So: **what permits what, why it is arranged so, what happens when a step fails, what is undecided.** Fourth version: `study/how-examples/eng-sheet/page-1.png` (script logic.py), waits for the host's OK. Never comment on the host's feelings. Then: "imagine youre writing for a team of skunk works engineers that arent impressed by fancy math symbols and want to know HOW HOW HOW it works. ok. it works by doing this...but how". So always one layer deeper: not "contacts prevent it" but which contact, in which wire, moved by what, and what happens to it in each state. Fifth version: `study/how-examples/eng-sheet/circuit.py`. Fact to keep: the lift can move only while the rails at A are dead, so the next can is fetched only after the train has left and the rails are off.

| Piece | State | Where |
|---|---|---|
| Sample report for the host's review tonight | sent to the host at 18:34 on 25 December: 219 pages, seven placeholder pages; the host's marks come next | PDF on Ron XXIII's computer, sent to the host; sources in `draft/` |
| **Pages in pairs, A overview and B detail** (host's rule, HANDOVER section 3) | **Finished:** loading lift, emergency stop, hatch 2 options. **Drawn, last check missing:** dispatcher. **Begun by helpers who had to stop, pages drawn, to be checked and finished:** fridge and order station, lift interlock and hatches, stopping and arms, turnouts, signals with readers and detectors, power and the incident, unloader and wall lift (read `notes.md` in each folder first). **Not started:** turning (67, 68), communication (40), KITT LINK and code (72 to 73), Columbia Brewery (47), layouts with construction cost against beer delivery time (20, 81), beer delivery sequence (10, 11), test table (21). None of the new pages is in the report yet | `study/how-examples/`, `study/how-pages/` |
| Prices | only what is acquired or has a price on record; owners price their own parts, due Saturday 18:00 (pull requests 289, 290, 189) | `study/layout-study/cost-book/`, `cost-lean/` |
| Layout | NOT chosen. Options with beer delivery time: study with 45 s stops finished; optimization with 30 s: search done, confirmation half done, audit not done | `study/layout-study/`, `study/optimization/` |
| Many beers at once, 1 to 6 beer cars, 24 beers | measured, second check half done | `study/beer-rush/` |
| Hatch 2 | to be discussed; all options go into the report; Joe has been told | `study/hatch-review/hatch-2-smaller/` |
| Loading lift: train leaves early | decided, second safety check passed with conditions | `study/lift-design/waiting-with-can.md` |
| Barrier arms | finished, no added time for a single beer | `study/arms-design/` |
| One Mega for a siding | finished, option for the owners | `study/layout-study/one-mega/` |
| Long trains around the wellness room only for a beer | rules built, final table not made, stopped | `study/map-next/notes.md` |
| Tuning and training the dispatcher | stopped half way: no single setting brings more than about 3 %; no model trained | `study/dispatcher-training/notes.md` |
| Night shift | **runs by itself** and reports every 3 hours; read `night-shift/SUMMARY.md` before any simulation. Its last proof was cut short | `night-shift/` on this branch |
| **Fault to repair first:** the train planner in the control program (pull request 288, dry run only) can ask a beer train to change direction where it must not: 2 of 320 stress runs | cases 5200056 and 5200207 | `night-shift/results/faults.json`, `services/pi_services/traffic_planner.py` on `main` |
| Two pages with all the mathematics | **finished, sent to the host** | `study/math-pages/kitt-math.pdf` |
| Pull requests | 287 merged; 288 approved, in the merge queue; 267, 289, 290 (Joe) and 160, 189, 282 (Riley) open | GitHub |

**Known fault to repair in the map logic:** in Phase 2 two beer trains with capacity for 6 beers and FREIGHT-01 can block each other in the small loop (1 of 80 runs on today's map). Details in `study/hatch-review/hatch-2-smaller/notes.md`.
