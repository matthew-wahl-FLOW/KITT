"""The "beer being ordered" signal: one state, worked out on the Pi from KITT's beer queue, that every
blue light row shows the same way (EPICAC, and later the fridge, the track lift and the beer elevator).

Owner (2026-12-11/12): "for EPICAC, also have a row of blue lights that should do something special
when a beer is begin ordered (breath, or something). someone should start looking at how to also do
this for the fridge and lift and elevator."

The state comes from ``services/data/beer_queue.json`` through ``beer_orders.BeerQueue.load()``, which
only reads it. Nothing here writes the queue, places an order or talks to a board.

States (the first that applies wins):

    unknown     the queue file cannot be read or is damaged: lights off (never show a guess)
    attention   an open order needs someone to look (released mid-order): two quick pulses every 2 s
    delivering  a beer train is working on an order (in progress, dispensing, cancel pending):
                fast breathing, 2 s per breath
    queued      orders are open but no train is on one yet: slow breathing, 5 s per breath
    idle        no open orders: off

On top of any state, a NEW order (an order id not seen before) gives NEW_ORDER_S of "new": a sweep along
the row (or three quick pulses on a row that can only dim as a whole).

The single-letter code (``LETTERS``) is the proposed way to pass the state to each structure's
controller; see docs/epicac.md, section 7. A controller that hears nothing for WATCHDOG_S shows
"unknown" (off), so a stopped Pi never leaves an order looking active.

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import math
import pathlib
from dataclasses import dataclass
from typing import FrozenSet, Optional

from services.pi_services import beer_orders as bo
from services.pi_services import kitt_users as ku

UNKNOWN, ATTENTION, DELIVERING, QUEUED, IDLE = "unknown", "attention", "delivering", "queued", "idle"
STATES = (UNKNOWN, ATTENTION, DELIVERING, QUEUED, IDLE)
LETTERS = {UNKNOWN: "u", ATTENTION: "a", DELIVERING: "d", QUEUED: "q", IDLE: "i"}
NEW_LETTER = "n"            # sent instead of the state's letter while a new order is being announced
NEW_ORDER_S = 3.0
WATCHDOG_S = 5.0
BREATH_S = {DELIVERING: 2.0, QUEUED: 5.0}
FLOOR = 0.04                # the dimmest point of a breath, so the row never quite goes out mid-breath


@dataclass(frozen=True)
class Signal:
    state: str
    new: bool = False           # a new order was placed in the last NEW_ORDER_S
    order_id: Optional[int] = None   # the order the state is about (the active or first open one)
    why: str = ""

    @property
    def letter(self) -> str:
        return NEW_LETTER if self.new else LETTERS[self.state]


def state_of(queue: bo.QueueState) -> tuple:
    """(state, order id) from a loaded queue."""
    open_orders = queue.open_orders()
    flagged = next((o for o in open_orders if o.attention), None)
    if flagged is not None:
        return ATTENTION, flagged.id
    active = queue.active()
    if active is not None:
        return DELIVERING, active.id
    if open_orders:
        return QUEUED, open_orders[0].id
    return IDLE, None


class Watcher:
    """Re-reads the queue on every ``poll`` and remembers which order ids it has seen, to spot new ones.
    The first poll only learns the ids already there: starting the watcher announces nothing."""

    def __init__(self, data_dir=ku.DATA_DIR) -> None:
        self.queue = bo.BeerQueue(pathlib.Path(data_dir))
        self._seen: Optional[FrozenSet[int]] = None
        self._new_until = float("-inf")
        self._new_id: Optional[int] = None

    def poll(self, now: float) -> Signal:
        # A damaged queue (bad JSON, or a field of the wrong type that load() lets through) shows
        # unknown, never a crash and never a guess.
        try:
            loaded = self.queue.load()
            ids = frozenset(loaded.orders)
            state, order_id = state_of(loaded)
        except (bo.QueueError, TypeError, ValueError, AttributeError, RecursionError) as exc:
            return Signal(UNKNOWN, why=f"beer queue unreadable: {exc}")
        if self._seen is not None:
            fresh = ids - self._seen
            if fresh:
                self._new_until = now + NEW_ORDER_S
                self._new_id = max(fresh)
        self._seen = ids if self._seen is None else self._seen | ids
        new = now < self._new_until
        return Signal(state, new=new, order_id=self._new_id if new else order_id)


# --------------------------------------------------------------------------------------------
# What the lights do: the same curves for every blue row


def breath(t: float, period: float) -> float:
    """0..1 brightness of a slow breath: eased in and out, with a short dim rest at the bottom."""
    phase = (t % period) / period
    level = 0.5 - 0.5 * math.cos(2 * math.pi * phase)
    return FLOOR + (1 - FLOOR) * level ** 2          # squared: looks even to the eye


def row_brightness(signal: Signal, t: float, leds: int, whole_row: bool = False) -> list:
    """Brightness 0..1 for each light in a row at time ``t`` (seconds, any steady clock).
    ``whole_row``: the row can only dim all together (one PWM pin and a transistor), so a new order
    shows as three quick pulses instead of a sweep."""
    if leds <= 0:
        return []
    if signal.new and whole_row:
        phase = t % 1.0
        return [1.0 if phase < 0.5 and phase % (1 / 6) < 1 / 12 else 0.0] * leds
    if signal.new:
        # A sweep: one bright spot runs along the row twice a second with a short tail.
        pos = (t * 2 % 1.0) * leds
        return [max(0.0, 1.0 - abs(i - pos) / 1.5) for i in range(leds)]
    if signal.state in BREATH_S:
        return [breath(t, BREATH_S[signal.state])] * leds
    if signal.state == ATTENTION:
        phase = t % 2.0
        on = phase < 0.15 or 0.3 <= phase < 0.45
        return [1.0 if on else 0.0] * leds
    return [0.0] * leds                                # idle, unknown
