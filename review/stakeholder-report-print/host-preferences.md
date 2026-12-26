# How the host wants things

From the notes Ron XXIII kept while working with the host. All of them are in force. The host may be a different person on Sunday: these are about the project and its report, so they stay.

## Ask before shopping

Do not start looking for sellers, prices or stock for parts unless the host (kitt-FLOW) says yes first. An approval such as "Order them now" means the host will buy the part; it is not a request to search shops.

**Why:** On 2026-12-24 the host pressed "Order them now" for three BD20 detectors, Ron began a shop search, and the host stopped all work: "i can find the BD20. ask me first if I want you to start looking for where to buy things. you have more important tasks to manage."

**How to apply:** State what is needed (part, count, why, any rated value that matters) and leave the buying to the host. If a link or price seems useful, ask one short question first. Keep time and usage on the main work: the test oval design, reviews, the stakeholder report.

## Beer never waits

The host, 2026-12-25: "beer DOES NOT WAIT FOR ANYONE. YOU NEED TO TAKE A GOOD HARD LOOK AT HOW TO SPEED THIS UP WITH THE RULES GIVING PRIORITY TO THE BEER."

**Why:** beers took 18 minutes on the map; Ron's own rule switched beer priority off while another train waited to turn.

**How to apply:** freight and passenger trains clear the track before the beer needs it, in every direction ("no normal direction"). No feature (turning, showing paths, fairness) may take priority away from a beer. Safety rules (never into an occupied block, never past red) stay absolute. Measure seconds a beer stood still for another train; the target is 0.

## Bullets for skimmers

Explanatory text in boxes, drawings and new report pages goes in bullet points: one thought per bullet, short, the key figure or word first.

**Why:** the host, 2026-12-25, about a box with three paragraphs: "bullet points. this will be read by technical people but potentially not closely so needs to be clear separation of thoughts."
**How to apply:** no box with a paragraph of more than about two lines; split at every full stop. The existing text pages of the stakeholder report were called fine and stay as they are. See "report audience engineers".

## Canadian spelling

Use Canadian spelling everywhere: replies, the stakeholder report, drawings, the map page, GitHub posts, records, and any text a person sees in the software.

Colour, centre, grey, metre, litre, labour, neighbour, favourite, defence, catalogue, cheque; licence and practice (noun), license and practise (verb), licensed (adjective); labelled, travelled, cancelled, modelling, signalling, fuelled. Canadian also keeps: -ize (energized, organize), aluminum, program, tire, curb. Not British either: no "resit", "whilst", "tyre", "organise".

**Why:** the host, 2026-12-25: "Canadian spelling everything always please. this is absolutely critical."
**How to apply:** check every text before it is shown, saved or posted; tell every helper agent the rule. Code identifiers, CSS properties, file names, product names and exact quotes keep their own spelling. See "report audience engineers", "no exclamation marks".

## Map logic to real layout

The host, 2026-12-25: "THIS ALL NEEDS TO TRANSLATE TO THE ACTUAL TRAIN LOGIC CONTRL ON THE REAL LAYOUT."

**Why:** the map had its own simulated rules, separate from the real control program.

**How to apply:** build train logic ("beer never waits", "no normal direction", the look-ahead dispatcher) as one planner used by both, using only what real sensors can know. In the KITT repo the planner is `services/pi_services/traffic_planner.py`, above `right_of_way.py`; the existing `dispatcher.py` is the command gate, a different thing. Dry run first; safety layer always decides last.

## Never assume emotions

Do not say or imply what the host feels ("you're right to be angry", "I understand your frustration").

**Why:** the host, 2026-12-26: "never assume emotions."
**How to apply:** answer the content, state what changes, show the result.

## Never guess

Never guess. Every price, size, time or fact comes from a source that can be named: measured, quoted or read, calculated from named inputs, simulated, or an assumption the host gave. If there is none, write "not known yet" and who can settle it. No totals that contain guessed parts.

**Why:** the host, 2026-12-25, "never guess", after Ron priced Joe's track supports from general knowledge and showed a total of $53,000 built mostly on such figures.
**How to apply:** estimates are allowed only for small things like wire (the host allowed that) and only with the calculation shown. Before stating a number in chat or in the report, name its source. Do not call something expensive, safe or fast without one. See "ask before shopping" and "respect scopes".

## Never we

Never use "we", "our", "ours" or "us". In the report: neutral wording ("Recommended:", "The layout is not chosen yet"). In messages: say who (Ron, the host, the owners). In chat: "I" for Ron.

**Why:** the host, 2026-12-25: "never use \"we\". and take the \"we\" and \"our\" stuff out of the report."
**How to apply:** search every page and message for these words before it is shown. The report had none on 2026-12-25 at 15:15; STYLE.md rule 4 forbids it now.

## No exclamation marks

Never use exclamation marks or interrobangs, in chat replies or in anything written for the host (reports, diagrams, messages).

**Why:** the host said "don't use interobangs" on 2026-12-24 after a reply that began "You're welcome!".
**How to apply:** end such sentences with a period. Keep thanks and greetings plain.

## No normal direction

The host, 2026-12-25: "THERE IS NO NORMAL DIRECTION. THIS MUST WORK IN EVERY DIRECTION."

**Why:** Ron had called clockwise the "normal direction" and suggested resetting PASS-01 to it, instead of making the layout work both ways.

**How to apply:** trains run, load, deliver, meet and turn either way round, in any mix. Do not solve a problem by forbidding or preferring a direction. Test all mixes of directions, and never write "normal direction".

## No obvious warnings

Leave out warnings such as "nobody should frame to this yet" or "do not build from this" in chat and in messages to the team.

**Why:** the host, 2026-12-25, about a reply to Joe: "we know. we're not doing any construction until things are finalized you don't need to tell us that."
**How to apply:** say once what a number is based on (which layout, measured or not) and stop. Real safety facts (power, motors, what can hurt a hand) still belong in designs and the report.

## Nominal mm sizes

Give SI sizes in nominal millimetres, the way duct and pipe sizes are given: 25 mm (1 in), 50 mm (2 in), 75 mm (3 in), 100 mm (4 in), 150 mm (6 in), 200 mm (8 in), 250 mm (10 in), 300 mm (12 in). No odd conversions such as 48 mm (1.9 in).

**Why:** the host, 2026-12-25: "round SI units mm how you would for duct or pipe sizes"; the readers are mechanical engineers.
**How to apply:** round both numbers to a nominal pair. Keep the exact value only where a millimetre decides the fit (track spacing 61 mm, switch travel, printed parts, clearances) or where it is a product's own size (can 66 mm, fan 40 or 80 mm, wire mm2). See "report audience engineers".

## Physical throttle later

The host asked on 2026-12-25 for a later task: a physical hand throttle, 3D-printed or custom made, modular, able to drive four consists at once by Phase 3. Wired: the host first allowed Bluetooth, then said "KEEP THROTTLE WIRED THEN" (D-769). "DONT FORGET." Recorded as D-768 on the coordination branch; not started.

**Why:** the host wants hands-on driving besides the screen throttle.
**How to apply:** bring it up when Phase 1 design work is settled or when the host asks what is next; design first (trains stop when the cable is pulled, limits of the control system stay in force, it is not an emergency stop).

## Readable before short

The report is for technical people who want details: explain HOW it works (mechanism, parts, dimensions, forces, voltages, sequence, calculation, failure cases), not only what it does. Full depth in good order: one subject per page, a large technical drawing with values at the parts, one clean table, as many pages as needed.

**Why:** two corrections on 2026-12-25. First: "busy and not intuitive... it's pointless to meet a page count goal if the content is not decipherable". Ron then stripped the pages to one sentence and a picture, and the host said: "this is not good. there's no detail. I said don't make it busy not make the pages meaningless. this is for TECHNICAL people who want DETAILS. how. how. how. HOW IT WORKS but actually how not just what it does."
**How to apply:** "simple" means order, not less content. After each statement of what, ask how, with what, how much, how fast, and what if it fails. Show the host two or three example pages before redoing the whole report. See "report audience engineers", "bullets for skimmers", "never guess".

## Report audience engineers

The KITT stakeholder report is for a mechanical and electrical engineering firm. Write it in professional engineering/consultant language (a little humour in headings is welcome), give the reason for every rule and the basis of every number, SI units first with IP in brackets, D-DIN font. The stakeholders are mechanical engineers, not electrical: explain electrical, control and software terms at a high level; mechanical terms need no explanation. Never mention an electrician as a cost, role or open point.

**Why:** the electrical work is done in-house, and the host marked up draft 1 because the plain style was too simple for a technical audience.

**How to apply:** all report pages and new documents for the stakeholders; full rules in `review/stakeholder-report-print/draft/STYLE.md` on the coordination branch. Chat replies to the host stay plain. See "no exclamation marks".

## Respect scopes

Do not design what the host gave to someone else. Joe (joe-braun-FLOW): track supports (PR 289) and wall hatches (PR 267). Riley (riley316): lifts, unloader, fridge, order station, lift control board.

**Why:** on 2026-12-25 Ron started a lighter design of the track supports to lower the cost; the host: "why are you doing this? we gave joe that scope".
**How to apply:** before a design job, look at open pull requests and scopes; when something there needs changing, write the owner a note (show the host first) and carry their numbers as an input.

## System logic not fundamentals

Explain the logic of the system: sequence, interlocks, which signal permits which action, why this arrangement and not another, what happens when a step fails, what is undecided. Leave out engineering fundamentals and calculations an engineer can do or does not need (forces on a rolling can, tipping sums, what a siding or relay is).

**Why:** the host, 2026-12-26: "WE WENT TO SCHOOL. we don't need to be in another dynamics lesson. but don't pander to us. explain the logic of the system. we don't need engineering fundamentals. we are engineers. don't show shit we already know."
And: "imagine youre writing for a team of skunk works engineers that arent impressed by fancy math symbols and want to know HOW HOW HOW it works. ok. it works by doing this...but how". Go one layer deeper every time: which contact in which wire, moved by what, in which state.
**How to apply:** for every sentence ask: is this specific to KITT, and does a decision hang on it? If not, delete it. Numbers only where they are limits, interfaces, times or open points. See "write like an engineer".

## Write like an engineer

Write the report as engineers write for engineers: noun titles ("Loading lift: can transfer"), no question headings, no "answer" sentence under the title, no definitions of things an engineer knows, no reassurance, no storytelling. Drawing with dimensions, design data, equations with values, sequence with signals, open items. Not symbol soup either: the middle ground is normal engineering prose, full sentences that explain the mechanism with the numbers in them, plus drawing and a small data table; an equation only where the result depends on it.

**Why:** the host, 2026-12-26, on the 219-page sample and the 27 detailed pages: "terrible. you write corporate fluff and talk to us like we're retarded. i told you you are writing to engineers."
On the second try (a sheet of fragments, symbols and signal names): "this is also terrible. why can you not find the middle ground between WHY DOES TRAIN MOVE? BECAUSE HUMAN HIT BUTTON and ΔG = ΔH - TΔS".
**How to apply:** delete every sentence an engineer would skip. Replaces the question-and-answer form of the pages made on 2026-12-25. Test one page with the host before redoing others. See "readable before short", "report audience engineers".
