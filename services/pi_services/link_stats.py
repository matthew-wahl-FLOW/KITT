"""Beer-delivery statistics for KITT LINK's Statistics tab: total beers, total volume, delivery
distance, the leaderboards, and the test laps run so far.

Sources (read only):

- kitt_users.Users.totals(), which adds up three things per person, this week (from Monday 00:00
  local time) and all time: the KITT LINK orders in services/data/orders.db, the web app's
  leaderboards (webapp/backend/data/leaderboard_weekly.json and leaderboard_all_time.json,
  ``{"leaderboard": [{"name": ..., "count": beers}]}``, written by POST /leaderboard/record), and
  the admin corrections in services/data/kitt_adjustments.jsonl. The web app's own orders in
  orders.db do not say how many beers, so their beers come from its leaderboards, never twice.
  Both leaderboards list every registered user, those with 0 beers too (the owner's live record);
  deleted users are left off;
- services/data/deliveries.jsonl, one JSON object per completed delivery, written by the delivery
  service once it exists:

      {"ts": "2026-12-10T17:05:00", "train": "6313", "beers": 2, "volume_ml": 710,
       "distance_m": 11.6, "for": "Matthew Wahl"}

  ``volume_ml`` and ``distance_m`` are optional; a missing volume counts BEER_ML per beer;
- services/data/supervised_laps.log and the CSB1 sketch, for the test laps.

Consumption peaks (the owner, 2026-12-12: "peak daily, hourly, monthly, yearly consumption per person
and entire office"): ``load_consumption`` puts every beer that has a time into hour, day, month and
year buckets in the Pi's local time, for the whole office and for each person, and finds the busiest
bucket of each kind (the peak, with when it was) and the current hour, day, month and year. Only beers
with a real time are bucketed, and nothing is spread or guessed:

- a KITT LINK order counts its beers at the time it was placed (a cancelled one only the beers it
  delivered, as in the totals);
- the web app's beers come only from its leaderboards, which have no times, and its orders in
  orders.db have a time but no number of beers: neither is bucketed. The result says how many such
  beers and orders were left out;
- admin corrections change totals, not when anyone drank: they are not bucketed either (counted and
  said, like the web app's);
- a person's category is their category now (kitt_users.py); a deleted user's beers count for the
  office but get no row of their own, as on the leaderboards.

The leaderboards can show one people category only (our organisation, guests, special guests (clients),
or not set: kitt_users.py); the tiles always count everyone, and ``by_category`` adds up each category.

Nothing is invented: a figure with no source says so. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import datetime as dt
import json
import pathlib
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from services.pi_services import kitt_users as ku
from services.pi_services import link_schedule as lsc

REPO = pathlib.Path(__file__).resolve().parents[2]
WEBAPP_DATA = REPO / "webapp" / "backend" / "data"
DELIVERIES = "deliveries.jsonl"
BEER_ML = 355          # assumed volume of one beer (a standard can) when a delivery does not say


@dataclass
class Delivery:
    ts: dt.datetime
    train: str
    beers: int
    volume_ml: Optional[float]
    distance_m: Optional[float]
    for_whom: str


@dataclass
class Stats:
    beers: int = 0
    beers_source: str = ""
    volume_l: Optional[float] = None
    volume_note: str = ""
    deliveries: int = 0
    distance_m: Optional[float] = None
    distance_note: str = ""
    weekly: List[Tuple[str, int]] = field(default_factory=list)
    all_time: List[Tuple[str, int]] = field(default_factory=list)
    by_train: List[Tuple[str, int, float]] = field(default_factory=list)    # train, deliveries, metres
    category: Optional[str] = None      # the leaderboards show only this category (None: everyone)
    by_category: List[Tuple[str, int, int, int]] = field(default_factory=list)  # kitt_users.Totals.by_category
    laps_completed: int = 0
    laps_stopped: int = 0
    last_lap: str = ""
    problems: List[str] = field(default_factory=list)


def read_leaderboard(path: pathlib.Path) -> Tuple[List[Tuple[str, int]], str]:
    """(name, beers) highest first, and a problem ("" if none). A missing file is an empty board."""
    return ku.read_leaderboard(path)


def read_deliveries(path: pathlib.Path) -> Tuple[List[Delivery], int]:
    """Deliveries, and how many lines could not be read."""
    out, bad = [], 0
    try:
        lines = pathlib.Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return out, 0
    for line in lines:
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
            beers = int(raw["beers"])
            if beers < 0:
                raise ValueError("negative beers")
            volume = raw.get("volume_ml")
            distance = raw.get("distance_m")
            out.append(Delivery(dt.datetime.fromisoformat(raw["ts"]), str(raw.get("train", "")), beers,
                                float(volume) if volume is not None else None,
                                float(distance) if distance is not None else None, str(raw.get("for", ""))))
        except (ValueError, KeyError, TypeError):
            bad += 1
    return out, bad


def load_stats(data_dir: pathlib.Path = lsc.DATA_DIR, webapp_data: pathlib.Path = WEBAPP_DATA,
               sketch: pathlib.Path = lsc.SKETCH, now: Optional[dt.datetime] = None,
               category: Optional[str] = None) -> Stats:
    """``category``: the leaderboards show only that category (kitt_users member, guest, special_guest,
    or NOT_SET); None shows everyone. The tiles always count everyone."""
    stats = Stats(category=category)
    totals = ku.Users(pathlib.Path(data_dir), webapp_data=pathlib.Path(webapp_data)).totals(now)
    stats.problems += totals.problems
    stats.by_category = totals.by_category()
    # every registered user, 0 included; names that are not saved only with beers
    stats.weekly = totals.leaderboard("week", category)
    stats.all_time = totals.leaderboard("all_time", category)
    ordered = totals.all_time
    parts = []
    if totals.ordered:
        parts.append(f"{totals.ordered} on KITT LINK orders")
    if totals.web_all_time or totals.web_orders:
        parts.append(f"{totals.web_all_time} on the web app's leaderboard")
    corrections = totals.all_time - totals.ordered - totals.web_all_time
    if totals.adjustments:
        parts.append(f"{corrections:+d} in corrections")
    ordered_source = "ordered" + (f" ({', '.join(parts)})" if parts else "")
    if totals.deleted_all_time:
        ordered_source += f"; {totals.deleted_all_time} from deleted users, not on the leaderboards"

    deliveries, bad = read_deliveries(pathlib.Path(data_dir) / DELIVERIES)
    if bad:
        stats.problems.append(f"{DELIVERIES}: {bad} line(s) could not be read")
    stats.deliveries = len(deliveries)
    delivered = sum(d.beers for d in deliveries)
    if deliveries:
        stats.beers, stats.beers_source = delivered, "delivered (deliveries log)" + (
            f"; {ordered} {ordered_source}" if ordered != delivered else "")
    else:
        stats.beers, stats.beers_source = ordered, ordered_source
    if deliveries:
        measured = [d.volume_ml for d in deliveries if d.volume_ml is not None]
        assumed = sum(d.beers for d in deliveries if d.volume_ml is None)
        stats.volume_l = (sum(measured) + assumed * BEER_ML) / 1000
        stats.volume_note = "from the deliveries log" + (f"; {assumed} beer(s) counted at {BEER_ML} mL" if assumed else "")
    elif stats.beers:
        stats.volume_l = stats.beers * BEER_ML / 1000
        stats.volume_note = f"estimated at {BEER_ML} mL per beer"
    else:
        stats.volume_note = "no beers recorded yet"
    distances = [d.distance_m for d in deliveries if d.distance_m is not None]
    if distances:
        stats.distance_m = sum(distances)
        missing = len(deliveries) - len(distances)
        stats.distance_note = "on deliveries" + (f"; {missing} delivery(ies) without a distance" if missing else "")
    else:
        stats.distance_note = ("not recorded yet: the delivery train is not built" if not deliveries
                               else "the deliveries log has no distances")
    trains = {}
    for d in deliveries:
        count, metres = trains.get(d.train or "?", (0, 0.0))
        trains[d.train or "?"] = (count + 1, metres + (d.distance_m or 0.0))
    stats.by_train = sorted(((t, c, m) for t, (c, m) in trains.items()), key=lambda r: -r[2])

    runs = lsc.read_supervised(pathlib.Path(data_dir) / lsc.SUPERVISED_LOG)
    stats.laps_completed = sum(1 for r in runs if r.completed)
    stats.laps_stopped = len(runs) - stats.laps_completed
    if runs:
        stats.last_lap = f"{runs[-1].when.strftime('%Y-%m-%d %H:%M')}: {runs[-1].result}"
    return stats


def fmt_distance(metres: Optional[float]) -> str:
    if metres is None:
        return "—"
    return f"{metres / 1000:.2f} km" if metres >= 1000 else f"{metres:.1f} m"


# --------------------------------------------------------------------------------------------
# Consumption: totals and peaks by hour, day, month and year

HOUR, DAY, MONTH, YEAR = "hour", "day", "month", "year"
PERIODS = (HOUR, DAY, MONTH, YEAR)
PERIOD_TITLES = {HOUR: "Busiest hour", DAY: "Busiest day", MONTH: "Busiest month", YEAR: "Busiest year"}
CURRENT_TITLES = {HOUR: "This hour", DAY: "Today", MONTH: "This month", YEAR: "This year"}
OFFICE = "Whole office"


@dataclass(frozen=True)
class Drink:
    """Beers with a real time: one KITT LINK order."""
    ts: dt.datetime          # local time
    who: str                 # registry user id, or "?" + name for a name that is not saved
    name: str
    category: str            # kitt_users category now (NOT_SET for a name that is not saved)
    beers: int
    listed: bool             # False: a deleted user (counts for the office, no row of its own)


def bucket(when: dt.datetime, period: str) -> dt.datetime:
    """The start of the local hour, day, month or year that ``when`` is in, as a naive local wall-clock
    time: buckets go by the calendar, so a change of UTC offset (daylight time) never splits one."""
    when = when.astimezone().replace(tzinfo=None) if when.tzinfo is not None else when
    if period == HOUR:
        return when.replace(minute=0, second=0, microsecond=0)
    if period == DAY:
        return when.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == MONTH:
        return when.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return when.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)


def bucket_label(start: dt.datetime, period: str) -> str:
    """"2026-12-11 17:00-18:00", "Thu 2026-12-11", "Dec 2026", "2026"."""
    if period == HOUR:
        return f"{start:%Y-%m-%d %H}:00-{(start.hour + 1) % 24:02d}:00"
    if period == DAY:
        return f"{start:%a %Y-%m-%d}"
    if period == MONTH:
        return f"{start:%b %Y}"
    return f"{start:%Y}"


@dataclass(frozen=True)
class Peak:
    start: Optional[dt.datetime]    # local start of the busiest bucket (the earliest of a tie); None: no beers
    beers: int                      # beers in it
    ties: int                       # other buckets with as many beers
    current: int                    # beers in the bucket ``now`` is in

    def text(self, period: str) -> str:
        if self.start is None:
            return "—"
        tied = f" (+{self.ties} tied)" if self.ties else ""
        return f"{self.beers} · {bucket_label(self.start, period)}{tied}"


@dataclass
class ConsumptionRow:
    name: str
    category: str                   # kitt_users category; "" for the office row
    beers: int                      # timed beers (KITT LINK orders)
    peaks: Dict[str, Peak] = field(default_factory=dict)
    office: bool = False


@dataclass
class Consumption:
    office: ConsumptionRow
    people: List[ConsumptionRow] = field(default_factory=list)     # most timed beers first
    category: Optional[str] = None
    untimed_web_beers: int = 0      # web app leaderboard beers (no times): not bucketed
    untimed_web_orders: int = 0     # web app orders (a time, no number of beers): not bucketed
    corrections: int = 0            # corrections (not bucketed)
    corrections_beers: int = 0      # their sum
    problems: List[str] = field(default_factory=list)

    def left_out(self) -> str:
        """What is not in the buckets, and why; "" if nothing."""
        parts = []
        if self.untimed_web_beers:
            parts.append(f"{self.untimed_web_beers} web app beer(s) (its leaderboards have no times)")
        if self.untimed_web_orders:
            parts.append(f"{self.untimed_web_orders} web app order(s) (a time but no number of beers)")
        if self.corrections:
            parts.append(f"{self.corrections} correction(s), {self.corrections_beers:+d} beers (they change totals, "
                         "not when anyone drank)")
        return ("Not in the peaks: " + "; ".join(parts) + ".") if parts else ""


def peaks(drinks: List[Drink], now: dt.datetime) -> Dict[str, Peak]:
    out = {}
    for period in PERIODS:
        sums: Dict[dt.datetime, int] = {}
        for d in drinks:
            start = bucket(d.ts, period)
            sums[start] = sums.get(start, 0) + d.beers
        current = sums.get(bucket(now, period), 0)
        if not sums or max(sums.values()) <= 0:
            out[period] = Peak(None, 0, 0, current)
            continue
        top = max(sums.values())
        starts = sorted(k for k, v in sums.items() if v == top)
        out[period] = Peak(starts[0].astimezone(), top, len(starts) - 1, current)   # local, with its own offset
    return out


def read_drinks(users: ku.Users, webapp_data: pathlib.Path
                ) -> Tuple[List[Drink], List[Tuple[str, str, int]], List[str]]:
    """The timed beers (KITT LINK orders) in local time; what has no time, as (kind, category, beers)
    with kind "web beers" (leaderboard), "web order" (no beer count) or "correction"; and problems.
    Read only."""
    problems: List[str] = []
    try:
        registry = users.load()["users"]
    except ku.UserError as exc:
        registry, problems = [], [str(exc)]
    resolver = ku._Resolver(registry)       # who an order name meant when it was placed (renames)
    by_id = {u["id"]: u for u in registry}
    early = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)     # a leaderboard name: whoever used it first

    def category(name: str, when: dt.datetime) -> str:
        return ku.category_of(resolver.user(name, when))

    orders, problem = ku.read_orders(users.db_path)
    if problem:
        problems.append(problem)
    drinks: List[Drink] = []
    untimed: List[Tuple[str, str, int]] = []
    for order in orders:
        if order.beers is None:
            untimed.append(("web order", category(order.name, order.ts), 0))
            continue
        user = resolver.user(order.name, order.ts)
        if user is not None:
            drinks.append(Drink(order.ts.astimezone(), user["id"], user["name"], ku.category_of(user), order.beers,
                                not user.get("deleted")))
        else:
            drinks.append(Drink(order.ts.astimezone(), "?" + ku.key(order.name), order.name or "(no name)",
                                ku.NOT_SET, order.beers, True))
    entries, problem = ku.read_leaderboard(pathlib.Path(webapp_data) / ku.WEB_ALL_TIME)
    if problem:
        problems.append(f"web app {problem}")
    for name, beers in entries:
        untimed.append(("web beers", category(name, early), beers))
    records, bad = ku.read_jsonl(users.adjustments_path)
    for rec in records:
        delta = rec.get("delta")
        if not isinstance(delta, int) or isinstance(delta, bool):
            bad += 1
            continue
        user = by_id.get(rec.get("user_id")) if isinstance(rec.get("user_id"), str) else None
        untimed.append(("correction", ku.category_of(user) if user else category(str(rec.get("name", "")), early),
                        delta))
    if bad:
        problems.append(f"{ku.ADJUSTMENTS_FILE}: {bad} line(s) could not be read")
    return drinks, untimed, problems


def load_consumption(data_dir: pathlib.Path = lsc.DATA_DIR, webapp_data: pathlib.Path = WEBAPP_DATA,
                     now: Optional[dt.datetime] = None, category: Optional[str] = None) -> Consumption:
    """Totals and peaks by hour, day, month and year for the whole office (one category only with
    ``category``) and for each person. Read only; creates no file."""
    now = (now or dt.datetime.now()).astimezone()
    users = ku.Users(pathlib.Path(data_dir), webapp_data=pathlib.Path(webapp_data))
    drinks, untimed, problems = read_drinks(users, pathlib.Path(webapp_data))
    if category is not None:
        drinks = [d for d in drinks if d.category == category]
        untimed = [u for u in untimed if u[1] == category]
    office = ConsumptionRow(OFFICE, "", sum(d.beers for d in drinks), peaks(drinks, now), office=True)
    out = Consumption(office, category=category, problems=problems)
    by_person: Dict[str, List[Drink]] = {}
    for d in drinks:
        if d.listed:
            by_person.setdefault(d.who, []).append(d)
    for group in by_person.values():
        last = max(group, key=lambda d: d.ts)
        out.people.append(ConsumptionRow(last.name, last.category, sum(d.beers for d in group), peaks(group, now)))
    out.people.sort(key=lambda r: (-r.beers, r.name.casefold()))
    for kind, _category, beers in untimed:      # what has no time: counted and said, never bucketed
        if kind == "web order":
            out.untimed_web_orders += 1
        elif kind == "web beers":
            out.untimed_web_beers += beers
        else:
            out.corrections += 1
            out.corrections_beers += beers
    return out


def consumption_rows(c: Consumption) -> List[Tuple[str, ...]]:
    """Table rows for the Statistics tab: who, category, timed beers, busiest hour/day/month/year, then
    this hour, today, this month, this year. The office first."""
    rows = []
    for r in [c.office] + c.people:
        label = "" if r.office else ku.category_label(r.category)
        rows.append((r.name, label, str(r.beers))
                    + tuple(r.peaks[p].text(p) for p in PERIODS)
                    + tuple(str(r.peaks[p].current) for p in PERIODS))
    return rows
