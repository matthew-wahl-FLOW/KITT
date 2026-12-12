"""Tests for beer_orders.py: the beer order queue, the fridge rules, the big-order question, the
beer trains, cancel and release, and the log. Temporary folders and made-up names only; no hardware.
Delivery hardware does not exist: the queue's simulator (step/run) stands in for it."""

import datetime as dt
import json
import pathlib
import tempfile
import unittest

from services.pi_services import beer_orders as bo
from services.pi_services import kitt_admin as ka
from services.pi_services import kitt_users as ku
from services.pi_services import link_admin as lad

NOW = dt.datetime(2026, 12, 11, 17, 0).astimezone()


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.data = self.root / "data"
        seed = self.root / "staff.json"
        seed.write_text(json.dumps({"staff": ["Pat Example", "Sam Sample", "Alex Moss", "Jordan Hale"]}))
        self.users = ku.Users(self.data, seed_file=seed)
        self.q = bo.BeerQueue(self.data, clock=lambda: NOW)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def order(self, name: str, qty: int, choice: str = bo.CHOICE_PARTIAL) -> int:
        result = self.q.place(self.users, name, qty, "test", choice=choice)
        self.assertTrue(result.ok, result.message)
        return result.order_id

    def row(self, order_id: int) -> bo.Row:
        return next(r for r in self.q.rows() if r.id == order_id)

    def queued(self, order_id: int) -> bo.QueuedOrder:
        return self.q.load().orders[order_id]

    def log(self):
        return [json.loads(line) for line in (self.data / bo.LOG_FILE).read_text().splitlines()]

    def db_status(self, order_id: int):
        from services.orders.storage import OrderStorage

        record = OrderStorage(self.data / ku.ORDERS_DB).get_order(order_id)
        return record.status, record.metadata.get("delivered_beers")


class FridgeRuleTests(Base):
    def test_unknown_fridge_accepts_with_no_limit(self) -> None:
        self.assertEqual(self.q.fridge(), bo.Fridge(False, None))
        self.assertIn("fridge level unknown: fridge sensors not set up yet", self.q.fridge_line())
        result = self.q.place(self.users, "pat example", 24, "test")
        self.assertTrue(result.ok, result.message)
        self.assertEqual(result.check.kind, bo.CHECK_UNKNOWN)
        self.assertIn("Fridge level unknown", result.message)
        self.assertEqual(self.queued(result.order_id).fridge_note, "fridge level unknown")
        self.assertEqual(self.row(result.order_id).state, "queued: delivery not built yet")
        # commissioned but no reading is unknown too
        self.q.set_fridge(True, None, "test")
        self.assertEqual(self.q.check(24).kind, bo.CHECK_UNKNOWN)
        self.assertIn("no reading", self.q.fridge_line())

    def test_max_24_per_order(self) -> None:
        self.assertEqual(bo.MAX_ORDER_QTY, 24)
        self.assertEqual(ka.MAX_ORDER_QTY, bo.MAX_ORDER_QTY)
        self.assertEqual(lad.MAX_ORDER_QTY, bo.MAX_ORDER_QTY)
        for qty in (0, 25, -1, "3", True, 2.5):
            self.assertFalse(self.q.place(self.users, "Pat Example", qty, "test").ok)
        self.assertEqual(self.q.load().orders, {})

    def test_owner_example_13_ordered_with_1_in_the_fridge(self) -> None:
        self.q.set_fridge(True, 1, "test")
        first = self.q.place(self.users, "Pat Example", 13, "test")
        self.assertFalse(first.ok)
        self.assertEqual(first.needs, bo.CHECK_PARTIAL)
        self.assertIn("Only 1 beer is free", first.message)
        self.assertEqual(self.q.load().orders, {})          # nothing placed before the person chooses
        result = self.q.place(self.users, "Pat Example", 13, "test", choice=bo.CHOICE_PARTIAL)
        self.assertTrue(result.ok, result.message)
        self.assertIn("1 now, the other 12 after the fridge is restocked", result.message)
        self.assertEqual(self.queued(result.order_id).partial_now, 1)
        # the train delivers the one beer, then the order waits for a restock with the train parked
        self.q.run()
        order = self.queued(result.order_id)
        self.assertEqual((order.state, order.delivered, order.outstanding, order.train), (bo.WAITING_RESTOCK, 1, 12, None))
        self.assertIn("parking siding (PLACEHOLDER", order.note)
        self.assertIn("may be driven", order.note)
        self.assertEqual(self.q.fridge().stock, 0)
        # a partial restock delivers what it can
        self.q.restock(5, "test")
        self.q.run()
        order = self.queued(result.order_id)
        self.assertEqual((order.state, order.delivered, order.outstanding), (bo.WAITING_RESTOCK, 6, 7))
        self.q.restock(10, "test")
        self.q.run()
        order = self.queued(result.order_id)
        self.assertEqual((order.state, order.delivered, order.outstanding), (bo.DELIVERED, 13, 0))
        self.assertEqual(self.q.fridge().stock, 3)
        self.assertEqual(self.db_status(result.order_id), ("delivered", 13))

    def test_owner_example_3_plus_1_with_2_in_the_fridge_limits_new_orders_to_1(self) -> None:
        self.q.set_fridge(True, 2, "test")
        self.order("Pat Example", 3)                                  # partial: 2 now, 1 after a restock
        self.assertEqual(self.q.load().available(), -1)
        check = self.q.check(1)
        self.assertEqual((check.kind, check.allowed), (bo.CHECK_WAIT, 1))
        self.order("Sam Sample", 1)                                   # 3 + 1 ordered, 2 in the fridge
        for qty in (2, 5, 24):
            check = self.q.check(qty)
            self.assertEqual((check.kind, check.allowed), (bo.CHECK_LIMITED, 1), qty)
            self.assertIn("only 1 beer", check.message)
        refused = self.q.place(self.users, "Alex Moss", 4, "test", choice=bo.CHOICE_PARTIAL)
        self.assertEqual((refused.ok, refused.needs), (False, bo.CHECK_LIMITED))
        self.assertTrue(self.q.place(self.users, "Alex Moss", 1, "test").ok)
        self.assertIn("a new order can queue only 1 beer", self.q.fridge_line())

    def test_enough_stock_is_ok(self) -> None:
        self.q.set_fridge(True, 10, "test")
        self.assertEqual(self.q.check(4).kind, bo.CHECK_OK)
        self.order("Pat Example", 4)
        self.assertEqual(self.q.load().available(), 6)
        self.assertIn("10 beers in the fridge, 4 beers still to deliver on open orders, 6 free", self.q.fridge_line())

    def test_restock_needs_commissioned_sensors(self) -> None:
        with self.assertRaises(bo.QueueError):
            self.q.restock(5, "test")
        with self.assertRaises(bo.QueueError):
            self.q.set_fridge(True, -1, "test")


class QueueTests(Base):
    def test_first_come_first_served_and_one_at_a_time(self) -> None:
        a = self.order("Pat Example", 2)
        b = self.order("Sam Sample", 1)
        rows = self.q.rows()
        self.assertEqual([(r.position, r.name, r.ordered, r.delivered, r.outstanding) for r in rows],
                         [("1", "Pat Example", 2, 0, 2), ("2", "Sam Sample", 1, 0, 1)])
        self.q.step()
        self.assertEqual(self.queued(a).state, bo.IN_PROGRESS)
        self.assertEqual(self.queued(a).train, 6313)
        self.assertEqual(self.queued(b).state, bo.QUEUED)
        self.q.step()
        self.assertEqual(self.queued(a).state, bo.DISPENSING)
        self.assertEqual(self.row(a).state, "dispensing 1 beer")
        self.q.step()
        self.assertEqual((self.queued(a).state, self.queued(a).delivered), (bo.IN_PROGRESS, 1))
        self.assertEqual(self.db_status(a), ("in_progress", 1))
        self.q.run()
        self.assertEqual(self.queued(a).state, bo.DELIVERED)
        self.assertEqual(self.queued(b).state, bo.DELIVERED)
        self.assertEqual(self.q.rows(), [])
        self.assertEqual([o.id for o in bo.finished_rows(self.q.load())], [b, a])

    def test_every_change_is_logged(self) -> None:
        a = self.order("Pat Example", 1)
        self.q.run()
        events = [(e["event"], e.get("before"), e["state"]) for e in self.log()]
        self.assertEqual(events, [("queued", None, bo.QUEUED), ("start", bo.QUEUED, bo.IN_PROGRESS),
                                  ("dispense", bo.IN_PROGRESS, bo.DISPENSING),
                                  ("delivered", bo.DISPENSING, bo.DELIVERED)])
        self.assertTrue(all(e["order"] == a and e["ts"] == ku.iso(NOW) for e in self.log()))

    def test_a_change_that_cannot_be_logged_is_undone(self) -> None:
        a = self.order("Pat Example", 2)
        before = (self.data / bo.QUEUE_FILE).read_bytes()
        (self.data / bo.LOG_FILE).unlink()
        (self.data / bo.LOG_FILE).mkdir()          # appending now fails
        with self.assertRaises(bo.QueueError) as ctx:
            self.q.cancel(a, "Sam Sample")
        self.assertIn("nothing was changed", str(ctx.exception))
        self.assertEqual((self.data / bo.QUEUE_FILE).read_bytes(), before)

    def test_a_change_with_two_log_lines_leaves_neither_when_the_log_write_fails(self) -> None:
        self.q.set_fridge(True, 6, "test")
        big = self.order("Pat Example", 10)
        self.q.step()
        self.order("Sam Sample", 1)
        self.assertIsNotNone(self.q.prompt())
        queue_before = (self.data / bo.QUEUE_FILE).read_bytes()
        log_before = (self.data / bo.LOG_FILE).read_bytes()
        real_fsync, calls = ku.os.fsync, []
        log_inode = (self.data / bo.LOG_FILE).stat().st_ino

        def failing_fsync(fd):                     # the log's lines went out, then the disk reports an error
            if ku.os.fstat(fd).st_ino == log_inode:
                calls.append(fd)
                if len(calls) == 1:
                    raise OSError(28, "No space left on device")
            return real_fsync(fd)

        ku.os.fsync = failing_fsync
        try:
            with self.assertRaises(bo.QueueError) as ctx:
                self.q.answer_big_order(big, True, "Sam Sample")       # two events: the answer and the pause
        finally:
            ku.os.fsync = real_fsync
        self.assertIn("nothing was changed", str(ctx.exception))
        self.assertEqual((self.data / bo.QUEUE_FILE).read_bytes(), queue_before)
        self.assertEqual((self.data / bo.LOG_FILE).read_bytes(), log_before)   # no line of the undone change
        self.assertEqual(len(calls), 2)            # the failed fsync, then the one after cutting the file back
        self.q.answer_big_order(big, True, "Sam Sample")
        self.assertEqual([e["event"] for e in self.log()[-2:]], ["big_order_answer", "paused"])

    def test_queue_file_is_written_whole_and_keyed_by_order_id(self) -> None:
        a = self.order("Pat Example", 2)
        raw = json.loads((self.data / bo.QUEUE_FILE).read_text())
        self.assertEqual(list(raw["orders"]), [str(a)])
        self.assertEqual(raw["fridge"], {"commissioned": False, "stock": None})
        self.assertEqual([p.name for p in self.data.iterdir() if ".tmp" in p.name], [])
        (self.data / bo.QUEUE_FILE).write_text("{oops")
        with self.assertRaises(bo.QueueError):
            self.q.load()
        self.assertFalse(self.q.place(self.users, "Pat Example", 1, "test").ok)

    def test_new_name_is_added_only_when_asked_and_checked_first(self) -> None:
        self.q.set_fridge(True, 0, "test")
        result = self.q.place(self.users, "Kim Newname", 3, "test", new=True)
        self.assertEqual(result.needs, bo.CHECK_LIMITED)
        self.assertIsNone(self.users.find("Kim Newname"))          # not added before the fridge question
        result = self.q.place(self.users, "Kim Newname", 1, "test", new=True)
        self.assertTrue(result.ok, result.message)
        self.assertTrue(result.message.startswith("Added Kim Newname."))
        self.assertFalse(self.q.place(self.users, "Nobody Here", 1, "test").ok)


class SpecialGuestTests(Base):
    """The owner, 2026-12-12: a special guest's (client's) order is served before all other orders."""

    def test_a_special_guest_goes_ahead_of_queued_orders(self) -> None:
        self.users.set_category("Alex Moss", ku.SPECIAL_GUEST, by="admin")
        self.users.set_category("Pat Example", ku.MEMBER, by="admin")
        a = self.order("Pat Example", 1)
        b = self.order("Sam Sample", 1)
        result = self.q.place(self.users, "Alex Moss", 2, "test")
        self.assertTrue(result.ok, result.message)
        self.assertIn("for Alex Moss (special guest, client)", result.message)
        self.assertIn("served before other orders", result.message)
        c = result.order_id
        rows = self.q.rows()
        self.assertEqual([(r.position, r.id) for r in rows], [("1", c), ("2", a), ("3", b)])
        self.assertEqual(rows[0].for_whom, "Alex Moss (special guest, client)")
        self.assertIn(bo.SPECIAL_NOTE, rows[0].note)
        self.assertEqual(rows[1].for_whom, "Pat Example (our organisation)")
        self.assertEqual(rows[2].for_whom, "Sam Sample")                 # category not set
        self.assertEqual(self.queued(c).category, ku.SPECIAL_GUEST)
        self.assertEqual(self.log()[-1]["category"], ku.SPECIAL_GUEST)
        self.q.step()
        self.assertEqual(self.queued(c).state, bo.IN_PROGRESS)
        self.q.run()
        self.assertEqual([o.id for o in bo.finished_rows(self.q.load())][-1], a)

    def test_the_order_on_a_train_finishes_first(self) -> None:
        self.users.set_category("Alex Moss", ku.SPECIAL_GUEST, by="admin")
        a = self.order("Pat Example", 2)
        self.q.step()                                   # a is on a train
        c = self.order("Alex Moss", 1)
        b_first = self.order("Jordan Hale", 1)
        self.assertEqual([r.id for r in self.q.rows()], [a, c, b_first])
        self.q.run()
        done = [o.id for o in bo.finished_rows(self.q.load())]
        self.assertEqual(done, [b_first, c, a])          # newest first

    def test_special_guests_are_first_come_first_served_among_themselves(self) -> None:
        for name in ("Alex Moss", "Jordan Hale"):
            self.users.set_category(name, ku.SPECIAL_GUEST, by="admin")
        a = self.order("Pat Example", 1)
        c1 = self.order("Jordan Hale", 1)
        c2 = self.order("Alex Moss", 1)
        self.assertEqual([r.id for r in self.q.rows()], [c1, c2, a])

    def test_a_queue_written_by_an_older_kitt_link_still_reads(self) -> None:
        a = self.order("Pat Example", 1)
        raw = json.loads((self.data / bo.QUEUE_FILE).read_text())
        for order in raw["orders"].values():
            order.pop("category")                     # an older KITT LINK never wrote it
        (self.data / bo.QUEUE_FILE).write_text(json.dumps(raw))
        self.assertEqual(self.queued(a).category, "")
        self.assertEqual(self.row(a).for_whom, "Pat Example")


class TrainTests(Base):
    def test_a_user_driven_beer_train_is_not_used(self) -> None:
        a = self.order("Pat Example", 1)
        self.q.step(user_driven=[6313])
        self.assertEqual(self.queued(a).train, 3176)
        self.assertIn("other beer train is driven by a person", self.queued(a).note)

    def test_order_waits_when_both_beer_trains_are_driven(self) -> None:
        a = self.order("Pat Example", 1)
        said = self.q.step(user_driven=[6313, 3176])
        self.assertIn("waits for a free beer train", said[0])
        self.assertEqual(self.queued(a).state, bo.QUEUED)
        self.assertIn("waiting for a free beer train", self.row(a).note)
        logged = len(self.log())
        self.q.step(user_driven=[6313, 3176])
        self.assertEqual(len(self.log()), logged)        # the same wait is logged once
        self.q.run(user_driven=[3176])
        self.assertEqual((self.queued(a).state, self.queued(a).delivered), (bo.DELIVERED, 1))

    def test_beer_trains_come_from_the_roster(self) -> None:
        from services.pi_services import link_locos as llo

        roster, problem = llo.load_roster(overrides=None)
        self.assertEqual(problem, "")
        self.assertEqual(lad.beer_trains(roster), (6313, 3176))
        self.assertEqual(lad.beer_trains({}), bo.DEFAULT_BEER_TRAINS)


class CancelReleaseTests(Base):
    def test_cancel_a_queued_order_at_once(self) -> None:
        a = self.order("Pat Example", 3)
        message = self.q.cancel(a, "Sam Sample")
        self.assertIn("Cancelled order", message)
        self.assertEqual(self.queued(a).state, bo.CANCELLED)
        self.assertEqual(self.db_status(a), ("cancelled", 0))
        self.assertEqual(self.users.totals().row("Pat Example").all_time, 0)
        with self.assertRaises(bo.QueueError):
            self.q.cancel(a, "Sam Sample")

    def test_cancel_during_a_dispense_waits_for_it_then_releases_the_train(self) -> None:
        a = self.order("Pat Example", 3)
        self.q.step()
        self.q.step()                                  # dispensing
        self.assertEqual(self.queued(a).state, bo.DISPENSING)
        message = self.q.cancel(a, "Sam Sample")
        self.assertIn("finishes first", message)
        order = self.queued(a)
        self.assertEqual((order.state, order.train), (bo.CANCEL_PENDING, 6313))
        self.assertFalse(self.row(a).can_cancel)
        with self.assertRaises(bo.QueueError):
            self.q.cancel(a, "Sam Sample")
        self.q.step()                                  # the dispense finishes
        order = self.queued(a)
        self.assertEqual((order.state, order.train, order.delivered), (bo.CANCELLED, None, 1))
        self.assertIn("train 6313 released", order.note)
        # the cancelled order still counts the beer it delivered
        self.assertEqual(self.db_status(a), ("cancelled", 1))
        self.assertEqual(self.users.totals().row("Pat Example").all_time, 1)

    def test_cancel_in_progress_without_a_dispense_is_at_once(self) -> None:
        a = self.order("Pat Example", 3)
        self.q.step()
        self.assertEqual(self.queued(a).state, bo.IN_PROGRESS)
        self.q.cancel(a, "Sam Sample")
        self.assertEqual((self.queued(a).state, self.queued(a).train), (bo.CANCELLED, None))

    def test_release_mid_order_needs_confirm_and_attention(self) -> None:
        a = self.order("Pat Example", 3)
        self.q.step()
        self.q.step()
        self.assertEqual(self.q.order_for_train(6313).id, a)
        for confirmed in (False, None, "CONFIRM", 1):
            with self.assertRaises(bo.QueueError):
                self.q.release_mid_order(a, "throttle debug (pi)", confirmed=confirmed)
        self.assertEqual(self.queued(a).state, bo.DISPENSING)
        message = self.q.release_mid_order(a, "throttle debug (pi)", confirmed=True)
        self.assertIn("Check for beer on the train and in the elevator", message)
        order = self.queued(a)
        self.assertEqual((order.state, order.train), (bo.RELEASED, None))
        self.assertEqual(order.attention, bo.RELEASE_NOTE)
        row = self.row(a)
        self.assertTrue(row.attention and row.can_requeue and row.can_cancel)
        self.assertIn("check for beer on the train / in the elevator", row.note)
        self.assertEqual(self.log()[-1]["event"], "released_mid_order")
        self.assertIsNone(self.q.order_for_train(6313))
        self.q.run()                                   # a released order is not served on its own
        self.assertEqual(self.queued(a).state, bo.RELEASED)
        self.q.requeue(a, "admin")
        self.q.run()
        self.assertEqual(self.queued(a).state, bo.DELIVERED)
        with self.assertRaises(bo.QueueError):
            self.q.release_mid_order(a, "x", confirmed=True)


    def test_releasing_a_train_whose_order_is_being_cancelled_finishes_the_cancel(self) -> None:
        a = self.order("Pat Example", 3)
        self.q.step()
        self.q.step()                                  # dispensing
        self.q.cancel(a, "Sam Sample")                 # cancel pending
        self.assertEqual(self.q.order_for_train(6313).id, a)
        message = self.q.release_mid_order(a, "throttle debug (pi)", confirmed=True)
        self.assertIn("now cancelled", message)
        self.assertIn("Check for beer on the train and in the elevator", message)
        order = self.queued(a)
        self.assertEqual((order.state, order.train, order.dispensing), (bo.CANCELLED, None, 0))
        self.assertEqual(order.outstanding, 0)         # the fridge's free count is not held back by it
        self.assertEqual(order.attention, bo.RELEASE_NOTE)
        self.assertIn("cancel asked by Sam Sample", order.note)
        with self.assertRaises(bo.QueueError):
            self.q.requeue(a, "admin")                 # a cancelled order is never served again
        self.assertEqual(self.log()[-1]["event"], "released_mid_order")
        self.assertTrue(self.log()[-1]["cancel_finished"])
        self.assertEqual(self.db_status(a), ("cancelled", 0))
        self.q.run()
        self.assertEqual(self.queued(a).state, bo.CANCELLED)


class BigOrderTests(Base):
    def setUp(self) -> None:
        super().setUp()
        self.q.set_fridge(True, 6, "test")
        self.big = self.order("Pat Example", 10)       # partial: 6 now
        self.q.step()                                  # in progress on 6313
        self.small = self.order("Sam Sample", 1)       # limited: 1 beer may queue
        self.next = self.order("Alex Moss", 1)

    def test_prompt_is_computed_and_goes_away_when_it_no_longer_applies(self) -> None:
        prompt = self.q.prompt()
        self.assertIsNotNone(prompt)
        self.assertEqual((prompt.order, prompt.outstanding, prompt.stock), (self.big, 10, 6))
        self.assertEqual([i for i, _n, _b in prompt.serve], [self.small, self.next])
        self.assertIn("Pause it after what it has", prompt.text())
        # cancel the orders behind it: nothing left to serve, so no question
        self.q.cancel(self.small, "test")
        self.q.cancel(self.next, "test")
        self.assertIsNone(self.q.prompt())
        with self.assertRaises(bo.QueueError):
            self.q.answer_big_order(self.big, True, "test")

    def test_no_answer_means_first_come_first_served(self) -> None:
        self.q.run()
        self.assertEqual(self.queued(self.big).delivered, 6)
        self.assertEqual(self.queued(self.big).state, bo.WAITING_RESTOCK)
        self.assertEqual(self.queued(self.small).delivered, 0)
        self.assertIsNone(self.q.prompt())             # the stock is 0: nothing behind could be served

    def test_declining_keeps_fifo_and_is_logged(self) -> None:
        message = self.q.answer_big_order(self.big, False, "Sam Sample")
        self.assertIn("First come, first served", message)
        self.assertIsNone(self.q.prompt())
        self.assertEqual(self.log()[-1]["answer"], "first come, first served")

    def test_accepting_pauses_serves_the_orders_behind_then_resumes(self) -> None:
        self.q.step()                                  # a beer is being dispensed for the big order
        self.assertEqual(self.queued(self.big).state, bo.DISPENSING)
        message = self.q.answer_big_order(self.big, True, "Sam Sample")
        self.assertIn("pauses when the beer being dispensed is done", message)
        self.assertIsNone(self.q.prompt())             # answered
        self.assertEqual(self.log()[-1]["event"], "big_order_answer")
        self.q.step()                                  # the dispense finishes: the big order pauses
        big = self.queued(self.big)
        self.assertEqual((big.state, big.delivered, big.train), (bo.PARTIAL, 1, None))
        self.assertEqual([r.id for r in self.q.rows()], [self.small, self.next, self.big])
        self.q.run()
        self.assertEqual(self.queued(self.small).state, bo.DELIVERED)
        self.assertEqual(self.queued(self.next).state, bo.DELIVERED)
        big = self.queued(self.big)
        # then the big order resumed with what was left: 6 - 1 - 1 - 1 = 3 more
        self.assertEqual((big.state, big.delivered), (bo.WAITING_RESTOCK, 4))
        self.assertIn("big_order_resumes", [e["event"] for e in self.log()])
        self.assertIsNone(self.q.load().plan)

    def test_serves_only_as_many_behind_as_the_stock_allows_in_order(self) -> None:
        self.q.set_fridge(True, 1, "test")
        prompt = self.q.prompt()
        self.assertEqual([i for i, _n, _b in prompt.serve], [self.small])
        self.q.answer_big_order(self.big, True, "test")
        self.assertEqual(self.queued(self.big).state, bo.PARTIAL)       # it was not dispensing: paused at once
        self.q.run()
        self.assertEqual(self.queued(self.small).state, bo.DELIVERED)
        self.assertEqual(self.queued(self.next).state, bo.QUEUED)       # no stock left for it
        self.assertEqual(self.queued(self.big).state, bo.PARTIAL)       # resumes first after a restock
        self.q.restock(20, "test")
        self.q.run()
        self.assertEqual(self.queued(self.big).state, bo.DELIVERED)
        self.assertEqual(self.queued(self.next).state, bo.DELIVERED)

    def test_cancelling_the_big_order_ends_the_plan(self) -> None:
        self.q.answer_big_order(self.big, True, "test")
        self.q.cancel(self.big, "test")
        self.assertIsNone(self.q.load().plan)
        self.q.run()
        self.assertEqual(self.queued(self.small).state, bo.DELIVERED)


class ConsoleOrderTests(Base):
    """The Console's order command applies the same rules through link_admin.console_order_check."""

    def setUp(self) -> None:
        super().setUp()
        self.placed = []

        def order(qty, name, new):
            result = self.q.place(self.users, name, qty, "Console", new=new, choice=bo.CHOICE_PARTIAL)
            self.placed.append((qty, name, new, result.ok))
            return result.message

        session = ka.AdminSession(user="pi", audit=None, pam=lambda u, p, s: False, group=lambda u, g: False)
        self.c = ka.Console(session, ka.ConsoleData(users=self.users.names, order=order,
                                                    order_check=lambda qty: lad.console_order_check(self.q, qty)))

    def text(self, result) -> str:
        """The lines as the Console shows them (Markdown-style markers rendered, not shown)."""
        from services.pi_services import link_admin as lad

        return "\n".join(lad.console_plain(line) for line in result.lines)

    def test_unknown_fridge_orders_at_once(self) -> None:
        self.assertIn("Fridge level unknown", self.text(self.c.feed("order 3 pat example")))
        self.assertEqual(self.placed, [(3, "Pat Example", False, True)])

    def test_partial_and_limited_need_yes(self) -> None:
        self.q.set_fridge(True, 2, "test")
        out = self.text(self.c.feed("order 3 Pat Example"))
        self.assertIn("Only 2 beers are free", out)
        self.assertEqual(self.placed, [])
        self.c.feed("yes")
        self.assertEqual(self.placed, [(3, "Pat Example", False, True)])
        out = self.text(self.c.feed("order 4 Sam Sample"))
        self.assertIn("only 1 beer", out)
        self.assertIn("Type yes to order 1 beer for Sam Sample instead", out)
        self.c.feed("yes")
        self.assertEqual(self.placed[-1], (1, "Sam Sample", False, True))

    def test_new_name_then_fridge_question(self) -> None:
        self.q.set_fridge(True, 0, "test")
        self.c.feed("order 2 Kim Newname")
        self.assertEqual(self.placed, [])
        out = self.text(self.c.feed("yes"))                  # adds the name: then the fridge question
        self.assertIn("only 1 beer", out)
        self.assertEqual(self.placed, [])
        self.c.feed("yes")
        self.assertEqual(self.placed, [(1, "Kim Newname", True, True)])


class NameAddTests(Base):
    def test_case_insensitive_match_returns_the_saved_spelling(self) -> None:
        self.assertEqual(lad.name_check(self.users, "  pat   EXAMPLE "), ("pat EXAMPLE", "Pat Example", ""))
        self.assertEqual(lad.name_check(self.users, "Kim van Newname"), ("Kim van Newname", None, ""))
        self.assertEqual(lad.duplicate_question("pat example", "Pat Example"),
                         "pat example is already saved as Pat Example. Assign the order to Pat Example?")
        name, saved, problem = lad.name_check(self.users, "   ")
        self.assertIsNone(saved)
        self.assertTrue(problem)

    def test_name_is_saved_with_capitals_as_typed(self) -> None:
        self.assertEqual(self.users.add("  kim   van Newname "), "kim van Newname")
        self.assertEqual(self.users.find("KIM VAN NEWNAME"), "kim van Newname")
        with self.assertRaises(ku.UserError) as ctx:
            self.users.add("Kim Van Newname")
        self.assertIn("kim van Newname is already saved", str(ctx.exception))

    def test_admin_add_is_audited(self) -> None:
        self.users.add("Sam Newname", by="admin", audited=True)
        lines = (self.data / ku.AUDIT_FILE).read_text().splitlines()
        rec = json.loads(lines[-1])
        self.assertEqual((rec["action"], rec["by"], rec["after"]), ("add_user", "admin", {"name": "Sam Newname"}))


if __name__ == "__main__":
    unittest.main()
