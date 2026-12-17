"""1주 시험 무인 실행 — 가짜 토스·가짜 재시작으로만."""
import tempfile
import tomllib
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from laoer.daytrade import livetest_auto as A
from laoer.toss import TossError
from tests.test_dt_livetest import FakeToss

OPEN = datetime(2026, 12, 17, 14, 31, tzinfo=timezone.utc)  # 뉴욕 09:31
CONFIG = '[daytrade]\nenabled = true\ndry_run = true  # 모의\n[daytrade.ai]\nenabled = false\n[krtrade]\ndry_run = true\n'


class Toss(FakeToss):
    bp = D("5658")
    cancel_works = True
    sell_works = True

    def buying_power(self, c):
        return self.bp

    def market_calendar_us(self):
        start = OPEN - timedelta(minutes=1)
        return {"today": {"date": "2026-12-17", "regularMarket": {
            "startTime": start.isoformat(), "endTime": (start + timedelta(hours=6, minutes=30)).isoformat()}}}

    def open_conditionals(self, s):
        return [{**self.oco, "conditionalOrderId": "c1"}] if self.oco else []

    def cancel_conditional(self, cid):
        if not self.cancel_works:
            raise TossError(500, "internal", "")
        super().cancel_conditional(cid)

    def place_order(self, **kw):
        if kw["side"] == "SELL" and not self.sell_works:
            raise TossError(400, "rejected", "")
        return super().place_order(**kw)


class AutoTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "config.toml").write_text(CONFIG, encoding="utf-8")
        self.toss, self.sent, self.now, self.starts = Toss(), [], OPEN, True
        for name in ("laoer.daytrade.livetest_auto.log", "laoer.daytrade.broker.log"):
            p = mock.patch(name)
            p.start()
            self.addCleanup(p.stop)

    def dry_run(self):
        return tomllib.loads((self.root / "config.toml").read_text(encoding="utf-8"))["daytrade"]["dry_run"]

    def restart(self):
        with open(self.root / "daytrade.log", "a", encoding="utf-8") as f:
            f.write("[단타] 시작 · " + ("모의" if self.dry_run() or not self.starts else "실거래") + "\n")

    def sleep(self, s):
        self.now += timedelta(seconds=s)

    def run_auto(self):
        cfg = SimpleNamespace(symbol="TECL", run=SimpleNamespace(state_dir=self.root),
                              daytrade=SimpleNamespace(enabled=True, dry_run=True, budget_usd=D("5600")))
        return A.auto(cfg, self.toss, SimpleNamespace(send=self.sent.append), self.root, "2026-12-17",
                      lambda: self.now, self.sleep, self.restart)

    def test_clean_run_switches_only_daytrade_to_live(self):
        self.assertTrue(self.run_auto())
        self.assertEqual(self.toss.calls, [("BUY", "MARKET"), ("OCO", "2026-12-18"), ("OCO-CANCEL", "c1"), ("SELL", "MARKET")])
        cfg = tomllib.loads((self.root / "config.toml").read_text(encoding="utf-8"))
        self.assertFalse(cfg["daytrade"]["dry_run"])
        self.assertTrue(cfg["krtrade"]["dry_run"])
        self.assertIn("실전 전환 완료", self.sent[0].title)

    def test_market_closed_places_nothing(self):
        self.now = OPEN - timedelta(hours=2)
        self.assertFalse(self.run_auto())
        self.assertEqual(self.toss.calls, [])

    def test_low_balance_places_nothing(self):
        self.toss.bp = D("5000")
        self.assertFalse(self.run_auto())
        self.assertEqual(self.toss.calls, [])
        self.assertIn("잔고 부족", self.sent[0].title)

    def test_token_error_places_nothing(self):
        self.toss.buying_power = mock.Mock(side_effect=TossError(401, "invalid-token", ""))
        self.assertFalse(self.run_auto())
        self.assertEqual(self.toss.calls, [])
        self.assertTrue(self.dry_run())

    def test_oco_not_armed_sells_and_stays_paper(self):
        self.toss.oco_works = False
        self.assertFalse(self.run_auto())
        self.assertEqual(self.toss.held, 0)
        self.assertTrue(self.dry_run())

    def test_cancel_failure_stays_paper_and_says_so(self):
        self.toss.cancel_works = False
        self.assertFalse(self.run_auto())
        self.assertTrue(self.dry_run())
        self.assertIn("조건주문", self.sent[0].title)

    def test_sell_failure_stays_paper_and_says_so(self):
        self.toss.sell_works = False
        self.assertFalse(self.run_auto())
        self.assertTrue(self.dry_run())
        self.assertIn("보유 남아 있음", self.sent[0].title)

    def test_buy_response_lost_but_filled_is_sold(self):
        real = self.toss.place_order

        def lost(**kw):
            oid = real(**kw)
            if kw["side"] == "BUY":
                raise TossError(0, "network-error", "")
            return oid

        self.toss.place_order = lost
        self.assertFalse(self.run_auto())
        self.assertEqual(self.toss.held, 0)
        self.assertTrue(self.dry_run())

    def test_buy_lost_and_account_check_flaky_is_still_sold(self):
        real, hold, fails = self.toss.place_order, self.toss.holding, []

        def lost(**kw):
            oid = real(**kw)
            if kw["side"] == "BUY":
                fails.extend([1, 1])
                raise TossError(0, "network-error", "")
            return oid

        def flaky(s):
            if fails:
                fails.pop()
                raise TossError(0, "network-error", "")
            return hold(s)

        self.toss.place_order, self.toss.holding = lost, flaky
        self.assertFalse(self.run_auto())
        self.assertEqual(self.toss.held, 0)

    def test_oco_accepted_but_response_lost_and_not_matched_is_cancelled(self):
        real = self.toss.place_oco

        def lost(**kw):
            real(**kw)
            raise TossError(502, "bad-gateway", "")

        self.toss.place_oco = lost
        self.assertFalse(self.run_auto())
        self.assertEqual((self.toss.held, self.toss.oco), (0, None))
        self.assertIn(("OCO-CANCEL", "c1"), self.toss.calls)
        self.assertTrue(self.dry_run())

    def test_live_start_not_seen_rolls_back(self):
        self.starts = False
        self.assertFalse(self.run_auto())
        self.assertTrue(self.dry_run())
        self.assertIn("모의로 되돌림", self.sent[0].title)

    def test_open_paper_position_places_nothing(self):
        (self.root / "daytrade_engine.json").write_text('{"paper": {"positions": [{"symbol": "NVDA"}]}}', encoding="utf-8")
        self.assertFalse(self.run_auto())
        self.assertEqual(self.toss.calls, [])


if __name__ == "__main__":
    unittest.main()
