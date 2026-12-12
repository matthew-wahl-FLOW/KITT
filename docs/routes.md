# Routes: names, starting them, and (later) creating them

Status: **names built (2026-12-10). Renaming and creating routes from KITT LINK: design only.**

## Names

Every EX-RAIL route and automation has a number (`ROUTE(1, …)`, `</ START 1>`) and a short title
in the sketch (`kitt/ex-csb1/myAutomation.ino`). Throttles show that title. KITT LINK shows a
**descriptive name** instead, from `kitt/routes/routes.toml`:

| ID | Kind | KITT LINK name | Title on the CSB1 |
|---|---|---|---|
| 101 | route | Test lap: once round the main loop (the loco chosen in the Loco selector) | Lap test (6313) |
| 1 | route | Line up the main loop | Route: Main loop |
| 2 | route | Line up the staging siding | Route: Staging siding |
| 3 | route | Line up the delivery spur | Route: Delivery spur |
| 10 | automation | Hold the main loop until a train leaves it | Interlock: main loop |
| 20 | automation | Hold the way into the staging siding | Interlock: staging siding |
| 30 | automation | Hold the way into the delivery spur | Interlock: delivery spur |

The names live **on the Pi only**. Nothing is sent to the CSB1, and changing a name needs no
reflash. That is deliberate:

- A name can be as long and plain as it needs to be. The CSB1's titles are short and fixed at flash time.
- The CSB1 and the throttles stay exactly as flashed. A wrong name can never change what a route does.
- The number stays the key everywhere (logs, `</ START n>`, the dispatch map). KITT LINK shows
  both: `101 · Test lap: once round the main loop (the loco chosen in the Loco selector)`.

KITT LINK shows the names on the Test & routes tab (admin mode), on the Schedule tab and in the loco table's "Automated
route" column. A route in the sketch with no name in the file keeps its sketch title. A name with no
route in the sketch is shown as "not in the flashed sketch" and can't be started. A unit test
fails if a route in the flashed sketch has no descriptive name.

What each route *does* (turnouts set, blocks reserved, sensors waited for, the loco it sends out)
is read from the sketch itself, never typed by hand, so it can't drift from what is flashed.

## Starting a route from KITT LINK

KITT LINK never sends to the CSB1. The Test & routes tab's route list says, for each route, how it can be
started, or why it can't:

| Start | Which routes | Why |
|---|---|---|
| **supervised lap** | 101 | Runs as the supervised lap in the Test & routes tab's terminal (`docs/lap-test.md`), with every gate. |
| **blocked** | 1, 2, 3 | They set turnouts. A turnout may be set only after its **IR foul check** confirms nothing stands over the points. That check isn't built yet, so every turnout counts as fouled. |
| **blocked** | 10, 20, 30 | They set turnouts, and they wait for exit sensors that don't report yet, so they'd hold their blocks until someone frees them by hand. |
| **needs debug mode** | a route with no turnouts and no sensor waits (none today) | `</ START n>` would go through the Throttle window's debug mode (Pi password, every command logged), not KITT LINK. |

Route 101 also closes turnouts 1 and 2 on the CSB1. Its detail panel notes that it runs without
the foul check, since the lap test was approved before that requirement.

## Renaming and creating routes (planned, behind the Pi password)

Matthew asked for a password-protected window in KITT LINK in which routes can be named and created.
Proposed shape, for review before anything is built:

- **Where:** a "Routes" page in the Throttle window's debug mode (the same Pi-password unlock,
  `docs/throttle-design.md`), opened from KITT LINK. KITT LINK itself stays a viewer.
- **Renaming:** edits `kitt/routes/routes.toml` only (Pi side). Nothing is sent to the CSB1, so it
  needs the password only so names can't be changed by whoever walks past. Each change is logged
  with the Pi user and time.
- **Creating: two kinds, kept apart.**
  1. **Pi routes** (recommended first): a named list of turnout settings (and optionally a loco and
     blocks), stored on the Pi in `kitt/routes/routes.toml`. The dispatch service, the one
     permanent CSB1 port owner, carries them out with its usual checks: block reservations, the
     turnout interlock and **each turnout's IR foul check**. No reflash, and they can be tested in dry run.
  2. **EX-RAIL routes** in the sketch: these need a code change and a reflash, so they're edited
     on a laptop and flashed deliberately, not from a window on the Pi. The window can show them
     but not create them.
- **Checks before saving a new route:** every turnout and block named must exist in the layout
  (`kitt/layouts/oval-4x8/`). The id mustn't clash with a sketch id. A route that throws a
  turnout is saved, but it can't run until that turnout's IR foul check exists and reports clear.

Open questions for Matthew: whether Pi routes should also be able to drive a loco (or only line up
turnouts), and who besides the Pi login may rename.
