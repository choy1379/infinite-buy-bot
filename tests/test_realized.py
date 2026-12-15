"""봇 밖에서 판 종목의 실현 손익 기록: 계산, 중복 방지, 평단 보존."""

import tempfile
import unittest
from datetime import datetime, timedelta
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace

from laoer.realized import KST, RealizedLog, build_record, derive_costs, normalize_sell, sync, sync_view

SELL_KO = {
    "orderId": "k1", "symbol": "KO", "side": "SELL", "status": "FILLED", "currency": "USD", "quantity": "120", "price": "87.00",
    "orderedAt": "2026-10-08T22:50:00+09:00",
    "execution": {"filledQuantity": "120", "averageFilledPrice": "87.00", "filledAmount": "10440.00", "commission": "1.04", "tax": "0.30", "filledAt": "2026-10-08T23:40:12+09:00"},
}
BUY_KO = {**SELL_KO, "orderId": "k0", "side": "BUY"}
CANCELED = {**SELL_KO, "orderId": "k2", "status": "CANCELED", "execution": {"filledQuantity": "0"}}
SELL_TECL = {**SELL_KO, "orderId": "t1", "symbol": "TECL"}
HOLD = {"items": [{"symbol": "KO", "name": "코카콜라", "quantity": "314", "averagePurchasePrice": "87.744493"}]}


class FakeToss:
    def __init__(self, orders, held=HOLD):
        self.orders, self.held, self.fx_at, self.fail_orders, self.calls = orders, held, [], False, []

    def holdings_all(self):
        return self.held

    def closed_orders(self, **kw):
        if self.fail_orders:
            raise RuntimeError("down")
        self.calls.append(kw)
        sym, a, b = kw.get("symbol"), kw.get("start"), kw.get("end")
        return [o for o in self.orders if (not sym or o["symbol"] == sym)
                and (not a or o["orderedAt"][:10] >= a) and (not b or o["orderedAt"][:10] <= b)]

    def exchange_rate(self, at=None, **kw):
        self.fx_at.append(at)
        return D("1388.50")


class NormalizeTest(unittest.TestCase):
    def test_only_filled_sells(self):
        self.assertEqual(normalize_sell(SELL_KO)["qty"], D(120))
        self.assertIsNone(normalize_sell(BUY_KO))
        self.assertIsNone(normalize_sell(CANCELED))

    def test_loss_in_usd_and_krw(self):
        rec = build_record(normalize_sell(SELL_KO), D("87.744493"), D("1388.50"), "코카콜라")
        # (87.00 - 87.744493) × 120 - 1.04 - 0.30 = -90.67916
        self.assertEqual(rec["plUsd"], "-90.68")
        self.assertEqual(rec["plKrw"], "-125908")  # -90.67916 × 1388.50
        self.assertEqual((rec["date"], rec["qty"], rec["price"], rec["fx"]), ("2026-10-08", "120", "87.00", "1388.50"))

    def test_unknown_cost_leaves_pl_empty(self):
        rec = build_record(normalize_sell(SELL_KO), None, D("1388.50"))
        self.assertIsNone(rec["plUsd"])
        self.assertIsNone(rec["plKrw"])

    def test_krw_stock_is_won_only(self):
        sell = {**SELL_KO, "symbol": "005930", "currency": "KRW"}
        sell["execution"] = {**SELL_KO["execution"], "averageFilledPrice": "58900", "filledQuantity": "10", "commission": "0", "tax": "0"}
        rec = build_record(normalize_sell(sell), D("61200"), None)
        self.assertIsNone(rec["plUsd"])
        self.assertEqual(rec["plKrw"], "-23000")


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "realized.json"
        self.now = datetime(2026, 10, 9, 1, 0, tzinfo=KST)

    def tearDown(self):
        self.tmp.cleanup()

    def test_records_new_sells_once_and_skips_bot_symbol(self):
        toss = FakeToss([SELL_KO, BUY_KO, CANCELED, SELL_TECL])
        rlog = RealizedLog(self.path)
        new = sync(toss, rlog, skip_symbol="TECL", now=self.now)
        self.assertEqual([r["orderId"] for r in new], ["k1"])
        self.assertEqual(new[0]["name"], "코카콜라")
        self.assertEqual(toss.fx_at, ["2026-10-08T23:40:12+09:00"])  # 체결 시각의 환율
        again = sync(toss, RealizedLog(self.path), skip_symbol="TECL", now=self.now)
        self.assertEqual(again, [])  # 다시 돌려도 중복 기록 없음
        view = RealizedLog(self.path).view()
        self.assertEqual((view["totalUsd"], view["totalKrw"], len(view["items"])), ("-90.68", "-125908", 1))

    def test_cost_is_kept_after_everything_is_sold(self):
        sync(FakeToss([], HOLD), RealizedLog(self.path), skip_symbol="TECL", now=self.now)
        later = FakeToss([SELL_KO], {"items": []})  # 다 팔아서 보유에서 사라진 뒤
        new = sync(later, RealizedLog(self.path), skip_symbol="TECL", now=self.now)
        self.assertEqual(new[0]["cost"], "87.744493")

    def test_cost_from_past_buys_when_not_held(self):
        def o(oid, side, q, px, at):
            return {**SELL_KO, "orderId": oid, "symbol": "DE", "side": side, "orderedAt": at, "execution": {**SELL_KO["execution"], "filledQuantity": q, "averageFilledPrice": px, "filledAt": at}}
        orders = [o("s1", "SELL", "30", "500", "2026-09-28T23:00:00+09:00"), o("b1", "BUY", "20", "400", "2026-09-01T23:00:00+09:00"),
                  o("b2", "BUY", "40", "460", "2026-09-10T23:00:00+09:00"), o("s0", "SELL", "30", "480", "2026-09-20T23:00:00+09:00")]
        got = derive_costs(orders)
        self.assertEqual(got["s0"], D("420.043333"))  # 선입선출: (20*400+10*460)/30 = 420 + 매수 수수료
        self.assertEqual(got["s1"], D("460.026000"))  # 남은 30주는 460에 산 것
        self.assertNotIn("x", derive_costs([o("s", "SELL", "5", "1", "2026-09-28T23:00:00+09:00")]))  # 매수 기록 없으면 모름
        toss = FakeToss(orders, {"items": []})
        new = sync(toss, RealizedLog(self.path), now=datetime(2026, 9, 29, 1, 0, tzinfo=KST))
        self.assertEqual({r["orderId"]: r["cost"] for r in new}, {"s1": "460.026000", "s0": "420.043333"})
        spans = [(c["start"], c["end"]) for c in toss.calls if c.get("symbol") == "DE"]
        self.assertGreater(len(spans), 5)  # 1년을 구간으로 나눠 조회
        self.assertTrue(all(a <= b for a, b in spans))

    def test_backfills_old_records_without_cost(self):
        rlog = RealizedLog(self.path)
        rlog.sells["k1"] = build_record(normalize_sell(SELL_KO), None, D("1388.5"), "x")
        rlog.save()
        toss = FakeToss([SELL_KO, {**BUY_KO, "execution": {**BUY_KO["execution"], "averageFilledPrice": "80", "filledAt": "2026-09-01T10:00:00+09:00"}}], {"items": []})
        sync(toss, RealizedLog(self.path), now=self.now)
        rec = RealizedLog(self.path).sells["k1"]
        self.assertEqual(rec["cost"], "80.008667")  # 매수 수수료 1.04 포함
        self.assertEqual(rec["plUsd"], "837.62")

    def test_sell_before_same_day_buy_uses_fifo_not_later_avg(self):
        # 10/22 SOXL: 14:44에 40주를 팔고 22:13에 110주를 더 샀다. 나중에 본 보유 평단(89.60)을 원가로 쓰면 안 된다.
        def o(oid, side, q, px, at, fee="0"):
            return {**SELL_KO, "orderId": oid, "symbol": "SOXL", "side": side, "orderedAt": at,
                    "execution": {"filledQuantity": q, "averageFilledPrice": px, "commission": fee, "tax": "0", "filledAt": at}}
        orders = [o("b1", "BUY", "40", "92.20", "2026-10-21T23:00:00+09:00"), o("s1", "SELL", "40", "93.38", "2026-10-22T14:44:00+09:00"),
                  o("b2", "BUY", "110", "89.60", "2026-10-22T22:13:00+09:00")]
        held = {"items": [{"symbol": "SOXL", "name": "SOXL", "quantity": "110", "averagePurchasePrice": "89.60"}]}
        new = sync(FakeToss(orders, held), RealizedLog(self.path), now=datetime(2026, 10, 23, 1, 0, tzinfo=KST))
        self.assertEqual([(r["orderId"], r["cost"], r["plUsd"]) for r in new], [("s1", "92.200000", "47.20")])

    def test_old_records_recomputed_once_with_fifo(self):
        rlog = RealizedLog(self.path)
        rlog.sells["k1"] = build_record(normalize_sell(SELL_KO), D("70"), D("1388.5"), "x")  # 예전 방식의 틀린 원가
        rlog.save()
        buy = {**BUY_KO, "execution": {**BUY_KO["execution"], "averageFilledPrice": "80", "commission": "0", "filledAt": "2026-09-01T10:00:00+09:00"}}
        toss = FakeToss([SELL_KO, buy], {"items": []})
        sync(toss, RealizedLog(self.path), now=self.now)
        self.assertEqual(RealizedLog(self.path).sells["k1"]["cost"], "80.000000")
        self.assertTrue(RealizedLog(self.path).data["fifo"])
        toss.calls.clear()
        sync(toss, RealizedLog(self.path), now=self.now)
        self.assertFalse([c for c in toss.calls if c.get("symbol")])  # 두 번째부터는 과거 조회 안 함

    def test_sync_view_survives_api_failure_and_keeps_old_records(self):
        today = datetime.now(KST).replace(microsecond=0)  # sync_view 는 최근 14일만 보니 날짜를 오늘로
        recent = {**SELL_KO, "orderedAt": (today - timedelta(hours=1)).isoformat(),
                  "execution": {**SELL_KO["execution"], "filledAt": today.isoformat()}}
        bot = SimpleNamespace(cfg=SimpleNamespace(run=SimpleNamespace(state_dir=Path(self.tmp.name))), toss=FakeToss([recent]), symbol="TECL")
        v = sync_view(bot)
        self.assertEqual(len(v["items"]), 1)
        bot.toss.fail_orders = True
        self.assertEqual(len(sync_view(bot)["items"]), 1)

    def test_empty_gives_none(self):
        bot = SimpleNamespace(cfg=SimpleNamespace(run=SimpleNamespace(state_dir=Path(self.tmp.name))), toss=FakeToss([]), symbol="TECL")
        self.assertIsNone(sync_view(bot))


if __name__ == "__main__":
    unittest.main()
