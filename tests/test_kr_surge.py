"""국장 거래대금 상위 돌파 모의 봇 (laoer/krtrade/surge.py): 감시 목록, 보류 사유, 매수·매도 체결, 장 마감 요약, 주문 길 없음."""
import json
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from laoer.config import KrtradeConfig
from laoer.daytrade.papertoss import PaperBlocked
from laoer.krtrade import surge as G
from laoer.krtrade.skill import PaperKrSkill
from laoer.notify import PaperNotifier
from laoer.toss import TossError

DAY = "2026-12-23"
CAL = {"date": DAY, "integrated": {"regularMarket": {"startTime": f"{DAY}T09:00:00+09:00", "singlePriceAuctionStartTime": f"{DAY}T15:20:00+09:00",
                                                     "endTime": f"{DAY}T15:30:00+09:00"}}}
SYM = "000001"


def at(hm, sec=12):
    return datetime.fromisoformat(f"{DAY}T{hm}:{sec:02d}")


def stock(s, **kw):
    return {"symbol": s, "name": f"종목{s}", "securityType": "STOCK", "isCommonShare": True, "status": "ACTIVE", "koreanMarketDetail": {}, **kw}


class Toss:
    """SurgeQuotes 흉내. 분봉은 (분 → 종가, 거래량), 호가는 그때 시각으로 새것."""

    def __init__(self):
        self.now, self.hits = at("08:50"), []
        self.cal, self.ranked, self.rank_n, self.stocks = CAL, [f"{i:06d}" for i in range(1, 41)], 0, {}
        self.bars, self.last, self.ask, self.bid, self.book_age, self.warnings, self.err = {}, {}, {}, {}, 0, [], {}

    def _hit(self, path):
        self.hits.append(path)
        if path in self.err:
            raise self.err[path]

    def get(self, path, **kw):
        self._hit(path)
        if path.endswith("market-calendar/KR"):
            return {"today": self.cal}
        if path.endswith("rankings"):
            assert kw["duration"] == "1d"  # 오늘 누적
            self.rank_n += 1
            return {"rankedAt": str(self.rank_n), "rankings": [{"symbol": s} for s in self.ranked]}
        if path.endswith("/stocks"):
            return [self.stocks.get(s) or stock(s) for s in kw["symbols"].split(",")]
        if path.endswith("/warnings"):
            return self.warnings
        if path.endswith("price-limits"):
            return {"upperLimitPrice": "13000", "lowerLimitPrice": "7000"}
        return [{"symbol": s, "lastPrice": str(self.last.get(s, 9000))} for s in kw["symbols"].split(",")]

    def candles(self, sym, interval, count, before=None):
        self._hit("candles")
        out = []
        for m, (c, v) in sorted(self.bars.get(sym, {}).items(), reverse=True):
            end = at("09:00", 0) + timedelta(minutes=m + 1)
            if end <= self.now:
                out.append({"timestamp": end.isoformat() + "+09:00", "openPrice": c, "highPrice": c, "lowPrice": c, "closePrice": c, "volume": v})
        return out, None

    def orderbook(self, sym):
        self._hit("orderbook")
        side = lambda p: [] if p is None else [{"price": str(p), "volume": "100000"}]  # noqa: E731
        return {"timestamp": (self.now - timedelta(seconds=self.book_age)).isoformat() + "+09:00",
                "asks": side(self.ask.get(sym, 10060)), "bids": side(self.bid.get(sym, 10050))}

    def price(self, sym):
        self._hit("price")
        return Decimal(str(self.last[sym]))


class WatchListTest(unittest.TestCase):
    def test_join_leave_rejoin_and_cap(self):
        w, r = {}, [f"{i:06d}" for i in range(1, 61)]
        t = at("09:02")
        new, gone = G.update_watch(w, r, t)
        self.assertEqual((new, gone), (r[:20], []))
        down = r[1:31] + r[:1]  # 1번이 31위
        self.assertEqual(G.update_watch(w, down, t)[1], [])           # 한 번은 봐준다
        self.assertEqual(G.update_watch(w, r, t)[1], [])              # 돌아오면 다시 0번부터
        G.update_watch(w, down, t)
        self.assertEqual(G.update_watch(w, down, t)[1], ["000001"])   # 2번 연속
        self.assertNotIn("000001", G.update_watch(w, r, t + timedelta(minutes=9))[0])
        self.assertIn("000001", G.update_watch(w, r, t + timedelta(minutes=10))[0])
        w = {}
        for i in range(0, 60, 10):  # 30위 안에는 남아 있어 안 빠지는 채로 계속 들어온다
            G.update_watch(w, r[i:] + r[:i], t, held=r)
        self.assertEqual(len(w["on"]), 40)

    def test_held_symbol_is_not_dropped(self):
        w, r = {}, [f"{i:06d}" for i in range(1, 61)]
        G.update_watch(w, r, at("09:02"))
        for _ in range(3):
            G.update_watch(w, r[1:], at("09:04"), held={"000001"})
        self.assertIn("000001", w["on"])


class SurgeBotTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t, self.sent = Toss(), []
        kt = KrtradeConfig(enabled=True, budget_krw=5_000_000, gap_follow=False, entry_mode="surge", watch_sec=0,
                           skill={"max_loss_per_trade_krw": 50000, "max_daily_loss_krw": 150000, "max_trades_per_day": 3, "max_order_krw": 4000000,
                                  "commission_rate": 0.0006, "sell_tax_rate": 0.002, "flat_by": "15:18"})
        root = Path(self.tmp.name)
        self.eng = G.SurgeTrader(kt, PaperKrSkill(root / "krtrade", kt, self.t), SimpleNamespace(send=self.sent.append), root,
                                 clock=lambda: self.t.now, sleep=lambda s: None)
        self.breakout(SYM)

    def breakout(self, sym, close=10050, vol=300):
        """09:00~09:14 고가 10,000 (분당 100주) → 09:15~09:19 봉이 close 로 끝남."""
        self.t.bars[sym] = {**{m: (10000, 100) for m in range(15)}, **{m: (close, vol) for m in range(15, 20)}}
        self.t.last[sym] = close

    def tick(self, hm, sec=12):
        self.t.now = at(hm, sec)
        self.eng.tick()

    def holds(self):
        return sorted(k.rsplit("|", 1)[1] for k in self.eng.st["logged"])

    def buy(self):
        self.tick("09:02")
        self.tick("09:20")
        self.assertEqual([p["symbol"] for p in self.eng.st["positions"]], [SYM], self.holds())
        return self.eng.st["positions"][0]

    # ---------------- 감시

    def test_filters_and_ignored_responses(self):
        self.t.stocks = {"000002": stock("000002", securityType="ETF"), "000003": stock("000003", name="무슨스팩1호"),
                         "000004": stock("000004", koreanMarketDetail={"krxTradingSuspended": True}), "000005": stock("000005", isCommonShare=False), "000006": stock("000006", listDate=DAY)}
        self.tick("09:02")
        on = self.eng.st["surge"]["watch"]["on"]
        self.assertEqual((len(on), [s for s in self.t.stocks if s in on]), (20, []))
        self.t.ranked = self.t.ranked[25:] + [f"{i:06d}" for i in range(101, 121)]  # 001~025 가 모두 사라짐
        self.tick("09:04", 10)
        self.t.err = {"/api/v1/rankings": TossError(500, "x", "down")}   # 실패는 두 번째 이탈로 세지 않음
        self.tick("09:06", 15)
        self.t.err, self.t.rank_n = {}, 1                                  # 앞과 같은 rankedAt
        self.tick("09:08", 20)
        self.assertIn(SYM, self.eng.st["surge"]["watch"]["on"])
        self.t.rank_n, keep = 7, self.t.ranked
        self.t.ranked = keep[:10]                                          # 모자란 응답
        self.tick("09:10", 25)
        self.assertIn(SYM, self.eng.st["surge"]["watch"]["on"])
        self.t.ranked = keep[::-1]
        self.tick("09:12", 30)
        on = list(self.eng.st["surge"]["watch"]["on"])
        self.assertEqual(on[:20], keep[::-1][:20])                         # 훑는 순서 = 지금 순위 순
        self.assertNotIn(SYM, self.eng.st["surge"]["watch"]["on"])
        rows = [json.loads(x) for x in (self.eng.dir / "watch.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertIn(("제외", SYM), {(r["kind"], r["symbol"]) for r in rows})

    def test_holiday_does_nothing(self):
        self.t.cal = {"date": DAY, "integrated": None}
        for hm in ("09:02", "09:20", "15:45"):
            self.tick(hm)
        self.assertEqual((self.t.hits, self.sent, self.eng.st["orders"]), (["/api/v1/market-calendar/KR"], [], []))

    # ---------------- 진입

    def test_buys_at_ask_with_risk_limit(self):
        p = self.buy()
        self.assertEqual((p["entry"], p["stop"], p["target"], p["flat_by"], p["setup"]), (10060, 9550, 10660, "15:18", "surge"))
        self.assertTrue(45000 < p["max_loss"] <= 50000, p["max_loss"])
        self.assertEqual(self.eng.st["cash"], 5_000_000 - p["qty"] * 10060 - int(p["qty"] * 10060 * 0.0006))
        self.tick("09:25")
        self.assertEqual(len(self.eng.st["orders"]), 1)  # 같은 신호로 두 번 안 삼

    def test_hold_codes(self):
        vi = [{"warningType": "VI_STATIC", "startDate": DAY, "endDate": None}]
        for code, change in (
            ("VOLUME_LOW", lambda: self.breakout(SYM, vol=100)),
            ("CHASE", lambda: self.t.ask.update({SYM: 10210})),
            ("BACK_BELOW", lambda: self.t.ask.update({SYM: 10000})),
            ("STALE_QUOTE", lambda: setattr(self.t, "book_age", 11)),
            ("VI", lambda: setattr(self.t, "warnings", vi)),
            ("WARNING", lambda: self.t.stocks.update({SYM: stock(SYM, status="DELISTED")}) or self.eng._info.update({SYM: stock(SYM)})),
            ("API_429", lambda: self.t.err.update({"orderbook": TossError(429, "rate", "x")})),
            ("QUOTE_FAIL", lambda: self.t.err.update({"/api/v1/price-limits": TossError(500, "x", "x")})),
            ("CASH", lambda: self.eng.st.update(cash=400_000)),
            ("DAILY_LOSS", lambda: self.eng.st["orders"].append({"date": DAY, "kind": "entry", "symbol": "9", "order_id": "z", "max_loss": 110000})),
            ("MAX_TRADES", lambda: self.eng.st["orders"].extend({"date": DAY, "kind": "entry", "symbol": str(i), "order_id": str(i), "max_loss": 1} for i in range(3))),
            ("DUPLICATE", lambda: self.eng.st["orders"].append({"date": DAY, "kind": "entry", "symbol": SYM, "order_id": "z", "max_loss": 1})),
        ):
            with self.subTest(code):
                self.setUp()
                self.tick("09:02")
                change()
                self.tick("09:20")
                self.assertEqual((self.holds(), self.eng.st["positions"]), ([code], []))

    def test_late_signal_and_max_positions(self):
        self.tick("09:02")
        self.tick("09:36")  # 신호 09:20 → 16분
        self.assertEqual((self.holds(), self.eng.st["positions"]), (["STALE_SIGNAL"], []))
        self.setUp()
        for i in (2, 3, 4):
            self.breakout(f"{i:06d}")
        self.eng.kt.skill["max_trades_per_day"] = 9
        self.eng.kt.skill["max_daily_loss_krw"] = 900000
        self.tick("09:02")
        self.tick("09:20")
        self.assertEqual((len(self.eng.st["positions"]), self.holds()), (3, ["MAX_POSITIONS"]))

    def test_no_entry_after_cutoff(self):
        self.t.bars[SYM] = {**{m: (10000, 100) for m in range(350)}, **{m: (10050, 300) for m in range(345, 350)}}
        self.tick("09:02")
        self.tick("14:51")
        self.assertEqual(self.eng.st["orders"], [])

    def test_time_window_stop_and_target_from_config(self):
        for frm, bought in (("09:25", False), ("09:20", True)):
            with self.subTest(frm):
                self.setUp()
                self.eng.kt = replace(self.eng.kt, surge_from=frm, surge_until="10:00", surge_stop_pct=7, surge_target_pct=10)
                self.tick("09:02")
                self.tick("09:20")  # 돌파 09:20
                pos = self.eng.st["positions"]
                self.assertEqual([(p["stop"], p["target"]) for p in pos], [(9350, 11070)] if bought else [])
                self.assertEqual(self.holds(), [])  # 시간대 밖은 보류 사유로 적지 않는다
        self.t.hits.clear()
        self.tick("10:17")  # 살 시간이 지나면 순위를 안 받는다
        self.assertNotIn("/api/v1/rankings", self.t.hits)

    # ---------------- 청산

    def test_stop_target_and_flat_sell_at_bid(self):
        for hm, last, bid, reason in (("10:00", 9540, 9530, "stop"), ("10:00", 10700, 10690, "target"), ("15:18", 10100, 10090, "flat")):
            with self.subTest(reason):
                self.setUp()
                self.buy()
                self.t.ranked = [f"{i:06d}" for i in range(200, 240)]  # 순위에서 사라져도 청산까지 본다
                self.t.last[SYM], self.t.bid[SYM] = last, bid
                self.tick(hm)
                x = self.eng.st["trades"][-1]
                self.assertEqual((x["reason"], x["exit"], self.eng.st["positions"]), (reason, bid, []))

    def test_no_bid_keeps_position_and_book_failure_uses_last(self):
        self.buy()
        self.t.last[SYM], self.t.bid[SYM] = 7000, None  # 하한가: 매수 호가 없음
        self.tick("10:00")
        self.assertEqual(len(self.eng.st["positions"]), 1)
        self.t.err = {"orderbook": TossError(500, "x", "x")}
        self.tick("10:01")
        self.assertEqual((self.eng.st["trades"][-1]["exit"], self.eng.st["positions"]), (7000, []))

    def test_held_prices_in_one_call_outside_busy_seconds(self):
        self.breakout("000002")
        self.tick("09:02")
        self.tick("09:20")
        self.assertEqual(len(self.eng.st["positions"]), 2)
        self.t.last.update({SYM: 9540, "000002": 10100})
        self.t.bid[SYM] = 9530
        self.t.hits.clear()
        self.tick("09:21", 9)                                              # 매분 첫 10초는 안 묻는다
        self.assertEqual((self.t.hits, len(self.eng.st["positions"])), ([], 2))
        self.t.err = {"/api/v1/prices": TossError(429, "rate", "x")}
        self.tick("09:21", 10)                                             # 못 받으면 안 판다
        self.assertEqual((self.t.hits, len(self.eng.st["positions"])), (["/api/v1/prices"], 2))
        self.t.err = {}
        self.t.hits.clear()
        self.tick("09:21", 20)                                             # 두 종목을 한 번에 묻고, 손절에 닿은 것만 판다
        self.assertEqual((self.t.hits, [p["symbol"] for p in self.eng.st["positions"]]), (["/api/v1/prices", "orderbook"], ["000002"]))
        self.assertEqual(self.eng.st["trades"][-1]["reason"], "stop")

    # ---------------- 요약·주문 길

    def test_day_summary(self):
        self.breakout("000002", vol=100)
        self.buy()
        self.t.last[SYM], self.t.bid[SYM] = 10100, 10090
        self.tick("15:18")
        self.tick("15:39")
        self.assertFalse([m for m in self.sent if "요약" in m.title])
        self.tick("15:40")
        self.tick("15:41")
        m = [m for m in self.sent if "요약" in m.title]
        self.assertEqual(len(m), 1)
        pnl = self.eng.st["trades"][-1]["pnl"]
        self.assertEqual(m[0].lines[:3], ["감시 20종목, 편입 20번, 매수 전환 1번", "보류 사유: 거래량 부족 1",
                                          f"오늘 손익 {pnl:+,}원, 모의 장부 {5_000_000 + pnl:,}원. 조회 실패 0번 (호출 한도 429 0번)"])
        day, got = datetime(2026, 12, 23, 7, tzinfo=timezone.utc), []  # 디스코드 하루 요약에 내용까지 간다
        n = PaperNotifier([SimpleNamespace(send=got.append)], "krsurge", Path(self.tmp.name) / "outbox.jsonl", now=lambda: day)
        n.send(m[0])
        day += timedelta(days=1)
        n.flush_summaries()
        self.assertEqual(got[0].lines[-3:], m[0].lines[:3])

    def test_quotes_client_only_reads(self):
        q = G.SurgeQuotes("id", "sec", base_url="https://openapi.test", token_path=Path(self.tmp.name) / "t.json")
        for method, path in (("POST", "/api/v1/orders"), ("GET", "/api/v1/orders"), ("GET", "/api/v1/holdings"), ("GET", "/api/v1/accounts"),
                             ("POST", "/api/v1/rankings"), ("GET", "/api/v1/stocks/000001/warnings/x")):
            with self.subTest(path), self.assertRaises(PaperBlocked):
                q._call(method, path)
        for path in ("rankings", "stocks", "stocks/000001/warnings", "price-limits", "market-calendar/KR", "prices", "orderbook", "candles"):
            self.assertTrue(q._allowed("/api/v1/" + path), path)
        self.assertIsNone(self.eng.broker)


if __name__ == "__main__":
    unittest.main()
