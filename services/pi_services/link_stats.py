"""Beer-delivery statistics for KITT LINK's Statistics tab: total beers, total volume, delivery
distance, the leaderboards, and the test laps run so far.

Sources (read only):

- the order database, services/data/orders.db, plus the admin corrections in
  services/data/kitt_adjustments.jsonl, counted by kitt_users.Users.totals(): beers per person this
  week (from Monday 00:00 local time) and all time. Deleted users are left off the leaderboards;
- only while the order database has no orders and there are no corrections: the web app's
  leaderboards, webapp/backend/data/leaderboard_weekly.json and leaderboard_all_time.json
  (``{"leaderboard": [{"name": ..., "count": beers}]}``), written by POST /leaderboard/record;
- services/data/deliveries.jsonl, one JSON object per completed delivery, written by the delivery
  service once it exists:

      {"ts": "2026-12-10T17:05:00", "train": "6313", "beers": 2, "volume_ml": 710,
       "distance_m": 11.6, "for": "Matthew Wahl"}

  ``volume_ml`` and ``distance_m`` are optional; a missing volume counts BEER_ML per beer;
- services/data/supervised_laps.log and the CSB1 sketch, for the test laps.

Nothing is invented: a figure with no source says so. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import datetime as dt
import json
import pathlib
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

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
    laps_completed: int = 0
    laps_stopped: int = 0
    last_lap: str = ""
    problems: List[str] = field(default_factory=list)


def read_leaderboard(path: pathlib.Path) -> Tuple[List[Tuple[str, int]], str]:
    """(name, beers) highest first, and a problem ("" if none). A missing file is an empty board."""
    try:
        data = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [], ""
    except (OSError, ValueError) as exc:
        return [], f"{pathlib.Path(path).name}: {exc}"
    rows = []
    for item in data.get("leaderboard", []) if isinstance(data, dict) else []:
        try:
            name, count = str(item["name"]), int(item.get("count", 0))
        except (KeyError, TypeError, ValueError):
            continue
        if name and count > 0:
            rows.append((name, count))
    return sorted(rows, key=lambda r: (-r[1], r[0].lower())), ""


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
               sketch: pathlib.Path = lsc.SKETCH, now: Optional[dt.datetime] = None) -> Stats:
    stats = Stats()
    totals = ku.Users(pathlib.Path(data_dir)).totals(now)
    stats.problems += totals.problems
    if totals.has_data:
        stats.weekly, stats.all_time = totals.leaderboard("week"), totals.leaderboard("all_time")
        ordered = totals.all_time
        ordered_source = "ordered (orders database" + (" and corrections)" if totals.adjustments else ")")
        if totals.deleted_all_time:
            ordered_source += f"; {totals.deleted_all_time} from deleted users, not on the leaderboards"
    else:
        stats.weekly, problem = read_leaderboard(pathlib.Path(webapp_data) / "leaderboard_weekly.json")
        if problem:
            stats.problems.append(problem)
        stats.all_time, problem = read_leaderboard(pathlib.Path(webapp_data) / "leaderboard_all_time.json")
        if problem:
            stats.problems.append(problem)
        ordered = sum(count for _, count in stats.all_time)
        ordered_source = "recorded on the all-time leaderboard"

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
