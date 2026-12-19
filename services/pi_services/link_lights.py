"""The layout's lights for KITT LINK's Sensors tab (owner, 2026-12-12: "add lights to the sensors tab").

VIEW ONLY: nothing here switches a light. It shows only what a board has reported, never a guess:
- **Track-power lamp** (kitt_mega): mega_feed sends a letter every second (G green, B green blinking,
  R red, F red flashing, Y yellow, O dark) and the Mega answers each with ``OK green`` ... ``OK dark``.
  mega_feed passes an answer on **only when it changes** (and again after a READY or a port open), so KITT
  LINK shows the newest answer as **live** while the Mega's link is heard (any line within 5 s) and nothing
  has happened since that could change the lamp unseen: a READY, the link closing or going down, or
  ``WATCHDOG flash`` (no letter for 3 s: the lamp then flashes red, and mega_feed would not show the next,
  unchanged answer). After one of those, or with nothing seen, the lamp is **unknown**, with the reason. When
  the Mega's link is silent, the newest answer is **last known**, with its age.
- **Every other light** the inventory lists (``kind = "light"``), by its stage: not built (planned or
  acquired), not commissioned (installed or tested), or built but not readable by KITT LINK.
- **Planned lights not in the inventory yet** (the Pi temperature bar, the block occupancy lights, the hut
  street lamps, EPICAC's rows), as placeholders that name where they are coming from. Each disappears by
  itself once an inventory light covers it.

Python 3.11 compatible. Standard library only. No GTK, no device.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, List, Mapping, Optional, Sequence, Tuple

LAMP_KEY = "light:lamp"                    # the Mega's newest lamp answer, OK green ... OK dark (rx)
LAMP_WATCHDOG_KEY = "light:lamp:watchdog"  # the newest WATCHDOG flash (rx)
LAMP_ASKED_KEY = "light:lamp:asked"        # the newest lamp letter mega_feed showed (tx; it shows changes only)
MEGA_LINK_KEY = "light:mega:link"          # the newest open / close / link down on the Mega link
LAMP_LIVE_S = 5.0                          # the Mega's link heard this recently: its newest answer is current

LAMP_STATES = {
    "green": "green steady: track power on",
    "blink": "green blinking: track power on, a train running",
    "red": "red steady: track power off",
    "flash": "red flashing: track power unknown",
    "yellow": "yellow steady: track short",
    "dark": "all dark",
}
LAMP_LETTERS = {"G": "green steady", "B": "green blinking", "R": "red steady", "F": "red flashing",
                "Y": "yellow steady", "O": "all dark"}
_OK_RE = re.compile(r"^OK (green|blink|red|flash|yellow|dark)$")

# Health words (link_system's): live, last known, unknown, not built.
LIVE, LAST_KNOWN, UNKNOWN, NOT_BUILT, UNREADABLE = "ok", "stale", "waiting", "placeholder", "unwatched"

# Planned lights the inventory does not list yet: (key, name, where, why, words that mean an inventory light
# covers it). Names and sources only; nothing about their state is claimed.
PLANNED: Tuple[Tuple[str, str, str, str, Tuple[str, ...]], ...] = (
    ("light:pi_temp_bar", "Pi temperature bar", "Mega (planned)",
     "not built: the Mega side is kitt_mega 2 (PR 109); the Pi side (pi_temp_bar.py) works out the level but "
     "nothing sends it yet", ("temperature", "pi_temp")),
    ("light:hut_lamps", "Hut street lamps", "huts (planned)", "not built: planned with the block huts",
     ("street",)),
    ("light:epicac", "EPICAC activity lights (rows)", "planned", "not built: EPICAC design, PRs 87 and 102",
     ("epicac",)),
)
OCC_WORDS = ("occupancy light", "occ_light", "block_light")
INVENTORY_NOTES = {"signal_heads": "Trackside signals: CROR design in PR 129 (owner approval pending)."}
LAMP_ITEMS = ("lamp_green", "lamp_red", "lamp_yellow")


def lamp_reading(line: str) -> Optional[str]:
    """The lamp state an ``OK ...`` answer reports ("green" ... "dark"), or None."""
    match = _OK_RE.match(line.strip())
    return match.group(1) if match else None


def is_watchdog(line: str) -> bool:
    return line.strip() == "WATCHDOG flash"


def lamp_letter(line: str) -> Optional[str]:
    """A lamp letter mega_feed sent ("G" ...), or None."""
    line = line.strip()
    return line if line in LAMP_LETTERS else None


@dataclass
class LightRow:
    key: str
    name: str
    where: str
    health: str
    now: str
    details: List[str] = field(default_factory=list)


def _age(fmt_age, now: float, ts: float) -> str:
    return fmt_age(now - ts)


def lamp_row(now: float, fmt_age, book, items: Sequence) -> LightRow:
    """The track-power lamp, from ``book`` (link_sensors.SensorBook, duck-typed: ``reading(key)`` and
    ``heard_ts(link)``)."""
    answer, watchdog = book.reading(LAMP_KEY), book.reading(LAMP_WATCHDOG_KEY)
    asked, ready, link = book.reading(LAMP_ASKED_KEY), book.reading("mega:ready"), book.reading(MEGA_LINK_KEY)
    heard = book.heard_ts("rfid")
    pins = ", ".join(f"{i.title.split(',')[-1].strip()} on {'/'.join(p.pin for p in i.pins)}"
                     for i in items if i.id in LAMP_ITEMS and i.pins)
    details = [f"LEDs: {pins}" if pins else "LEDs: not in the inventory",
               "Shown from the Mega's own answer to a letter (OK green ...), never from what was asked. mega_feed "
               "shows an answer only when it changes, so it counts as current while the Mega's link is heard."]
    if asked is not None:
        details.append(f"Last letter shown by mega_feed: {asked.value} ({LAMP_LETTERS.get(asked.value, '?')}) "
                       f"{_age(fmt_age, now, asked.ts)}")
    where = "Mega D33 / D32 / D31"

    def row(health: str, text: str) -> LightRow:
        return LightRow(LAMP_KEY, "Track-power lamp", where, health, text, details)

    # What happened after the newest answer that could change the lamp unseen, newest first.
    since = []
    if ready is not None and (answer is None or ready.ts > answer.ts):
        since.append((ready.ts, f"the Mega said READY {_age(fmt_age, now, ready.ts)} (a restart, or its answer to "
                                "mega_feed's ?) and has not answered a letter since"))
    if link is not None and link.value in ("close", "linkdown") and (answer is None or link.ts > answer.ts):
        since.append((link.ts, f"the Mega's link {'closed' if link.value == 'close' else 'went down'} "
                               f"{_age(fmt_age, now, link.ts)}"))
    if watchdog is not None and (answer is None or watchdog.ts > answer.ts):
        since.append((watchdog.ts, f"the Mega's watchdog flashed it red {_age(fmt_age, now, watchdog.ts)} (no letter "
                                   "for 3 s); mega_feed shows the next answer only if it differs from the last one"))
    if since:
        return row(UNKNOWN, "unknown: " + max(since)[1])
    if answer is None:
        if asked is not None:
            return row(UNKNOWN, "unknown: letters sent, no answer seen (is the Mega running kitt_mega?)")
        return row(UNKNOWN, "unknown: no lamp letter or answer seen (mega_feed sends them while it serves the lamp)")
    state = LAMP_STATES.get(answer.value, answer.value)
    if heard is not None and now - heard <= LAMP_LIVE_S:
        return row(LIVE, state)
    silent = f"the Mega silent for {fmt_age(now - heard)}" if heard is not None else "the Mega not heard"
    return row(LAST_KNOWN, f"last known ({silent}): {state}")


def _stage_health(stage: str) -> Tuple[str, str]:
    if stage in ("planned", "acquired", ""):
        return NOT_BUILT, f"not built ({stage or 'planned'})"
    if stage in ("installed", "tested"):
        return NOT_BUILT, f"not commissioned ({stage})"
    return UNREADABLE, "built; KITT LINK can't read it"


def _covered(items: Sequence, words: Iterable[str]) -> bool:
    words = [w.lower() for w in words]
    return any(any(w in f"{i.id} {i.title}".lower() for w in words) for i in items)


def light_rows(now: float, fmt_age, book, items: Sequence = (), blocks: Sequence[Tuple[str, str]] = ()
               ) -> List[LightRow]:
    """Every light, in order: the track-power lamp, the inventory's other lights, then planned placeholders.
    ``book``: link_sensors.SensorBook (duck-typed: ``reading(key)``). ``items``: inventory items with
    ``kind == "light"``. ``blocks``: (name, title) of the layout's blocks, for the block occupancy lights."""
    rows = [lamp_row(now, fmt_age, book, items)]
    for item in items:
        if item.id in LAMP_ITEMS:
            continue
        health, text = _stage_health(item.stage)
        board = item.board if item.board not in ("", "?") else "board not chosen"
        details = [f"Inventory: {item.id}, stage {item.stage or '?'}"]
        if item.id in INVENTORY_NOTES:
            details.append(INVENTORY_NOTES[item.id])
        details += list(item.notes)
        rows.append(LightRow(f"light:{item.id}", item.title, board, health, text, details))
    if not _covered(items, OCC_WORDS):
        for name, title in blocks:
            rows.append(LightRow(f"light:occ:{name}", f"{title} occupancy lights (1-5)", "trackside (planned)",
                                 NOT_BUILT, "not built: block occupancy lights, PRs 117 and 133",
                                 ["Five status lights per block (owner design). Nothing is wired or flashed yet."]))
    for key, name, where, why, words in PLANNED:
        if not _covered(items, words):
            rows.append(LightRow(key, name, where, NOT_BUILT, why, ["Planned; not in the inventory yet."]))
    return rows


def block_list(diagram) -> List[Tuple[str, str]]:
    """(name, title) of a layout's blocks, for the occupancy-light placeholders ([] with no layout)."""
    if diagram is None:
        return []
    return [(name, info.title) for name, info in diagram.blocks.items()]


class _NoReadings:
    def reading(self, _key):
        return None

    def heard_ts(self, _link):
        return None


def light_keys(items: Sequence = (), blocks: Sequence[Tuple[str, str]] = ()) -> List[LightRow]:
    """The rows light_rows would give with nothing reported: the keys and names, for the sensor index."""
    return light_rows(0.0, lambda _s: "", _NoReadings(), items, blocks)


_INVENTORY: List[List] = []


def inventory_lights() -> List:
    """The inventory's lights, read once per KITT LINK run (never raises: an unreadable inventory gives
    none; a later edit shows after a restart, as for the other configuration files)."""
    if not _INVENTORY:
        try:
            from services.pi_services import kitt_inventory as ki
            _INVENTORY.append([i for i in ki.load().items if i.kind == "light"])
        except (ImportError, OSError, ValueError):
            _INVENTORY.append([])
    return _INVENTORY[0]
