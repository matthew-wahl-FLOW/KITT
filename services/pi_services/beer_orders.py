"""KITT's beer order queue: the life of each beer order after it is placed, the fridge rules, and
which beer train serves it. No GTK here; every time is passed in, so all of it can be tested.

Records:

- ``orders.db`` (services/orders, OrderService) stays the record of each order: who, how many,
  when, and its status (requested, in_progress, delivered, cancelled). The web app uses the same
  database through the same service; nothing here changes how it works.
- ``beer_queue.json`` (services/data, on the Pi only, not in git) holds KITT's queue and delivery
  state, keyed by order id: beers ordered, delivered and outstanding, the queue state, the train,
  the place in the queue (first come, first served), who the order is for and their category, the
  fridge state and the answer to the big-order question. It is written whole or not at all (temporary file, fsync, rename).
- ``beer_queue_log.jsonl`` (services/data) gets one line for every state change and every answer:
  when, who, which order, the state before and after. If that line cannot be written, the change
  is undone and the caller is told nothing was changed.

States (one order at a time is served: there is one fridge and one elevator):

    queued -> in progress -> dispensing -> in progress ... -> delivered
                    \\-> waiting for restock (fridge empty: the train goes to its parking siding)
                    \\-> partially delivered (paused so the orders behind it are served first)
    any open state -> cancelled (at once), or cancel pending while a beer is being dispensed
    in progress / dispensing -> released mid-order (throttle debug, typed CONFIRM): needs attention
    cancel pending -> cancelled when throttle debug releases its train (the cancel is never lost)

Fridge rules (the owner's, 2026-12-11):

- Until the fridge sensors are set up and commissioned the fridge level is unknown: orders are
  accepted with "fridge level unknown" and no stock limit.
- Once the stock is known: available = stock - beers outstanding on open orders.
  available <= 0: a new order may queue only ONE beer. 0 < available < quantity: the person is
  offered a partial order (what is available now, the rest when the fridge is restocked). A partial
  restock delivers what it can.
- Fridge empty mid-order: the beer train goes to its parking siding (PLACEHOLDER: not defined yet)
  and may be released for driving; the order waits for a restock.
- Big order: an ongoing order needs more than the fridge holds and orders are queued behind it
  that the stock could serve. The Orders tab asks whether to pause the big order after what it
  has, serve the orders behind it in full (as many as the stock allows, in order), then resume
  the big order. Delivery never waits for the answer: until someone answers, orders are served
  first come, first served. The question goes away once it no longer applies.

Special guests (the owner, 2026-12-12): an order for a special guest (a client; the category in
kitt_users.json) is served before every other open order, automatically. It never stops the order a
beer train is already working on (a started order, like a started dispense, finishes first). Special
guests' orders among themselves are first come, first served. The category is stored on the queued
order when it is placed (``category``); an order without it (placed by an older KITT LINK) is a normal
order. An older KITT LINK ignores the field, and drops it if it rewrites the queue, which only puts
those orders back to first come, first served.

Beer trains: the locos with train type beer on the roster (6313 and 3176). An order is served by
one that is not being driven by a person; if both are, the order waits.

Delivery hardware does not exist yet. KITT LINK never advances the queue by itself: its orders
stay "queued: delivery not built yet". ``step()`` is the simulator, for tests and demos only.

Nothing here opens a serial port or talks to a board. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import pathlib
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from services.pi_services import kitt_users as ku

MAX_ORDER_QTY = ku.MAX_BEERS           # 24: shared with the Console (kitt_admin) and the order box
QUEUE_FILE = "beer_queue.json"
LOG_FILE = "beer_queue_log.jsonl"
DEFAULT_BEER_TRAINS = (6313, 3176)     # roster type "beer"; KITT LINK passes the roster's own list
PARKING_SIDING = "the beer trains' parking siding (PLACEHOLDER: not defined yet)"

QUEUED = "queued"
IN_PROGRESS = "in progress"
DISPENSING = "dispensing"
WAITING_RESTOCK = "waiting for restock"
PARTIAL = "partially delivered"
CANCEL_PENDING = "cancel pending"
CANCELLED = "cancelled"
DELIVERED = "delivered"
RELEASED = "released mid-order"
STATES = (QUEUED, IN_PROGRESS, DISPENSING, WAITING_RESTOCK, PARTIAL, CANCEL_PENDING, CANCELLED, DELIVERED,
          RELEASED)
FINAL = (CANCELLED, DELIVERED)
WITH_TRAIN = (IN_PROGRESS, DISPENSING, CANCEL_PENDING)       # a beer train is working on the order
# orders.db status for each queue state (services/orders ALLOWED_STATUSES)
DB_STATUS = {QUEUED: "requested", IN_PROGRESS: "in_progress", DISPENSING: "in_progress",
             WAITING_RESTOCK: "in_progress", PARTIAL: "in_progress", CANCEL_PENDING: "in_progress",
             RELEASED: "in_progress", DELIVERED: "delivered", CANCELLED: "cancelled"}

RELEASE_NOTE = "released mid-order: check for beer on the train / in the elevator"
RELEASE_WARNING = ("This beer train is on an order. Releasing it ends KITT's control of the order: there may "
                   "be beer on the train or in the elevator. Type CONFIRM to release it.")
NOT_BUILT = "delivery not built yet"
FRIDGE_NOT_SET_UP = "fridge level unknown: fridge sensors not set up yet"
FRIDGE_NO_READING = "fridge level unknown: no reading from the fridge sensors"

# OrderCheck kinds
CHECK_UNKNOWN = "unknown"     # fridge level unknown: accepted, no stock limit
CHECK_OK = "ok"               # enough beer free
CHECK_WAIT = "wait"           # nothing free; a 1-beer order is allowed and waits for a restock
CHECK_LIMITED = "limited"     # nothing free; a new order may queue only 1 beer (asked for more)
CHECK_PARTIAL = "partial"     # some free, fewer than asked: offer a partial order
CHOICE_PARTIAL = "partial"    # the person accepted the partial order (what is free now, the rest later)


class QueueError(ku.UserError):
    """A queue request that cannot be done; the message is plain English for the screen."""


def for_label(category: str) -> str:
    """The category as said after a name on the queue: "special guest, client", "our organisation";
    "" when not set."""
    return {ku.MEMBER: "our organisation", ku.GUEST: "guest", ku.SPECIAL_GUEST: "special guest, client"}.get(
        category, "")


def for_whom(name: str, category: str) -> str:
    """Who a delivery is for: "Pat Example (special guest, client)", or the name alone when not set."""
    label = for_label(category)
    return f"{name} ({label})" if label else name


SPECIAL_NOTE = "SPECIAL GUEST (client): served before other orders"


def _plural(n: int, word: str = "beer") -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


# --------------------------------------------------------------------------------------------
# Data


@dataclass(frozen=True)
class Fridge:
    """What KITT knows about the fridge. ``stock`` counts only when the sensors are commissioned."""
    commissioned: bool = False
    stock: Optional[int] = None

    @property
    def known(self) -> bool:
        return self.commissioned and self.stock is not None

    def text(self) -> str:
        if not self.commissioned:
            return FRIDGE_NOT_SET_UP
        if self.stock is None:
            return FRIDGE_NO_READING
        return f"fridge: {_plural(self.stock)}"


@dataclass
class QueuedOrder:
    id: int
    name: str
    ordered: int
    seq: int                          # place in the queue: first come, first served
    placed: str = ""
    by: str = ""
    delivered: int = 0
    state: str = QUEUED
    train: Optional[int] = None
    dispensing: int = 0               # beers being dispensed now (0 or 1)
    fridge_note: str = ""             # "fridge level unknown" when it was accepted that way
    partial_now: Optional[int] = None  # accepted as a partial order: this many were free then
    note: str = ""                    # the latest thing to know (waiting for a train, parking siding, ...)
    attention: str = ""               # someone must look (released mid-order)
    finished: str = ""                # when it was delivered or cancelled
    category: str = ""                # the person's category when it was placed (kitt_users); "" not set

    @property
    def special(self) -> bool:
        """A special guest's order: served before every other open order."""
        return self.category == ku.SPECIAL_GUEST

    @property
    def for_whom(self) -> str:
        """Who the delivery is for, with their category when set."""
        return for_whom(self.name, self.category)

    @property
    def outstanding(self) -> int:
        """Beers still to come out of the fridge for this order."""
        if self.state in FINAL:
            return 0
        if self.state == CANCEL_PENDING:
            return self.dispensing
        return max(0, self.ordered - self.delivered)

    @property
    def open(self) -> bool:
        return self.state not in FINAL

    def to_json(self) -> dict:
        return dataclasses.asdict(self)

    @classmethod
    def from_json(cls, raw: dict) -> "QueuedOrder":
        names = {f.name for f in dataclasses.fields(cls)}
        order = cls(**{k: v for k, v in raw.items() if k in names})
        if order.state not in STATES:
            raise ValueError(f"unknown state {order.state!r}")
        return order


@dataclass
class QueueState:
    orders: Dict[int, QueuedOrder] = field(default_factory=dict)
    fridge: Fridge = Fridge()
    next_seq: int = 1
    # The accepted big-order plan: {"order": id, "by", "ts", "paused": bool, "serve_first": [ids]}
    plan: Optional[dict] = None
    declined: Dict[int, str] = field(default_factory=dict)   # order id -> who kept first come, first served

    def open_orders(self) -> List[QueuedOrder]:
        return sorted((o for o in self.orders.values() if o.open), key=lambda o: o.seq)

    def active(self) -> Optional[QueuedOrder]:
        """The order a beer train is working on now (at most one)."""
        return next((o for o in self.open_orders() if o.state in WITH_TRAIN), None)

    def outstanding(self) -> int:
        return sum(o.outstanding for o in self.orders.values())

    def available(self) -> Optional[int]:
        """Beers free for new orders, or None while the fridge level is unknown."""
        if not self.fridge.known:
            return None
        return self.fridge.stock - self.outstanding()


@dataclass(frozen=True)
class OrderCheck:
    kind: str                 # CHECK_*
    qty: int                  # asked for
    allowed: int              # beers this order may queue (qty, or 1 when limited)
    free: Optional[int]       # beers free for new orders now (None: fridge level unknown)
    message: str


@dataclass(frozen=True)
class BigOrderPrompt:
    order: int
    name: str
    outstanding: int
    stock: int
    serve: Tuple[Tuple[int, str, int], ...]      # (order id, name, beers) served first if accepted

    def text(self) -> str:
        who = ", ".join(f"{name} ({_plural(n)})" for _i, name, n in self.serve)
        return (f"{self.name}'s order still needs {_plural(self.outstanding)}, but the fridge holds "
                f"{self.stock}. Pause it after what it has, serve the {_plural(len(self.serve), 'order')} "
                f"behind it in full ({who}), then resume it?")


@dataclass(frozen=True)
class Row:
    """One line of the Orders tab's live queue."""
    position: str
    id: int
    name: str
    ordered: int
    delivered: int
    outstanding: int
    state: str
    train: str
    note: str
    can_cancel: bool
    can_requeue: bool
    attention: bool
    category: str = ""        # kitt_users category of the person the order is for ("" not set)

    @property
    def for_whom(self) -> str:
        return for_whom(self.name, self.category)


@dataclass(frozen=True)
class PlaceResult:
    ok: bool
    message: str
    check: Optional[OrderCheck] = None
    order_id: Optional[int] = None
    needs: str = ""           # "", CHECK_PARTIAL or CHECK_LIMITED: ask the person, then place again


# --------------------------------------------------------------------------------------------
# Pure rules


def check_order(state: QueueState, qty: int) -> OrderCheck:
    """The owner's fridge rules for a new order of ``qty`` beers."""
    free = state.available()
    if free is None:
        return OrderCheck(CHECK_UNKNOWN, qty, qty, None,
                          "Fridge level unknown (fridge sensors not set up yet): the order is accepted with "
                          "no stock limit.")
    if free >= qty:
        return OrderCheck(CHECK_OK, qty, qty, free, f"{_plural(free)} free in the fridge.")
    if free <= 0:
        if qty == 1:
            return OrderCheck(CHECK_WAIT, qty, 1, free,
                              "No beer in the fridge is free for new orders: this beer waits for the fridge "
                              "to be restocked.")
        return OrderCheck(CHECK_LIMITED, qty, 1, free,
                          f"No beer in the fridge is free for new orders (the orders already queued need all "
                          f"{state.fridge.stock}). A new order can queue only 1 beer; it is served after the "
                          "fridge is restocked.")
    return OrderCheck(CHECK_PARTIAL, qty, qty, free,
                      f"Only {_plural(free)} {'is' if free == 1 else 'are'} free in the fridge now. Order "
                      f"{free} now and the other {qty - free} when the fridge is restocked?")


def _ongoing(state: QueueState) -> Optional[QueuedOrder]:
    return next((o for o in state.open_orders() if o.state in (IN_PROGRESS, DISPENSING, WAITING_RESTOCK)), None)


def _fits_in_order(orders: Iterable[QueuedOrder], stock: int) -> List[QueuedOrder]:
    """The orders, in queue order, that the stock serves in full; stops at the first that does not fit,
    so nobody further back jumps ahead of someone waiting."""
    out, left = [], stock
    for o in orders:
        if o.outstanding > left:
            break
        out.append(o)
        left -= o.outstanding
    return out


def big_order_prompt(state: QueueState) -> Optional[BigOrderPrompt]:
    """The big-order question, if it applies now; computed from the state every time, so it goes away
    as soon as it no longer applies (the order finished, the stock changed, someone answered)."""
    if not state.fridge.known or state.plan is not None:
        return None
    big = _ongoing(state)
    if big is None or big.id in state.declined:
        return None
    stock = state.fridge.stock
    if big.outstanding <= stock:
        return None
    behind = [o for o in state.open_orders() if o.state == QUEUED and o.seq > big.seq]
    serve = _fits_in_order(behind, stock - (big.dispensing if big.state == DISPENSING else 0))
    if not serve:
        return None
    return BigOrderPrompt(big.id, big.name, big.outstanding, stock,
                          tuple((o.id, o.name, o.outstanding) for o in serve))


def service_order(state: QueueState) -> List[QueuedOrder]:
    """Open orders in the order they will be served: the one on a train, then special guests' orders
    (first come, first served among them), then (while a big-order plan runs) the orders served first,
    then first come, first served; released orders last."""
    opened = state.open_orders()
    first = [o for o in opened if o.state in WITH_TRAIN]
    special = [o for o in opened if o.special and o not in first and o.state != RELEASED]
    serve_ids = list((state.plan or {}).get("serve_first") or []) if (state.plan or {}).get("paused") else []
    planned = [state.orders[i] for i in serve_ids
               if i in state.orders and state.orders[i].state == QUEUED and state.orders[i] not in special]
    rest = [o for o in opened if o not in first and o not in special and o not in planned and o.state != RELEASED]
    return first + special + planned + rest + [o for o in opened if o.state == RELEASED]


def free_trains(beer_trains: Sequence[int], user_driven: Iterable[int], state: QueueState) -> List[int]:
    """Beer trains not driven by a person and not on another order."""
    driven = {int(t) for t in user_driven}
    busy = {o.train for o in state.open_orders() if o.state in WITH_TRAIN and o.train is not None}
    return [t for t in beer_trains if t not in driven and t not in busy]


def state_text(order: QueuedOrder, delivery_built: bool = False) -> str:
    if order.state == QUEUED:
        return QUEUED if delivery_built else f"{QUEUED}: {NOT_BUILT}"
    if order.state == DISPENSING:
        return f"dispensing {_plural(order.dispensing)}"
    if order.state == WAITING_RESTOCK:
        return "waiting for restock"
    if order.state == PARTIAL:
        return "partially delivered: paused"
    if order.state == CANCEL_PENDING:
        return "cancel pending: the beer being dispensed finishes first"
    if order.state == RELEASED:
        return "RELEASED MID-ORDER: needs attention"
    return order.state


def rows(state: QueueState, delivery_built: bool = False) -> List[Row]:
    out = []
    position = 0
    ahead = 0           # beers the orders ahead of this one still need (known fridge only)
    for o in service_order(state):
        if o.state != RELEASED:
            position += 1
        waits = ""
        if state.fridge.known and o.state == QUEUED and o.outstanding > state.fridge.stock - ahead:
            waits = ("waits for a restock: the fridge cannot fill it after the orders ahead"
                     if ahead < state.fridge.stock else "waits for a restock: the orders ahead need the fridge's beer")
        ahead += o.outstanding if o.state != RELEASED else 0
        notes = [n for n in (o.attention, SPECIAL_NOTE if o.special else "", o.note, waits, o.fridge_note,
                             (f"partial order: {o.partial_now} free when ordered, the rest after a restock"
                              if o.partial_now is not None else "")) if n]
        out.append(Row(str(position) if o.state != RELEASED else "—", o.id, o.name, o.ordered, o.delivered,
                       o.outstanding, state_text(o, delivery_built), str(o.train) if o.train is not None else "—",
                       "; ".join(notes), o.state != CANCEL_PENDING, o.state == RELEASED, bool(o.attention),
                       o.category))
    return out


def finished_rows(state: QueueState, limit: int = 8) -> List[QueuedOrder]:
    """The newest delivered or cancelled orders, newest first."""
    done = [o for o in state.orders.values() if not o.open]
    return sorted(done, key=lambda o: (o.finished, o.seq), reverse=True)[:limit]


# --------------------------------------------------------------------------------------------
# The queue on disk


class BeerQueue:
    """The beer queue in ``data_dir``. Every change re-reads the file, makes the change, writes the
    whole file, then logs it (undone if the log line cannot be written), then mirrors the order's
    status into orders.db."""

    def __init__(self, data_dir: pathlib.Path = ku.DATA_DIR, beer_trains: Sequence[int] = DEFAULT_BEER_TRAINS,
                 db_path: Optional[pathlib.Path] = None, clock: Optional[Callable[[], dt.datetime]] = None,
                 delivery_built: bool = False) -> None:
        self.data_dir = pathlib.Path(data_dir)
        self.path = self.data_dir / QUEUE_FILE
        self.log_path = self.data_dir / LOG_FILE
        self.db_path = pathlib.Path(db_path) if db_path is not None else self.data_dir / ku.ORDERS_DB
        self.beer_trains = tuple(int(t) for t in beer_trains)
        self.delivery_built = delivery_built
        self._clock = clock or ku.now_local
        self.problems: List[str] = []         # orders.db mirror problems (the queue itself was saved)

    # -- file -------------------------------------------------------------------------------

    def load(self) -> QueueState:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return QueueState()
        except (OSError, ValueError) as exc:
            raise QueueError(f"Cannot read {QUEUE_FILE}: {exc}") from exc
        try:
            fridge = raw.get("fridge") or {}
            stock = fridge.get("stock")
            if stock is not None and (isinstance(stock, bool) or not isinstance(stock, int) or stock < 0):
                raise ValueError(f"fridge stock {stock!r}")
            state = QueueState(
                orders={int(k): QueuedOrder.from_json(v) for k, v in (raw.get("orders") or {}).items()},
                fridge=Fridge(bool(fridge.get("commissioned", False)), stock),
                next_seq=int(raw.get("next_seq", 1)),
                plan=raw.get("plan") or None,
                declined={int(k): str(v) for k, v in (raw.get("declined") or {}).items()})
        except (AttributeError, TypeError, ValueError) as exc:
            raise QueueError(f"{QUEUE_FILE} is damaged: {exc}") from exc
        state.next_seq = max([state.next_seq] + [o.seq + 1 for o in state.orders.values()])
        return state

    def _dump(self, state: QueueState) -> str:
        data = {"version": 1, "next_seq": state.next_seq,
                "fridge": {"commissioned": state.fridge.commissioned, "stock": state.fridge.stock},
                "plan": state.plan, "declined": {str(k): v for k, v in state.declined.items()},
                "orders": {str(k): o.to_json() for k, o in sorted(state.orders.items())}}
        return json.dumps(data, indent=2, ensure_ascii=False) + "\n"

    def _commit(self, before: QueueState, state: QueueState, events: List[dict]) -> None:
        """Save, log every event, then mirror changed orders into orders.db. The events of one change go
        into the log in one write: a failure leaves none of them (and the change is undone)."""
        if not events:
            return
        old = ku.file_snapshot(self.path)
        ku.atomic_write_text(self.path, self._dump(state))
        try:
            ku.append_jsonl_all(self.log_path, events)
        except OSError as exc:
            raise QueueError(str(ku.audit_failed(exc, lambda: ku.put_back(self.path, old)))
                             .replace("audit log", "beer queue log")) from exc
        for ident, order in state.orders.items():
            was = before.orders.get(ident)
            if was is None and order.state == QUEUED:
                continue            # just placed: orders.db already says "requested"
            if was is None or (DB_STATUS[was.state], was.delivered) != (DB_STATUS[order.state], order.delivered):
                self._mirror(order)

    def _mirror(self, order: QueuedOrder) -> None:
        """orders.db keeps the order's status; delivered beers go in its metadata (a cancelled order that
        delivered some still counts those)."""
        try:
            from services.orders.storage import OrderStorage

            storage = OrderStorage(self.db_path)
            record = storage.get_order(order.id)
            if record is None:
                self.problems.append(f"order {order.id} is not in {self.db_path.name}")
                return
            metadata = dict(record.metadata)
            metadata["delivered_beers"] = order.delivered
            storage.update_order_status(order.id, DB_STATUS[order.state], metadata=metadata)
        except Exception as exc:          # the queue was saved; say the database is behind
            self.problems.append(f"{self.db_path.name} not updated for order {order.id}: {exc}")

    def _event(self, order: Optional[QueuedOrder], event: str, by: str, before: str = "", **extra) -> dict:
        record = {"ts": ku.iso(self._clock()), "by": by, "event": event}
        if order is not None:
            record.update(order=order.id, name=order.name, ordered=order.ordered, delivered=order.delivered,
                          train=order.train, state=order.state)
            if before:
                record["before"] = before
        record.update(extra)
        return record

    @staticmethod
    def _copy(state: QueueState) -> QueueState:
        return QueueState({k: dataclasses.replace(o) for k, o in state.orders.items()}, state.fridge,
                          state.next_seq, json.loads(json.dumps(state.plan)) if state.plan else None,
                          dict(state.declined))

    def _need(self, state: QueueState, order_id: int) -> QueuedOrder:
        order = state.orders.get(int(order_id))
        if order is None:
            raise QueueError(f"Order {order_id} is not in the beer queue.")
        return order

    # -- reading ----------------------------------------------------------------------------

    def fridge(self) -> Fridge:
        return self.load().fridge

    def check(self, qty: int) -> OrderCheck:
        return check_order(self.load(), qty)

    def prompt(self) -> Optional[BigOrderPrompt]:
        return big_order_prompt(self.load())

    def rows(self) -> List[Row]:
        return rows(self.load(), self.delivery_built)

    def fridge_line(self) -> str:
        """The fridge status line for the Orders tab."""
        state = self.load()
        if not state.fridge.known:
            return state.fridge.text() + ". Orders are accepted with no stock limit."
        free = state.available()
        return (f"{_plural(state.fridge.stock)} in the fridge, {_plural(state.outstanding())} still to deliver on "
                f"open orders, {max(free, 0)} free for new orders"
                + (" (a new order can queue only 1 beer)." if free <= 0 else "."))

    def order_for_train(self, train: int) -> Optional[QueuedOrder]:
        """The open order a beer train is working on (for the throttle's release warning)."""
        return next((o for o in self.load().open_orders() if o.train == int(train) and o.state in WITH_TRAIN), None)

    # -- placing ----------------------------------------------------------------------------

    def add(self, order_id: int, name: str, qty: int, by: str, check: Optional[OrderCheck] = None,
            category: str = "") -> QueuedOrder:
        """Put an order already recorded in orders.db at the back of the queue (a special guest's order:
        behind the other special guests' orders, ahead of everyone else's). ``category``: the person's
        kitt_users category."""
        if isinstance(qty, bool) or not isinstance(qty, int) or not 1 <= qty <= MAX_ORDER_QTY:
            raise QueueError(f"Beers must be a whole number from 1 to {MAX_ORDER_QTY}.")
        before = self.load()
        state = self._copy(before)
        if int(order_id) in state.orders:
            raise QueueError(f"Order {order_id} is already in the beer queue.")
        check = check or check_order(state, qty)
        order = QueuedOrder(int(order_id), name, qty, state.next_seq, ku.iso(self._clock()), by,
                            fridge_note="fridge level unknown" if check.kind == CHECK_UNKNOWN else "",
                            partial_now=check.free if check.kind == CHECK_PARTIAL else None,
                            category=category if category in ku.CATEGORIES else "")
        state.next_seq += 1
        state.orders[order.id] = order
        self._commit(before, state, [self._event(order, "queued", by, check=check.kind,
                                                 category=order.category or "not set")])
        return order

    def place(self, users: ku.Users, name: str, qty: int, by: str, new: bool = False,
              choice: str = "") -> PlaceResult:
        """Check the fridge rules, (add the name when ``new``), record the order through the order
        service and queue it. A partial or limited order is not placed until the person has chosen:
        ``needs`` says which question to ask; place again with ``choice=CHOICE_PARTIAL`` (partial) or
        with ``qty=1`` (limited)."""
        if isinstance(qty, bool) or not isinstance(qty, int) or not 1 <= qty <= MAX_ORDER_QTY:
            return PlaceResult(False, f"The quantity must be 1 to {MAX_ORDER_QTY}.")
        try:
            check = self.check(qty)
        except QueueError as exc:
            return PlaceResult(False, str(exc))
        if check.kind == CHECK_LIMITED:
            return PlaceResult(False, check.message, check, needs=CHECK_LIMITED)
        if check.kind == CHECK_PARTIAL and choice != CHOICE_PARTIAL:
            return PlaceResult(False, check.message, check, needs=CHECK_PARTIAL)
        added = ""
        try:
            if new:
                name = users.add(name, by=by)
                added = f"Added {name}. "
            saved = users.find(name)
            if saved is None:
                return PlaceResult(False, f"No saved name \"{' '.join(str(name).split())}\". Add it first.", check)
            record = users.place_order(saved, qty, by=by)
        except ku.UserError as exc:
            return PlaceResult(False, added + str(exc), check)
        except Exception as exc:          # the order database: report it, never break the window
            return PlaceResult(False, added + f"The order was not recorded: {exc}", check)
        ident = int(record.order_id)
        try:
            category = users.category(saved)
        except ku.UserError:
            category = ""
        try:
            self.add(ident, saved, qty, by, check, category)
        except (ku.UserError, OSError) as exc:
            try:
                from services.orders.api import OrderService

                OrderService(db_path=self.db_path).update_status(ident, "cancelled")
            except Exception:
                pass
            return PlaceResult(False, added + f"Order {ident} was recorded but could not be queued, so it was "
                               f"cancelled: {exc}", check, ident)
        text = added + f"Ordered {_plural(qty)} for {for_whom(saved, category)} (order {ident})."
        if category == ku.SPECIAL_GUEST:
            text += " A special guest's order: it is served before other orders."
        if check.kind == CHECK_UNKNOWN:
            text += " Fridge level unknown: accepted with no stock limit."
        elif check.kind == CHECK_PARTIAL:
            text += f" {check.free} now, the other {qty - check.free} after the fridge is restocked."
        elif check.kind == CHECK_WAIT:
            text += " It waits for the fridge to be restocked."
        if not self.delivery_built:
            text += " Delivery is not built yet: it waits in the queue."
        return PlaceResult(True, text, check, ident)

    # -- changes anyone on the Orders tab may make -----------------------------------------------

    def cancel(self, order_id: int, by: str) -> str:
        """Cancel an order. At once, unless a beer is being dispensed for it: then it is cancel pending
        and becomes cancelled (and the train released) when that dispense finishes."""
        before = self.load()
        state = self._copy(before)
        order = self._need(state, order_id)
        if not order.open:
            raise QueueError(f"Order {order.id} is already {order.state}.")
        was = order.state
        if order.state == CANCEL_PENDING:
            raise QueueError(f"Order {order.id} is already being cancelled.")
        if order.state == DISPENSING:
            order.state = CANCEL_PENDING
            order.note = f"cancel asked by {by}: the beer being dispensed finishes first"
            message = (f"Order {order.id} for {order.name}: a beer is being dispensed. It finishes first, then the "
                       "order is cancelled and the train released.")
        else:
            self._finish_cancel(state, order, by)
            message = f"Cancelled order {order.id} for {order.name} ({order.delivered} of {order.ordered} delivered)."
        self._commit(before, state, [self._event(order, "cancel", by, was)])
        return message

    def _finish_cancel(self, state: QueueState, order: QueuedOrder, by: str) -> None:
        if order.train is not None:
            order.note = f"cancelled by {by}; train {order.train} released"
        else:
            order.note = f"cancelled by {by}"
        order.state, order.train, order.dispensing = CANCELLED, None, 0
        order.finished = ku.iso(self._clock())
        self._drop_from_plan(state, order)

    def _drop_from_plan(self, state: QueueState, order: QueuedOrder) -> None:
        if state.plan is not None and state.plan.get("order") == order.id:
            state.plan = None
        state.declined.pop(order.id, None)

    def answer_big_order(self, order_id: int, accept: bool, by: str) -> str:
        """Answer the big-order question for ``order_id``. Refused if it no longer applies."""
        before = self.load()
        state = self._copy(before)
        prompt = big_order_prompt(state)
        if prompt is None or prompt.order != int(order_id):
            raise QueueError("That question no longer applies: nothing was changed.")
        big = state.orders[prompt.order]
        events = [self._event(big, "big_order_answer", by, answer="serve the orders behind first" if accept
                              else "first come, first served", serve=[i for i, _n, _b in prompt.serve])]
        if not accept:
            state.declined[big.id] = by
            self._commit(before, state, events)
            return f"First come, first served: {big.name}'s order carries on."
        state.plan = {"order": big.id, "by": by, "ts": ku.iso(self._clock()), "paused": False, "serve_first": []}
        if big.state == DISPENSING:
            message = (f"{big.name}'s order pauses when the beer being dispensed is done; the orders behind it "
                       "are served next.")
        else:
            events.append(self._pause(state, big, by))
            message = f"{big.name}'s order is paused after {big.delivered} of {big.ordered}; the orders behind it are served next."
        self._commit(before, state, events)
        return message

    def _pause(self, state: QueueState, big: QueuedOrder, by: str) -> dict:
        was = big.state
        stock = state.fridge.stock if state.fridge.known else 0
        behind = [o for o in state.open_orders() if o.state == QUEUED and o.seq > big.seq]
        serve = _fits_in_order(behind, stock)
        state.plan["paused"] = True
        state.plan["serve_first"] = [o.id for o in serve]
        released = big.train
        big.state, big.train, big.dispensing = PARTIAL, None, 0
        big.note = (f"paused after {big.delivered} of {big.ordered} so the orders behind it are served first"
                    + (f"; train {released} released" if released is not None else ""))
        return self._event(big, "paused", by, was, serve_first=state.plan["serve_first"])

    # -- changes from throttle debug and admin mode ------------------------------------------------

    def release_mid_order(self, order_id: int, by: str, confirmed: bool = False) -> str:
        """Throttle debug: take a beer train off its order. Refused unless ``confirmed`` (typed CONFIRM).
        The order needs attention afterwards: there may be beer on the train or in the elevator."""
        if confirmed is not True:
            raise QueueError("Not released: releasing a beer train mid-order needs typed CONFIRM.")
        before = self.load()
        state = self._copy(before)
        order = self._need(state, order_id)
        if order.state not in WITH_TRAIN:
            raise QueueError(f"Order {order.id} has no train working on it ({order.state}).")
        was, train = order.state, order.train
        if was == CANCEL_PENDING:           # someone cancelled it: releasing the train finishes the cancel
            asked = order.note
            self._finish_cancel(state, order, by)
            order.attention = RELEASE_NOTE
            order.note = f"{asked}; cancelled when train {train} was released by {by}"
            self._commit(before, state, [self._event(order, "released_mid_order", by, was, released_train=train,
                                                     warning=RELEASE_NOTE, cancel_finished=True)])
            return (f"Train {train} released from order {order.id} ({order.name}). The order was being cancelled: "
                    "it is now cancelled. Check for beer on the train and in the elevator.")
        order.state, order.train, order.dispensing = RELEASED, None, 0
        order.attention = RELEASE_NOTE
        order.note = f"train {train} released by {by}"
        self._drop_from_plan(state, order)
        self._commit(before, state, [self._event(order, "released_mid_order", by, was, released_train=train,
                                                 warning=RELEASE_NOTE)])
        return (f"Train {train} released from order {order.id} ({order.name}). Check for beer on the train and "
                "in the elevator.")

    def requeue(self, order_id: int, by: str) -> str:
        """Put a released order back in its place in the queue (after someone checked the train and the
        elevator)."""
        before = self.load()
        state = self._copy(before)
        order = self._need(state, order_id)
        if order.state != RELEASED:
            raise QueueError(f"Order {order.id} was not released mid-order ({order.state}).")
        order.state, order.attention = QUEUED, ""
        order.note = f"put back in the queue by {by}"
        self._commit(before, state, [self._event(order, "requeued", by, RELEASED)])
        return f"Order {order.id} for {order.name} is back in the queue."

    def set_fridge(self, commissioned: bool, stock: Optional[int], by: str) -> str:
        """The fridge sensors' state: commissioned or not, and the stock they read (None: no reading).
        A restock clears earlier "first come, first served" answers, so the big-order question can be
        asked again."""
        if stock is not None and (isinstance(stock, bool) or not isinstance(stock, int) or stock < 0):
            raise QueueError("The fridge stock must be a whole number, 0 or more.")
        before = self.load()
        state = self._copy(before)
        old = state.fridge
        state.fridge = Fridge(bool(commissioned), stock)
        if stock is not None and (old.stock is None or stock > old.stock):
            state.declined.clear()
        self._commit(before, state, [self._event(None, "fridge", by,
                                                 fridge_before={"commissioned": old.commissioned, "stock": old.stock},
                                                 fridge_after={"commissioned": state.fridge.commissioned,
                                                               "stock": state.fridge.stock})])
        return state.fridge.text()

    def restock(self, stock: int, by: str) -> str:
        """The fridge now holds ``stock`` beers (commissioned sensors only)."""
        if not self.load().fridge.commissioned:
            raise QueueError(FRIDGE_NOT_SET_UP + ": a restock cannot be counted.")
        return self.set_fridge(True, stock, by)

    # -- the simulator (tests and demos only: the delivery hardware does not exist) ---------------

    def step(self, user_driven: Iterable[int] = (), by: str = "simulator") -> List[str]:
        """Advance the queue by one action and say what happened. One order is served at a time."""
        before = self.load()
        state = self._copy(before)
        events: List[dict] = []
        said: List[str] = []
        active = state.active()
        if active is None:
            self._start_next(state, user_driven, by, events, said)
        elif active.state in (DISPENSING, CANCEL_PENDING):
            self._dispensed(state, active, by, events, said)
        else:   # IN_PROGRESS
            plan = state.plan or {}
            if plan.get("order") == active.id and not plan.get("paused"):
                events.append(self._pause(state, active, by))
                said.append(f"order {active.id} paused")
            elif state.fridge.known and state.fridge.stock <= 0:
                was, train = active.state, active.train
                active.state, active.train = WAITING_RESTOCK, None
                active.note = (f"fridge empty: train {train} sent to {PARKING_SIDING}; it may be driven "
                               "until the fridge is restocked")
                events.append(self._event(active, "fridge_empty", by, was, released_train=train))
                said.append(f"order {active.id} waits for a restock; train {train} to the parking siding")
            else:
                was = active.state
                active.state, active.dispensing = DISPENSING, 1
                events.append(self._event(active, "dispense", by, was))
                said.append(f"order {active.id}: dispensing 1 beer")
        self._commit(before, state, events)
        return said

    def _eligible(self, state: QueueState, order: QueuedOrder) -> bool:
        if order.state not in (QUEUED, WAITING_RESTOCK, PARTIAL):
            return False
        if state.fridge.known and state.fridge.stock <= 0:
            return False            # nothing to dispense: everyone waits for a restock
        return True

    def _start_next(self, state: QueueState, user_driven, by: str, events: List[dict], said: List[str]) -> None:
        plan = state.plan
        if plan is not None and plan.get("paused"):
            remaining = [i for i in plan.get("serve_first", []) if i in state.orders and state.orders[i].open
                         and state.orders[i].state == QUEUED]
            if not remaining:
                big = state.orders.get(plan.get("order"))
                state.plan = None
                if big is not None:
                    events.append(self._event(big, "big_order_resumes", by))
                    said.append(f"order {big.id} resumes")
        candidates = [o for o in service_order(state) if self._eligible(state, o)]
        if state.plan is not None and state.plan.get("paused"):
            candidates = [o for o in candidates if o.id != state.plan.get("order")]
        if not candidates:
            return
        order = candidates[0]
        trains = free_trains(self.beer_trains, user_driven, state)
        if not trains:
            note = ("waiting for a free beer train (" + (", ".join(map(str, self.beer_trains)) or "none on the roster")
                    + " driven by a person or not on the roster)")
            if order.note != note:
                order.note = note
                events.append(self._event(order, "waiting_for_train", by))
            said.append(f"order {order.id} waits for a free beer train")
            return
        was = order.state
        order.state, order.train = IN_PROGRESS, trains[0]
        order.note = ("the other beer train is driven by a person" if len(trains) < len(self.beer_trains) else "")
        events.append(self._event(order, "start", by, was))
        said.append(f"order {order.id} started on train {trains[0]}")

    def _dispensed(self, state: QueueState, order: QueuedOrder, by: str, events: List[dict], said: List[str]) -> None:
        was = order.state
        beers = order.dispensing
        order.delivered += beers
        if state.fridge.known:
            state.fridge = Fridge(True, max(0, state.fridge.stock - beers))
        order.dispensing = 0
        if was == CANCEL_PENDING:
            self._finish_cancel(state, order, by)
            order.note += "; the last beer dispensed is on the train"
            events.append(self._event(order, "cancelled_after_dispense", by, was))
            said.append(f"order {order.id} cancelled after the dispense")
            return
        if order.delivered >= order.ordered:
            order.state, order.train = DELIVERED, None
            order.finished = ku.iso(self._clock())
            order.note = "delivered"
            self._drop_from_plan(state, order)
            events.append(self._event(order, "delivered", by, was))
            said.append(f"order {order.id} delivered")
            return
        order.state = IN_PROGRESS
        events.append(self._event(order, "dispensed", by, was))
        said.append(f"order {order.id}: {order.delivered} of {order.ordered}")
        plan = state.plan or {}
        if plan.get("order") == order.id and not plan.get("paused"):
            events.append(self._pause(state, order, by))
            said.append(f"order {order.id} paused")

    def run(self, user_driven: Iterable[int] = (), limit: int = 500) -> List[str]:
        """Step until nothing changes (tests and demos)."""
        out: List[str] = []
        for _ in range(limit):
            before = self._dump(self.load())
            said = self.step(user_driven)
            out += said
            if self._dump(self.load()) == before:
                break
        return out
