"""1주 실주문 시험 스크립트 — 가짜 토스로만."""
import unittest
from datetime import datetime, timezone
from decimal import Decimal as D
from types import SimpleNamespace
from unittest import mock

from laoer.daytrade import livetest


class FakeToss:
    def __init__(self, oco_works=True):
        self.orders, self.calls, self.held, self.oco, self.oco_works = {}, [], 0, None, oco_works

    def price(self, s):
        return D("12")

    def holding(self, s):
        return SimpleNamespace(qty=self.held) if self.held else None

    def open_orders(self, s=None):
        return []

    def open_conditionals(self, s):
        return [self.oco] if self.oco else []

    def sellable_quantity(self, s):
        return D(0 if self.oco else self.held)

    def place_order(self, **kw):
        self.calls.append((kw["side"], kw.get("order_type", "LIMIT")))
        self.held += kw["qty"] if kw["side"] == "BUY" else -kw["qty"]
        oid = f"o{len(self.orders)}"
        self.orders[oid] = {"status": "FILLED", "execution": {"filledQuantity": "1", "averageFilledPrice": "12"}}
        return oid

    def get_order(self, oid):
        return self.orders[oid]

    def place_oco(self, **kw):
        if not self.oco_works:
            from laoer.toss import TossError
            raise TossError(0, "network-error", "")
        self.calls.append(("OCO", kw["expire"]))
        self.oco = {"status": "WATCHING", "first": {"status": "WATCHING"}, "second": {"status": "WATCHING"}}
        return "c1"

    def get_conditional(self, cid):
        if not self.oco:
            from laoer.toss import TossError
            raise TossError(404, "not-found", "")
        return self.oco

    def cancel_conditional(self, cid):
        self.calls.append(("OCO-CANCEL", cid))
        self.oco = None


OPEN = datetime(2026, 12, 17, 14, 35, tzinfo=timezone.utc)  # 뉴욕 09:35


class LiveTest(unittest.TestCase):
    def run_it(self, toss, answers, now=OPEN, symbol="F"):
        it = iter(answers)

        def ask(_):
            a = next(it)
            if isinstance(a, BaseException):
                raise a
            return a

        with mock.patch("laoer.daytrade.broker.log"):
            return livetest.run(toss, symbol, "TECL", lambda: now, lambda s: None, ask, lambda *_: None)

    def test_clean_run_buys_arms_cancels_sells(self):
        t = FakeToss()
        self.assertEqual(self.run_it(t, ["y", "y"]), 0)
        self.assertEqual(t.calls, [("BUY", "LIMIT"), ("OCO", "2026-12-18"), ("OCO-CANCEL", "c1"), ("SELL", "MARKET")])

    def test_not_visible_in_app_fails_but_still_sells(self):
        t = FakeToss()
        self.assertEqual(self.run_it(t, ["y", "n"]), 2)
        self.assertEqual((t.held, t.oco), (0, None))

    def test_ctrl_c_while_waiting_still_cancels_and_sells(self):
        t = FakeToss()
        self.assertEqual(self.run_it(t, ["y", KeyboardInterrupt()]), 2)
        self.assertEqual((t.held, t.oco), (0, None))

    def test_oco_not_armed_sells_and_fails(self):
        t = FakeToss(oco_works=False)
        self.assertEqual(self.run_it(t, ["y"]), 2)
        self.assertEqual(t.held, 0)

    def test_no_order_without_y_outside_hours_tecl_or_existing_holding(self):
        held = FakeToss()
        held.held = 5
        for toss, kw, ans in [(FakeToss(), {}, ["n"]), (FakeToss(), {"symbol": "TECL"}, []), (held, {}, []),
                              (FakeToss(), {"now": OPEN.replace(hour=9)}, [])]:
            self.assertEqual(self.run_it(toss, ans, **kw), 1)
            self.assertEqual(toss.calls, [])


if __name__ == "__main__":
    unittest.main()
