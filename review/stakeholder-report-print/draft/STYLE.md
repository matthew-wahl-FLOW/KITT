# Style of the report from draft 3 on

Source: the host's markups on pages 2 and 3 of draft 1 (2026-12-25). The first page done this way is chapters/05-summary.html: match it in language and level of detail.

## What the host marked
- Headings: more professional and polished, not over the top. A little humour is welcome: "The Great Vacuum Disaster of December 2026".
- "about" became "approximately", "built" became "constructed", "there is only" became "exists", "the phases before" became "preceding phases", "already bought" became "expenses to date", "what we do not know yet" became "outstanding information", "words used" became "terms and abbreviations".
- "Use more engineering/consultant terms. This is for a technical audience."
- "Reword in a less liability way": no wording that promises, or that says we are wrong. State the basis, the tolerance and what is subject to verification.
- "why?" at a bare safety rule: every rule and choice gives its reason in the same sentence or the next.
- "approximate, from what, simulations?": every number says where it comes from: calculated, simulated, from a datasheet, an assumed allowance, or measured.
- "Every delivery is watched by a person": wrong. Attendance is required **only for testing and commissioning**. Normal operation is intended to be unattended after acceptance.
- D-DIN font everywhere.

## Rules
1. Audience: engineers and consultants. Precise nouns, short direct sentences, active or passive as reads best, no filler, no salesmanship, no legalese. **Canadian spelling, always (critical to the host):** colour, centre, metre, labour, defence, licence (noun), license (verb), labelled, travelled, cancelled; with -ize (energize, organize), aluminum, program. Neither American nor British.
2. Full terms at first use in a section, then the short form. Keep these: hut (turnout controller enclosure), KITT LINK, R.O.N.A.L.D. (with dots; at its first mention in the report: Railway Operations Network for Automated Lager Delivery), block, turnout, frog, consist.
3. Preferred terms: **beer delivery time** for the beer, **lead time** for ordered parts (never "delivery time" alone: readers take it for lead time); beer trains with capacity for carrying multiple beers (not "longer beer trains"); approximately; constructed, installed; proposed, planned; preliminary; subject to field verification; to be confirmed (TBC); emergency stop (e-stop); de-energized, energized; interlock; occupancy detector (BD20); RFID reader and RFID tag; infrared (IR) beam; power supply; conductor or cable; overcurrent protection; GFCI-protected receptacle; control enclosure (not cupboard); operator (not "a person"); recipient (who takes the beer); recommended (not "our advice"); assumption or allowance (not "guess"); hazard, cause, mitigation, justification.
4. **Never "we", "our", "ours" or "us"** (host): write "Recommended:" or name who. No "I". Never "you". Search every page for these words before a build.
5. Headings in Title Case. Tables: sentence case, fragments without full stops.
6. Honest status stays: what is not feasible as drawn, not designed, not tested or not decided is said plainly, in neutral words. Never soften a hazard. Never present a planned measure as existing.
7. Every length, speed and wire size SI first, IP in brackets.
8. No exclamation marks, no em-dashes, no emojis, no decision or issue numbers, no names of people, no private data.
9. Level of detail: as before or a little more technical. Add the basis, rating, criterion or reason where a technical reader would ask for it; cut explanations of everyday things. Use as many pages as it takes to be clear.

10. **The readers are mechanical engineers, not electrical** (host, 2026-12-25; the firm does both). Mechanical terms (limit switch, brake, tolerance, load, interlock) need no explanation. **Explain electrical, control and software terms at a high level:** at first use in a section, one short clause on what it does and why it matters here, in engineering language, not in a childish way. Examples: "GFCI protection, which trips on a small leakage current to ground", "overcurrent protection", "voltage drop", "AWG", "relay", "CAN network (one shared data cable)", "DCC (power and commands on the same two rails)", "floating supply (output not referenced to ground)", "isolator". A mechanical comparison is welcome where it is exact. Railway and project terms are explained too. Do not explain the same term twice in one section; the last page "Terms and Abbreviations" has the definitions.
11. **No mention of an electrician anywhere** (host): not as a cost, an exclusion, a role, a condition or an open point. 120 V work is done in-house. Where a page said that an electrician does, decides or confirms something, state the technical requirement itself (for example "GFCI grouping to be confirmed by a leakage current calculation").

12. **Bullet points in every box, drawing and new page** (host): one thought per bullet, short, the key figure or word first; no paragraph of more than two lines. "This will be read by technical people but potentially not closely so needs to be clear separation of thoughts." The existing text pages stay as they are.

13. **Nominal millimetres** (host: "round SI units mm how you would for duct or pipe sizes"): 25 mm (1 in), 50 mm (2 in), 75 mm (3 in), 100 mm (4 in), 150 mm (6 in), 200 mm (8 in), 250 mm (10 in), 300 mm (12 in) and so on; lengths under 1 m in mm. The exact value only where a millimetre decides the fit (61 mm track spacing, switch travel, printed parts, clearances) or for a product's own size.

14. **HOW it works, at the depth of `how-examples/eng-sheet/page-1.png`** (approved by the host, 26 December: "Yes, this depth"). For engineers who know their trade: no question titles, no answer sentence under the title, no fundamentals or textbook calculations, no reassurance, no fancy symbols. Say how KITT does it, one layer below the claim: not "contacts prevent it" but which contact, in which wire, moved by what. Four parts: the real circuit, mechanism or data path as a drawing; a table with the state of every element at each step; what happens in the specific failure cases; what is not covered or undecided. Plain words and short sentences. Numbers only where they are limits, interfaces, times or open points. One page per mechanism, as many as KITT has.
15. **Never guess** (host). Every number names its source: measured, quoted, read, calculated from named inputs, simulated, or an assumption given by the host. Without a source it says "not known yet" and who settles it. No total contains a guessed part; show the total of the known parts and list what is missing.

16. **One question, one place.** Pages drawn as pictures have a question as title; the section titles below are for the contents page and for the text pages. Every open question for the owners stands in 78-open-questions and nowhere else; other pages say "see Decisions Required".
17. **Same thing, same name, same colour.** Loading lift (at A), unloader and wall lift (at B), barrier arm, mark (where the beer car must stand), turnout hut, tag reader, light beam, train detector (occupancy detector in text pages), reversing section (never district), lounge triangle, Fort Langley wye, short link, arrival link, long trains (freight and passenger). On drawings: track on = green, track off = red; wiring = blue, software = grey dashed; new in a phase = green; recommended = green; proposed or added = blue; phase colours only as on the cover.

## Section titles (use exactly these; a page drawn as a picture may have its own question as title)
| File | Title |
|---|---|
| 05-summary | Executive Summary |
| 10-beer-chain | Beer Delivery Sequence |
| 11-loading | Loading and Unloading Cycle Times |
| 12-basis | Basis of Design |
| 15-overview | System Overview; second page: Outstanding Design Items |
| 20-layout | Layout and Phasing |
| 21-test-table | Proposed Test Table Expansion |
| 22-fridge | The Fridge |
| 23-elev-load | Loading Lift at A (ELEV-LOAD-01) |
| 24-elev-unload | Unloader and Wall Lift at B (ELEV-UNLOAD-01) |
| 25-bos | Beer Order Station: Tap a Card, Get a Beer |
| 30-power | Power Distribution |
| 32-power24 | 24 V Distribution to the Beer-Handling Equipment |
| 35-incident | The Great Vacuum Disaster of December 2026; second page: Corrective Measures |
| 38-failsafes | Safety and Fail-Safe Design; last page: Failure Modes and Responses |
| 40-communication | Communications and Control |
| 41-fit | Design Coordination Review |
| 43-lifts | Lift Interlocks, Wall Hatches and Cable Routing |
| 44-unattended | Operator Call-Out and Automatic Checks |
| 45-arms | Barrier Arms at the Lifts |
| 46-backing | Stopping Trains at the Lifts |
| 47-brewery | Central Control Enclosure: Columbia Brewery |
| 50-turnout | Turnout Assembly |
| 51-one-controller | One Controller for Two Turnouts |
| 60-turnout-signals | Turnout Signals |
| 64-readers | Train Identification (RFID) |
| 67-wye | Reversing Sections: Wye and Triangle |
| 68-turning | Turning Trains: Two Reversing Sections |
| 70-before-power | Re-Energizing the Test Track |
| 72-software | Software |
| 72b-kitt-link | KITT LINK: The Operator Screen |
| 72c-kitt-link-full | KITT LINK: Full Layout View |
| 72d-dispatcher | Dispatcher: All Trains Planned Ahead |
| 73-code | Software: Status and Size |
| 74-labels | Identification and Labelling |
| 76-prefab | Prefabrication and Installation |
| 78-open-questions | Decisions Required |
| 80-cost | Cost Status |
| 81-layout-study | Layout Study: Which Track to Build |
| 81b-pending | Results Pending: Layouts, Trains and Dispatcher |
| 82-buying | Procurement; then Proposed Purchases for Boxing Day; Items on Hold |
| 86-next-steps | The Road to First Beer |
| 90-glossary | Terms and Abbreviations |
| 91-parts-list | Parts List by Phase |

The order of the chapters in the PDF, grouped by subject, is table G in build_draft.py, not the file number. A new chapter must be added there and to table T, or the build stops. Every page prints its chapter title and page number at the bottom.
