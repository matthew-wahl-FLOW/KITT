# KITT LINK: an Alarms tab (design)

Status: **design only, nothing built.** For the owner's approval. View only: nothing on the tab changes or
resets anything on the layout.

The owner's request (2026-12-12, through Mom): "have someon start working on an alrams tab for kitt link".

## 1. What it is

One list of everything that is wrong, or was wrong, from every source KITT LINK already sees, like a building
BMS alarm list. Today these signs are spread over the Monitor panes, the Sensors and System tabs, the HALT
banner, the firmware line and the lap logs. The Alarms tab puts them in one place, with when each started,
when it was last seen, whether it is still going, and what to do.

## 2. What the owner sees

### 2.1 Along the top, on every tab

An **alarm count** beside MUTE: "⚠ 2 ALARMS" in red when any **critical** alarm is active and not
acknowledged, amber for warnings only, grey "no alarms" otherwise. Clicking it opens the Alarms tab.

### 2.2 The Alarms tab

```
┌ ALARMS  Show: (•) Active ( ) All history    Severity: [Critical] [Warning] [Info]     [Acknowledge…] ┐
│ Sev.      State         Alarm                               Source            First seen  Last seen  │
│ CRITICAL  ACTIVE        Track A overload (short)            EX-CSB1           05:48:12    05:48:13   │
│ WARNING   ACTIVE · ack  Mega link silent for 2 min          Arduino Mega      05:50:01    05:52:01   │
│ WARNING   CLEARED       Occupancy unknown in 1 block (B5)   occupancy engine  05:40:00    05:41:30   │
│ INFO      HAPPENED      Mega restarted (DTR reset 1 of 3)   mega_feed         05:39:58    05:39:58   │
├────────────────────────────────────────────────────────────────────────────────────────────────────── │
│ Track A overload (short) · CRITICAL · ACTIVE since 05:48:12 (2 reports)                                │
│ What to do: cut track power if the CSB1 has not; look for a derailment, metal on the rails, or a      │
│ turnout set so a bypass shorts (B5 with T3/T4 closed, B6 with T3/T4 thrown).                           │
│ Seen: <* TRACK A ALERT OVERLOAD *> at 05:48:12 and 05:48:13 · Clears on: TRACK A NORMAL or power off   │
│ Acknowledged: not yet                                                                                  │
└────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

- **Columns:** severity, state, the alarm in plain words, the source (its **equipment tag** once the tags
  are on main, else the device name), first seen, last seen, how many reports.
- **Show:** Active (default: everything active, cleared-but-not-acknowledged, or happened-but-not-acknowledged)
  or All history (from the log, section 5).
- **Selecting an alarm** shows its details: what to do (from the docs), the raw lines that raised it, what
  clears it, and who acknowledged it when.
- **Show in…** buttons where they help: the Sensors tab row, the System device, the Monitor pane.

### 2.3 States

| State | Means | Becomes |
|---|---|---|
| **ACTIVE** | the condition is true now, **or it can't be known** (a stale or lost source counts as active) | CLEARED only when a board or the engine reports the condition gone |
| **CLEARED** | it was active, and a report showed it gone | stays listed until acknowledged; then history only |
| **HAPPENED** | a one-off event (a restart, a refused command, a guardian takeover) | stays listed until acknowledged; then history only |
| **· ack** (added to any state) | someone acknowledged it: who and when | an active alarm stays ACTIVE and listed, only its colour softens |

**Never hidden, never cleared by time.** An alarm clears only on evidence (for example `TRACK A NORMAL`, or
the Mega answering again). A source that goes quiet does not clear its alarms; it adds a "stale" alarm of its
own. Acknowledging never removes an active alarm from the list.

### 2.4 Acknowledge

**Acknowledge…** marks the selected alarms (or all shown) as seen: the Pi user, the time and an optional note
go into the alarm log. **It is UI only: it never changes, resets or sends anything** to a board, the CSB1, a
lap or the drive. Anything that resets hardware (clearing a lift fault, re-arming a board) is a later,
separately designed command path. Who may acknowledge is owner question 2 (proposed: anyone at the Pi, logged
with the Pi user).

## 3. Sources

### 3.1 Seen today (on main)

| Alarm | From | Severity (proposed) | Clears on | What to do (short) |
|---|---|---|---|---|
| Track A/B overload or short (`<* TRACK x ALERT … *>`) | CSB1 link | Critical | `TRACK x NORMAL`, or the power or restart that ends it | cut track power if not already off; look for a derailment, metal, a turnout that shorts a bypass |
| Command refused (`<X>`) | CSB1 link | Warning (happened) | acknowledge | see which command in the CSB1 pane; a program sent something the CSB1 refused |
| CSB1 restarted (`<iDCC-EX …>`) while a lap or drive ran | CSB1 link | Critical (happened) | acknowledge | the CSB1 keeps no speed or power: check the train and power |
| CSB1 link not visible (no usbmon, port held by an untapped program) | KITT LINK | Warning (active) | the link visible again | see the Monitor pane's reason; KITT LINK can't see track power |
| Mega link silent over 5 s, or LINK DOWN / port closed | Mega link | Warning (active) | lines from the Mega again | is mega_feed running? the USB cable? |
| Mega restarted, DTR reset by mega_feed, mega_feed gave up after 3 resets | Mega link | Info / Info / Critical | acknowledge (give-up: the Mega answering again) | give-up: the Mega is not running; sensors and lamp are not working |
| Track-power lamp watchdog (`WATCHDOG flash`) | Mega link | Warning (happened) | acknowledge | mega_feed stopped sending lamp letters |
| A byte the Mega didn't understand (`BAD 0xNN`), an RFID reader error (`ERR …`) | Mega link | Info (happened) | acknowledge | usually harmless; many in a row: check the cable |
| Firmware check: a different sketch or build, or the Mega not answering when asked | firmware check | Warning (active) | the right firmware reported | readings may be wrong; see the Sensors tab, Board links |
| Occupancy HALT | occupancy engine | Critical (active) | Acknowledge halt in admin mode (the engine's own latch) | check the track by eye; see the HALT banner |
| Occupancy unknown in N blocks; a lost train; an uncommissioned detector | occupancy engine | Warning (active) | the engine no longer reports it | nothing automatic may use those blocks; check by eye, place trains, commission detectors |
| A lap's or drive's "STOP NOT CONFIRMED", a guardian takeover (`mode=guardian`) | lap and drive logs, `drive_guardian` on the CSB1 link | Critical (happened) | acknowledge | cut track power by hand and check the train |
| Pi too hot (the temperature bar's red levels, or its top LED blinking) | the Pi's own temperature file, read with `pi_temp_bar` | Warning / Critical | back below the level | check the Pi's fan and airflow |
| KITT LINK can't write its log or the shared files | KITT LINK | Warning | a write succeeds again | the Pi's disk may be full |

### 3.2 Planned (each added when its feature lands, as a grey "source not built" line until then)

IR foul (`FOULED`, a turnout throw refused while fouled), turnout and route refusals (for example
`ROUTE_LOCKED`), lift, elevator and fridge faults (the lift controller's `LIFT_FAULT` state), the block huts'
RS-485 links (a hut silent or out of step), the throttle panel's "drive not answering" (PR 130).

## 4. How it works (view only)

- A pure module, `link_alarms.py` (no GTK, no device), turns what KITT LINK already holds (the MonitorState,
  the sensor book, the occupancy report, the firmware check, the lap and drive logs) into alarms with a stable
  key per source and kind, and keeps their first-seen, last-seen, count and state. It never opens a port and
  sends nothing. It joins `VIEWER_MODULES`.
- **Restart of KITT LINK:** history and acknowledgements come back from the log; whether a condition is still
  active is worked out again from live reports. Until a source has reported, its alarms are "not known yet",
  counted after a short grace period (as the firmware check does), never assumed clear.
- The "what to do" lines live in one table in `link_alarms.py`, each pointing at the doc section it comes from
  (docs/lap-test.md, docs/supervised-drive.md, docs/commissioning.md, …).

## 5. The alarm log

`services/data/alarms.jsonl` (Pi only, git-ignored like the rest of `services/data/`): one line each time an
alarm is raised, cleared, happens or is acknowledged (with who and the note). KITT LINK appends; nothing else
writes it. It is trimmed at start to the kept period (owner question 5). A line that can't be written is shown
as an alarm of its own; the tab keeps working from memory.

## 6. Build plan (small PRs, view only)

1. **This design.**
2. **`link_alarms.py`** with today's sources (3.1), the log and tests. No tab yet.
3. **The Alarms tab** and the top-bar count, Acknowledge, Show in…; snapshots.
4. **More sources** as their features land (3.2).
5. **Notifications** (sound, desktop notification), if the owner wants them.

## 7. Questions for the owner

1. **Severities:** are the three levels (critical, warning, info) and the proposed level of each alarm in 3.1
   right?
2. **Who may acknowledge:** anyone at the Pi, logged with the Pi user (recommended: it changes nothing on the
   layout), or admin mode only?
3. **Sounds and notifications:** a sound, a desktop notification, both or neither for a new critical alarm
   (recommended: a desktop notification for critical only, no sound at first)?
4. **Other outputs:** should alarms also show on EPICAC's panel or the LIVE TEST light? That would be KITT LINK
   driving a light, so a separate design and approval (recommended: later).
5. **History:** keep the log for how long (recommended: 90 days)?
6. **Tab position:** right after Monitor (recommended), or at the end?
