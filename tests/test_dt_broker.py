import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

from laoer.daytrade.broker import BrokerError, DtBroker, PaperBroker, Position, client_id
from laoer.toss import TossError

T0 = datetime(2026, 12, 15, 15, 0, tzinfo=timezone.utc)  # 10:00 ET
FLAT_BY = datetime(2026, 12, 15, 20, 55, tzinfo=timezone.utc)


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t

    def sleep(self, sec):
        self.t += timedelta(seconds=sec)


class FakeToss:
    """주문은 PENDING 으로 받아 두고, 테스트가 fill() 로 체결시킨다. 시장가 매도는 market_fill 가격에 바로 체결."""

    def __init__(self):
        self.orders: dict[str, dict] = {}
        self.calls: list[tuple] = []
        self.last_price = D("100")
        self.price_fail = False
        self.market_fill = D("99")
        self.held = 10  # 계좌 보유 수량 (매도가능 계산용)
        self.commission = "0"  # 체결이 있는 주문마다 붙는 수수료
        self.tax = None
        self.rows_have_cid = True

    def place_order(self, *, symbol, side, tif, qty, price, client_order_id, order_type="LIMIT"):
        self.calls.append(("place", side, order_type, qty, price, client_order_id))
        oid = f"oid-{len(self.orders) + 1}"
        self.orders[oid] = {"symbol": symbol, "side": side, "qty": qty, "price": price, "type": order_type,
                            "status": "PENDING", "filled": 0, "avg": None, "cid": client_order_id}
        if order_type == "MARKET":
            self.fill(oid, qty, self.market_fill)
        return oid

    def get_order(self, order_id):
        o = self.orders[order_id]
        q, p = o["filled"], o["avg"]
        return {"status": o["status"], "execution": {
            "filledQuantity": str(q), "averageFilledPrice": None if p is None else str(p),
            "filledAmount": str(q * (p or 0)), "commission": self.commission if q else "0",
            "tax": self.tax if q else None}}

    def open_orders(self, symbol=None):
        rows = [{"orderId": oid, "symbol": o["symbol"], "side": o["side"], "orderType": o["type"],
                 "price": None if o["price"] is None else str(o["price"]), "quantity": str(o["qty"]),
                 "clientOrderId": o["cid"]}
                for oid, o in self.orders.items()
                if o["status"] in ("PENDING", "PARTIAL_FILLED") and (symbol is None or o["symbol"] == symbol)]
        if not self.rows_have_cid:
            for r in rows:
                del r["clientOrderId"]
        return rows

    def cancel_order(self, order_id):
        self.calls.append(("cancel", order_id))
        o = self.orders[order_id]
        if o["status"] in ("PENDING", "PARTIAL_FILLED"):
            o["status"] = "CANCELED"
        return order_id + "-c"

    def price(self, symbol):
        self.calls.append(("price", symbol))
        if self.price_fail:
            raise TossError(503, "unavailable", "시세 오류")
        return self.last_price

    def sellable_quantity(self, symbol):
        sells = [o for o in self.orders.values() if o.get("side", "SELL") == "SELL"]
        return D(self.held - sum(o["qty"] if o["status"] in ("PENDING", "PARTIAL_FILLED", "PENDING_CANCEL") else o["filled"]
                                 for o in sells))

    def orderbook(self, symbol):
        return {"bids": [{"price": str(self.last_price), "volume": "100"}], "asks": []}

    # --- 시뮬레이션
    def fill(self, oid, qty, price):
        o = self.orders[oid]
        o["filled"], o["avg"] = qty, D(price)
        o["status"] = "FILLED" if qty == o["qty"] else "PARTIAL_FILLED"

    def placed(self, side=None):
        return [c for c in self.calls if c[0] == "place" and (side is None or c[1] == side)]


def make(cls=DtBroker):
    clock, toss = Clock(), FakeToss()
    return cls(toss, clock, clock.sleep), toss, clock


def pos(**kw):
    base = dict(symbol="NVDA", qty=10, entry=D("100"), stop=D("98"), target=D("104"),
                target_order_id=None, opened=T0.isoformat(), entry_order_id="oid-0")
    base.update(kw)
    return Position(**base)


class OcoToss(FakeToss):
    """조건주문까지 되는 가짜 토스. trigger() 로 한쪽 다리를 발동시켜 지정가 매도 주문을 만든다."""

    def __init__(self):
        super().__init__()
        self.oco: dict | None = None
        self.oco_error: TossError | None = None

    def place_oco(self, **kw):
        self.calls.append(("oco", kw))
        if self.oco_error:
            raise self.oco_error
        leg = lambda: {"status": "WATCHING", "triggeredOrderId": None}
        self.oco = {"status": "WATCHING", "first": leg(), "second": leg()}
        return "c-1"

    def get_conditional(self, cid):
        if self.oco is None:
            raise TossError(404, "not-found", "")
        return self.oco

    def cancel_conditional(self, cid):
        self.calls.append(("oco-cancel", cid))
        self.oco = None

    def trigger(self, leg, price, filled=0):
        other = "second" if leg == "first" else "first"
        oid = f"oid-{len(self.orders) + 1}"
        self.orders[oid] = {"symbol": "NVDA", "side": "SELL", "qty": 10, "price": D(price), "type": "LIMIT",
                            "status": "PENDING", "filled": 0, "avg": None, "cid": None}
        if filled:
            self.fill(oid, filled, D(price))
        self.oco["status"] = "ORDERED"
        self.oco[leg] = {"status": "ORDERED", "triggeredOrderId": oid}
        self.oco[other] = {"status": "CANCELED", "triggeredOrderId": None}
        return oid


class OcoTests(unittest.TestCase):
    def setUp(self):
        self.clock, self.toss = Clock(), OcoToss()
        self.b = DtBroker(self.toss, self.clock, self.clock.sleep)
        self.p = self.b.arm_target(pos())

    def test_arm_places_one_oco_and_no_plain_order(self):
        kw = self.toss.calls[0][1]
        self.assertEqual((kw["qty"], kw["target"], kw["stop"], kw["stop_limit"]), (10, D("104"), D("98"), D("96.04")))
        self.assertEqual(kw["client_order_id"], "dt-20261215-NVDA-1-oco")
        self.assertEqual(kw["expire"], "2026-12-16")  # flat_by 없으면 오늘 (T0 = KST 12-16 00:00)
        self.assertEqual((self.p.oco_id, self.p.target_order_id, self.toss.placed()), ("c-1", None, []))

    def test_oco_expires_with_the_session_not_days_later(self):
        self.clock.t = T0 - timedelta(hours=1)  # KST 12-15 23:00 진입, 청산은 KST 12-16 05:55
        self.b.arm_target(pos(flat_by=FLAT_BY.isoformat()))
        self.assertEqual(self.toss.calls[-1][1]["expire"], "2026-12-16")

    def test_definite_reject_falls_back_to_limit_target(self):
        self.toss.oco_error = TossError(400, "invalid-request", "")
        p = self.b.arm_target(pos())
        self.assertIsNone(p.oco_id)
        self.assertEqual(self.toss.placed("SELL")[0][2:5], ("LIMIT", 10, D("104")))

    def test_ambiguous_error_places_nothing_else(self):
        self.toss.oco_error = TossError(0, "network-error", "")
        with self.assertRaises(TossError):
            self.b.arm_target(pos())
        self.assertEqual(self.toss.placed(), [])

    def test_server_stop_filled(self):
        self.toss.trigger("second", "97.5", filled=10)
        self.assertEqual(self.b.check(self.p, FLAT_BY), ("stop", D("97.5")))
        self.assertEqual(self.toss.placed(), [])

    def test_server_target_filled(self):
        self.toss.trigger("first", "104", filled=10)
        self.assertEqual(self.b.check(self.p, FLAT_BY), ("target", D("104")))

    def test_price_over_target_waits_for_server(self):
        self.toss.last_price = D("105")
        self.assertIsNone(self.b.check(self.p, FLAT_BY))
        self.assertEqual(self.toss.placed(), [])

    def test_bot_stop_cancels_oco_before_market_sell(self):
        self.toss.last_price = D("97")
        self.assertEqual(self.b.check(self.p, FLAT_BY), ("stop", D("99")))
        kinds = [c[0] for c in self.toss.calls if c[0] in ("oco-cancel", "place")]
        self.assertEqual(kinds, ["oco-cancel", "place"])

    def test_target_leg_open_partial_then_stop_sells_only_the_rest(self):
        oid = self.toss.trigger("first", "104", filled=4)
        self.toss.last_price = D("97")
        reason, price = self.b.check(self.p, FLAT_BY)
        self.assertIn(("cancel", oid), self.toss.calls)
        self.assertEqual(self.toss.placed("SELL")[0][2:4], ("MARKET", 6))
        self.assertEqual((reason, price), ("stop", (4 * D("104") + 6 * D("99")) / 10))

    def test_fill_during_cancel_is_not_sold_twice(self):
        def cancel(cid):  # 취소 직전에 서버 손절이 발동·전량 체결
            self.toss.trigger("second", "97.8", filled=10)
            raise TossError(409, "conflict", "")
        self.toss.cancel_conditional = cancel
        self.assertEqual(self.b.flatten(self.p, "stop"), D("97.8"))
        self.assertEqual(self.toss.placed(), [])

    def test_cancel_unconfirmed_holds_the_sell(self):
        self.toss.cancel_conditional = lambda cid: (_ for _ in ()).throw(TossError(409, "conflict", ""))
        with self.assertRaises(BrokerError):
            self.b.flatten(self.p, "stop")
        self.assertEqual(self.toss.placed(), [])
        self.assertEqual(self.p.oco_id, "c-1")

    def test_flat_by_cancels_oco(self):
        self.clock.t = FLAT_BY
        self.assertEqual(self.b.check(self.p, FLAT_BY)[0], "flat")
        self.assertIn(("oco-cancel", "c-1"), self.toss.calls)

    def test_oco_gone_outside_falls_back_to_price_watch(self):
        self.toss.oco = None
        self.toss.last_price = D("105")
        self.assertEqual(self.b.check(self.p, FLAT_BY)[0], "target")

    def test_find_oco_matches_only_this_positions_bracket(self):
        row = lambda cid, qty, stop: {"conditionalOrderId": cid, "type": "OCO", "symbol": "NVDA", "quantity": qty,
                                      "first": {"triggerPrice": "104"}, "second": {"triggerPrice": stop}}
        self.toss.open_conditionals = lambda sym: [row("mine-app", "10", "95"), row("other-qty", "3", "98")]
        self.assertIsNone(self.b.find_oco(pos()))
        self.toss.open_conditionals = lambda sym: [row("mine-app", "10", "95"), row("lost", "10", "98.00")]
        self.assertEqual(self.b.find_oco(pos()), "lost")

    def test_paper_never_touches_toss_orders(self):
        toss = OcoToss()
        b = PaperBroker(toss, self.clock, self.clock.sleep)
        p = b.arm_target(pos())
        toss.last_price = D("90")
        self.assertEqual(b.check(p, FLAT_BY)[0], "stop")
        b.flatten(p, "manual")
        self.assertEqual({c[0] for c in toss.calls}, {"price"})


class EntryTests(unittest.TestCase):
    def test_entry_timeout_cancels(self):
        b, toss, clock = make()
        self.assertIsNone(b.enter("NVDA", 10, D("100.2"), 120, "2026-12-15", 1))
        self.assertIn(("cancel", "oid-1"), toss.calls)
        self.assertGreaterEqual(clock() - T0, timedelta(seconds=120))
        self.assertEqual(toss.placed()[0][1:5], ("BUY", "LIMIT", 10, D("100.2")))

    def test_entry_fills(self):
        b, toss, clock = make()
        orig_get = toss.get_order
        toss.get_order = lambda oid: (toss.fill(oid, 10, D("100.1")), orig_get(oid))[1]
        p = b.enter("NVDA", 10, D("100.2"), 120, "2026-12-15", 1)
        self.assertEqual((p.qty, p.entry, p.entry_order_id), (10, D("100.1"), "oid-1"))
        self.assertNotIn("cancel", [c[0] for c in toss.calls])

    def test_partial_fill_keeps_filled_qty(self):
        b, toss, clock = make()
        orig_cancel = toss.cancel_order

        def cancel(oid):  # 취소 직전 4주가 체결됨 (취소와 체결 경합)
            toss.fill(oid, 4, D("100.15"))
            return orig_cancel(oid)
        toss.cancel_order = cancel
        p = b.enter("NVDA", 10, D("100.2"), 120, "2026-12-15", 1)
        self.assertEqual((p.qty, p.entry), (4, D("100.15")))
        p = b.arm_target(replace(p, stop=D("99"), target=D("102")))
        sells = toss.placed("SELL")
        self.assertEqual(sells[0][2:5], ("LIMIT", 4, D("102")))
        self.assertEqual(p.target_order_id, "oid-2")


    def test_entry_read_errors_tolerated(self):
        b, toss, clock = make()
        orig_get = toss.get_order
        n = [0]

        def get(oid):
            n[0] += 1
            if n[0] <= 3:
                raise TossError(503, "unavailable", "조회 오류")
            toss.fill(oid, 10, D("100.1"))
            return orig_get(oid)
        toss.get_order = get
        p = b.enter("NVDA", 10, D("100.2"), 120, "2026-12-15", 1)
        self.assertEqual((p.qty, p.entry, p.date), (10, D("100.1"), "2026-12-15"))
        self.assertNotIn("cancel", [c[0] for c in toss.calls])

    def test_entry_settle_failure_raises_with_order_id(self):
        b, toss, clock = make()

        def get(oid):
            raise TossError(503, "unavailable", "조회 오류")
        toss.get_order = get
        with self.assertRaises(BrokerError) as cm:
            b.enter("NVDA", 10, D("100.2"), 120, "2026-12-15", 1)
        self.assertEqual(cm.exception.order_id, "oid-1")

    def test_entry_closed_order_stops_early(self):
        b, toss, clock = make()
        orig_get = toss.get_order

        def get(oid):
            toss.orders[oid]["status"] = "REJECTED"
            return orig_get(oid)
        toss.get_order = get
        self.assertIsNone(b.enter("NVDA", 10, D("100.2"), 120, "2026-12-15", 1))
        self.assertEqual(clock(), T0)
        self.assertNotIn("cancel", [c[0] for c in toss.calls])


class WatchTests(unittest.TestCase):
    def test_stop_hit_cancels_target_then_sells(self):
        b, toss, clock = make()
        p = b.arm_target(pos())
        tp = p.target_order_id
        toss.last_price = D("97.9")
        self.assertEqual(b.check(p, FLAT_BY), ("stop", D("99")))
        kinds = [c[0] for c in toss.calls]
        self.assertLess(kinds.index("cancel"), max(i for i, c in enumerate(toss.calls) if c[0] == "place"))
        self.assertEqual(toss.placed("SELL")[-1][2:4], ("MARKET", 10))
        self.assertEqual(toss.orders[tp]["status"], "CANCELED")
        self.assertIsNone(p.target_order_id)

    def test_stop_after_partial_target_sells_rest_and_blends(self):
        b, toss, clock = make()
        p = b.arm_target(pos())
        toss.fill(p.target_order_id, 4, D("104"))
        toss.last_price = D("97")
        reason, price = b.check(p, FLAT_BY)
        self.assertEqual(reason, "stop")
        self.assertEqual(toss.placed("SELL")[-1][2:4], ("MARKET", 6))
        self.assertEqual(price, (4 * D("104") + 6 * D("99")) / 10)

    def test_target_fill_detected(self):
        b, toss, clock = make()
        p = b.arm_target(pos())
        self.assertIsNone(b.check(p, FLAT_BY))
        toss.fill(p.target_order_id, 10, D("104"))
        self.assertEqual(b.check(p, FLAT_BY), ("target", D("104")))
        self.assertEqual(len(toss.placed("SELL")), 1)

    def test_flat_by_sells(self):
        b, toss, clock = make()
        p = b.arm_target(pos())
        tp = p.target_order_id
        clock.t = FLAT_BY
        self.assertEqual(b.check(p, FLAT_BY), ("flat", D("99")))
        self.assertIn(("cancel", tp), toss.calls)
        self.assertEqual(toss.placed("SELL")[-1][2:4], ("MARKET", 10))

    def test_flatten_retry_does_not_resell(self):
        b, toss, clock = make()
        p = b.arm_target(pos())
        toss.market_fill = None  # 시장가가 안 채워짐 (장 닫힘 등)
        orig_place = toss.place_order

        def place(**kw):
            oid = orig_place(**kw) if kw.get("order_type") != "MARKET" else None
            if oid is None:
                oid = f"oid-{len(toss.orders) + 1}"
                toss.orders[oid] = {"qty": kw["qty"], "status": "PENDING", "filled": 0, "avg": None}
                toss.calls.append(("place", "SELL", "MARKET", kw["qty"], None, kw["client_order_id"]))
                toss.fill(oid, 3, D("99"))  # 3주만 체결
            return oid
        toss.place_order = place
        with self.assertRaises(BrokerError):
            b.flatten(p, "stop")
        self.assertIsNone(p.exit_order_id)
        toss.place_order = orig_place
        toss.market_fill = D("98")
        price = b.flatten(p, "stop")
        self.assertEqual(toss.placed("SELL")[-1][3], 7)
        self.assertEqual([c[5][-3:] for c in toss.placed("SELL")], ["-tp", "-x1", "-x2"])
        self.assertEqual(price, (3 * D("99") + 7 * D("98")) / 10)

    def test_exit_read_error_retry_does_not_resell(self):
        b, toss, clock = make()
        p = b.arm_target(pos())
        orig_get = toss.get_order
        sell_ids = []

        def get(oid):
            if toss.orders[oid].get("type") == "MARKET" and not sell_ids:
                sell_ids.append(oid)
                raise TossError(503, "unavailable", "조회 오류")
            return orig_get(oid)
        toss.get_order = get
        with self.assertRaises(TossError):
            b.flatten(p, "stop")
        self.assertEqual(p.exit_order_id, sell_ids[0])
        self.assertEqual(b.flatten(p, "stop"), D("99"))
        self.assertEqual(len([c for c in toss.placed("SELL") if c[2] == "MARKET"]), 1)
        self.assertEqual((p.exit_qty, p.exit_order_id), (10, None))

    def test_exit_cancel_unconfirmed_retry_does_not_sell(self):
        b, toss, clock = make()
        p = b.arm_target(pos())
        toss.market_fill = None
        orig_place, orig_cancel = toss.place_order, toss.cancel_order

        def place(**kw):
            if kw.get("order_type") != "MARKET":
                return orig_place(**kw)
            oid = f"oid-{len(toss.orders) + 1}"
            toss.orders[oid] = {"qty": kw["qty"], "status": "PENDING", "filled": 0, "avg": None, "type": "MARKET"}
            toss.calls.append(("place", "SELL", "MARKET", kw["qty"], None, kw["client_order_id"]))
            return oid

        def cancel(oid):  # 매도 주문 취소가 안 먹음 (PENDING_CANCEL 에 머묾)
            if toss.orders[oid].get("type") == "MARKET":
                toss.calls.append(("cancel", oid))
                toss.orders[oid]["status"] = "PENDING_CANCEL"
                return oid
            return orig_cancel(oid)
        toss.place_order, toss.cancel_order = place, cancel
        with self.assertRaises(BrokerError):
            b.flatten(p, "stop")
        sell = p.exit_order_id
        with self.assertRaises(BrokerError):
            b.flatten(p, "stop")
        self.assertEqual(len([c for c in toss.placed("SELL") if c[2] == "MARKET"]), 1)
        toss.fill(sell, 10, D("97"))  # 결국 다 체결됨
        self.assertEqual(b.flatten(p, "stop"), D("97"))
        self.assertEqual(len([c for c in toss.placed("SELL") if c[2] == "MARKET"]), 1)

    def test_target_fills_during_flatten_cancel(self):
        b, toss, clock = make()
        p = b.arm_target(pos())
        orig_cancel = toss.cancel_order

        def cancel(oid):  # 취소 직전에 목표가 다 체결됨
            toss.fill(oid, 10, D("104"))
            return orig_cancel(oid)
        toss.cancel_order = cancel
        self.assertEqual(b.flatten(p, "flat"), D("104"))
        self.assertEqual([c for c in toss.placed("SELL") if c[2] == "MARKET"], [])

    def test_exit_capped_by_sellable(self):
        b, toss, clock = make()
        p = b.arm_target(pos())
        toss.held = 6
        with self.assertRaises(BrokerError):  # 10주 중 6주만 팔림 → 엔진이 경고
            b.flatten(p, "stop")
        self.assertEqual(toss.placed("SELL")[-1][2:4], ("MARKET", 6))
        self.assertEqual(p.exit_qty, 6)

    def test_exit_sellable_zero_raises_no_order(self):
        b, toss, clock = make()
        p = b.arm_target(pos())
        toss.held = 0
        with self.assertRaises(BrokerError) as cm:
            b.flatten(p, "stop")
        self.assertIn("매도가능 0주", str(cm.exception))
        self.assertEqual([c for c in toss.placed("SELL") if c[2] == "MARKET"], [])

    def test_exit_lost_response_after_idempotency_window_never_oversells(self):
        b, toss, clock = make()
        p = b.arm_target(pos())
        orig_place = toss.place_order

        def place(**kw):  # 토스는 접수·체결했는데 응답이 유실됨
            orig_place(**kw)
            if kw.get("order_type") == "MARKET":
                raise TossError(503, "unavailable", "응답 없음")
            return f"oid-{len(toss.orders)}"
        toss.place_order = place
        with self.assertRaises(TossError):
            b.flatten(p, "stop")
        self.assertEqual(p.exit_attempt, 0)  # 응답 유실은 같은 ID 로 재시도
        clock.sleep(11 * 60)  # 멱등 창(10분)이 지남
        toss.place_order = orig_place
        with self.assertRaises(BrokerError):
            b.flatten(p, "stop")
        sold = sum(o["filled"] for o in toss.orders.values() if o["side"] == "SELL")
        self.assertLessEqual(sold, 10)
        self.assertEqual(len([c for c in toss.placed("SELL") if c[2] == "MARKET"]), 1)

    def test_exit_rejection_uses_fresh_id(self):
        b, toss, clock = make()
        p = b.arm_target(pos())
        orig_place = toss.place_order

        def place(**kw):
            if kw.get("order_type") == "MARKET":
                raise TossError(422, "rejected", "거절")
            return orig_place(**kw)
        toss.place_order = place
        with self.assertRaises(TossError):
            b.flatten(p, "stop")
        toss.place_order = orig_place
        b.flatten(p, "stop")
        self.assertTrue(toss.placed("SELL")[-1][5].endswith("-x2"))

    def test_price_gap_60s_warns(self):
        b, toss, clock = make()
        p = b.arm_target(pos())
        toss.price_fail = True
        self.assertIsNone(b.check(p, FLAT_BY))
        self.assertFalse(b.stale)
        clock.sleep(55)
        self.assertIsNone(b.check(p, FLAT_BY))
        self.assertFalse(b.stale)
        clock.sleep(5)
        self.assertIsNone(b.check(p, FLAT_BY))
        self.assertTrue(b.stale)
        toss.price_fail = False
        self.assertIsNone(b.check(p, FLAT_BY))
        self.assertFalse(b.stale)


class ClientIdTests(unittest.TestCase):
    def test_client_id_format(self):
        self.assertEqual(client_id("2026-12-15", "NVDA", 1, "buy"), "dt-20261215-NVDA-1-buy")
        for sym in ("BRK.B", "A" * 40, "X/Y Z"):
            cid = client_id("2026-12-15", sym, 12, "tp")
            self.assertTrue(cid.startswith("dt-"))
            self.assertTrue(cid.endswith("-12-tp"))
            self.assertLessEqual(len(cid), 36)
            self.assertRegex(cid, r"^[A-Za-z0-9_-]+$")


class PaperTests(unittest.TestCase):
    def test_paper_never_calls_place_order(self):
        b, toss, clock = make(PaperBroker)
        p = b.enter("NVDA", 10, D("100.2"), 120, "2026-12-15", 1)
        self.assertEqual((p.qty, p.entry), (10, D("100.2")))
        p = b.arm_target(replace(p, stop=D("98"), target=D("104")))
        toss.last_price = D("101")
        self.assertIsNone(b.check(p, FLAT_BY))
        toss.last_price = D("104.5")
        self.assertEqual(b.check(p, FLAT_BY), ("target", D("104")))
        toss.last_price = D("97.5")
        self.assertEqual(b.check(p, FLAT_BY), ("stop", D("97.5")))
        clock.t = FLAT_BY
        toss.last_price = D("101")
        self.assertEqual(b.check(p, FLAT_BY), ("flat", D("101")))
        self.assertEqual(b.flatten(p, "flat"), D("101"))
        self.assertEqual([c for c in toss.calls if c[0] in ("place", "cancel")], [])


class LostTargetTests(unittest.TestCase):
    """목표 주문 ID 를 잃었는데 토스엔 남아 있음 → 손절 때 그 주문을 먼저 취소하고 판다."""

    def _lost(self, toss, cid=None, filled=0):
        toss.orders["tp-x"] = {"symbol": "NVDA", "side": "SELL", "qty": 10, "price": D("104"), "type": "LIMIT",
                               "status": "PARTIAL_FILLED" if filled else "PENDING", "filled": filled,
                               "avg": D("104") if filled else None,
                               "cid": cid or client_id("2026-12-15", "NVDA", 1, "tp")}

    def test_stop_cancels_lost_target_by_client_id(self):
        b, toss, clock = make()
        self._lost(toss)
        toss.orders["other"] = {"symbol": "NVDA", "side": "SELL", "qty": 10, "price": D("104"), "type": "LIMIT",
                                "status": "PENDING", "filled": 0, "avg": None, "cid": "dt-20261215-NVDA-2-tp"}
        toss.held = 20  # 다른 포지션 번호의 주문은 건드리지 않는다
        p = pos(date="2026-12-15")
        toss.last_price = D("97")
        reason, price = b.check(p, FLAT_BY)
        self.assertEqual(reason, "stop")
        self.assertIn(("cancel", "tp-x"), toss.calls)
        self.assertNotIn(("cancel", "other"), toss.calls)
        self.assertEqual(toss.placed("SELL")[-1][2:4], ("MARKET", 10))
        self.assertEqual(p.exit_qty, 10)

    def test_stop_cancels_lost_target_without_client_id(self):
        b, toss, clock = make()
        toss.rows_have_cid = False
        self._lost(toss, cid="hidden", filled=3)
        p = pos(date="2026-12-15")
        price = b.flatten(p, "stop")
        self.assertIn(("cancel", "tp-x"), toss.calls)
        self.assertEqual(toss.placed("SELL")[-1][2:4], ("MARKET", 7))  # 체결된 3주는 반영
        self.assertEqual(p.exit_qty, 10)
        self.assertEqual(price, (D("104") * 3 + D("99") * 7) / 10)

    def test_open_orders_failure_does_not_block_partial_sell(self):
        b, toss, clock = make()
        toss.held = 6
        toss.open_orders = lambda symbol=None: (_ for _ in ()).throw(TossError(503, "x", "down"))
        p = pos(date="2026-12-15")
        with self.assertRaises(BrokerError):
            b.flatten(p, "stop")
        self.assertEqual(toss.placed("SELL")[-1][2:4], ("MARKET", 6))


class FeeTests(unittest.TestCase):
    def test_entry_and_exit_fees_accumulate(self):
        b, toss, clock = make()
        toss.commission, toss.tax = "0.5", None
        orig_get = toss.get_order
        toss.get_order = lambda oid: (toss.fill(oid, 10, D("100")) if toss.orders[oid]["side"] == "BUY" else None,
                                      orig_get(oid))[1]
        p = b.enter("NVDA", 10, D("100.2"), 120, "2026-12-15", 1)
        self.assertEqual(p.fees, D("0.5"))
        p = b.arm_target(replace(p, stop=D("98"), target=D("104")))
        toss.fill(p.target_order_id, 4, D("104"))
        toss.commission, toss.tax = "0.3", "0.05"
        b.flatten(p, "stop")
        self.assertEqual(p.fees, D("0.5") + 2 * D("0.35"))  # 목표 일부 체결 + 시장가 매도

    def test_paper_has_no_fee_field_effect(self):
        b, toss, clock = make(PaperBroker)
        self.assertEqual(b.enter("NVDA", 10, D("100"), 120, "2026-12-15", 1).fees, D(0))


if __name__ == "__main__":
    unittest.main()
