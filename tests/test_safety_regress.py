"""국장·미장 봇 안전장치 결함 1~15 회귀 테스트 (2026-12-22 감사). 클래스·메서드 이름의 번호 = 결함 번호. 실제 토스에는 접속하지 않는다."""
import json
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from decimal import Decimal as D
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from laoer import krtoken
from laoer import toss as T
from laoer.config import ConfigError, _load_daytrade, _load_krtrade
from laoer.krtrade import engine as E
from laoer.krtrade import skill as S
from laoer.toss import READ_LIMITS, TossClient, TossError
from tests import test_dt_engine as US
from tests import test_kr_engine as KR
from tests import test_toss as HT

ROOT = Path(__file__).resolve().parents[1]
DOWN, REFUSED = TossError(500, "x", "down"), TossError(422, "x", "주문 거절")
TODAY, YESTERDAY = "2026-12-16", "2026-12-15"


class KrLive(unittest.TestCase):
    """국장 실전 엔진 + 진짜 DtBroker + 가짜 토스 (test_kr_engine 의 준비를 빌림). 갭 +2%, 레버리지 20,000원, 100만원."""
    price, run_for, sells = KR.KrLiveFaultTest.price, KR.KrLiveFaultTest.run_for, KR.KrLiveFaultTest.sells

    def setUp(self):
        KR.KrLiveFaultTest.setUp(self)

    def at(self, hh, mm, ss=0, day=16):
        self.clock.t = datetime(2026, 12, day, hh, mm, ss)
        self.eng.tick()

    def buys(self):
        return [c[3] for c in self.toss.placed("BUY")]

    def titles(self, level=None):
        return [m.title for m in self.notes.sent if level in (None, m.level)]

    def set_gap(self, open_, etf=((TODAY, 100),)):
        """229200 시가 open_ (전날 10,000), 살 ETF 의 1분봉은 etf = (날짜, 거래량) 들."""
        ref = [KR.candle(TODAY + "T09:01", open_, open_), KR.candle(YESTERDAY + "T15:30", 10000, 10000)]
        bars = [KR.candle(d + "T09:01", 20000, 20000, v) for d, v in etf]
        self.skill.bars_1m = lambda sym: ref if sym == E.GAP_REF else bars


class KrSafetyTest(KrLive):
    # ---- 1
    def test_01_flat_at_1518_without_any_price(self):
        self.eng.tick()
        self.skill.prices = {"229200": DOWN, "233740": None}
        self.at(15, 18)
        self.assertEqual(self.sells(), [("MARKET", 49)])

    def test_01_blind_for_5_minutes_warns_then_sells(self):
        self.eng.tick()
        self.skill.prices = {"229200": DOWN, "233740": DOWN}
        self.clock.t = datetime(2026, 12, 16, 11, 0)
        self.run_for(290)
        self.assertEqual(self.sells(), [])
        self.assertIn("[국장] ⚠️ 토스 시세 1분 넘게 실패", self.titles("warn"))
        self.run_for(20)
        self.assertEqual(self.sells(), [("MARKET", 49)])
        self.assertTrue(any("시세 5분 끊김" in t for t in self.titles("error")))

    def test_01_one_price_alive_is_not_blind(self):
        self.eng.tick()
        self.skill.prices = {"229200": DOWN, "233740": D(20000)}
        self.clock.t = datetime(2026, 12, 16, 11, 0)
        self.run_for(900)
        self.assertEqual(self.sells(), [])

    # ---- 2
    def lost_order(self):
        """접수·체결됐는데 응답이 끊기고, 다시 내니 거절, 주문 목록에도 안 보인다."""
        self.toss.held = 7  # 봇이 사기 전부터 있던 주식
        self.toss.errs = {"place": [TossError(0, "network-error", "timeout"), TossError(400, "x", "거절")]}
        self.toss.closed_orders = lambda **kw: []

    def test_02_reject_after_lost_reply_adopts_only_the_increase(self):
        self.lost_order()
        self.run_for(60)
        [p] = self.eng.st["positions"]
        self.assertEqual((p["qty"], p["before"], self.eng.st["live_entry"]), (49, 7, None))
        self.skill.prices["229200"] = D(10100)
        self.eng.tick()
        self.assertEqual((self.sells(), self.toss.total()), ([("MARKET", 49)], 7))

    def test_02_not_closed_while_holdings_unknown(self):
        self.lost_order()
        self.eng.tick()
        self.toss.errs["holding"] = [DOWN] * 99
        self.run_for(120)
        self.assertIsNotNone(self.eng.st["live_entry"])
        self.toss.errs["holding"] = []
        self.run_for(40)
        self.assertEqual(self.eng.st["positions"][0]["qty"], 49)

    # ---- 3
    def test_03_live_buy_is_canceled_and_late_holding_is_adopted(self):
        KR.KrLiveFaultTest.live_unknown(self, 700)
        self.toss.errs = {}
        self.toss.held = 20  # 주문 조회엔 체결 0주인데 계좌에는 들어와 있음
        self.run_for(60)
        self.assertEqual(self.toss.orders["oid-1"]["status"], "CANCELED")
        [p] = self.eng.st["positions"]
        self.assertEqual((p["qty"], self.eng.st["live_entry"], len(self.buys())), (20, None, 1))

    # ---- 4
    def test_04_waits_until_etf_trades_today(self):
        for etf in (((YESTERDAY, 100),), ((TODAY, 0), (YESTERDAY, 100))):  # 오늘 봉 없음 / 전날 종가로 채운 거래량 0 봉
            self.set_gap(10200, etf)
            self.run_for(20)
            self.assertEqual((self.buys(), self.eng.st.get("gap_day")), ([], None))
        self.set_gap(10200)
        self.eng.tick()
        self.assertEqual(self.buys(), [49])

    def test_04_never_traded_until_0910_skips_day(self):
        self.set_gap(10200, ((YESTERDAY, 100),))
        self.run_for(600)
        self.set_gap(10200)
        self.eng.tick()
        self.assertEqual(self.buys(), [])
        self.assertIn("첫 체결 없음", self.eng.st["gap"]["note"])

    # ---- 5
    def test_05_abnormal_gap_blocks_entry_and_warns(self):
        self.set_gap(11300)  # +13%
        self.skill.prices["229200"] = D(11300)
        self.run_for(30)
        self.assertEqual(self.buys(), [])
        self.assertIn("상한 ±12%", self.eng.st["gap"]["note"])
        self.assertEqual(len(self.titles("warn")), 1)

    def test_05_gap_inside_cap_still_buys(self):
        self.set_gap(11100)
        self.skill.prices["229200"] = D(11100)
        self.eng.tick()
        self.assertEqual(len(self.buys()), 1)

    # ---- 6
    def test_06_loss_limit_caps_qty(self):
        self.eng.kt.skill["max_loss_per_trade_krw"] = 5000
        self.eng.tick()
        [p] = self.eng.st["positions"]
        self.assertEqual(p["qty"], 11)  # 5,000 ÷ (지정가 상한 20,100 − 손절선 도달 때 ETF 약 19,647)
        self.assertLessEqual(p["max_loss"], 5000)

    def test_06_wider_real_stop_counts(self):
        """코스닥150 이 시가보다 더 올라 있으면 손절선까지가 더 멀다: 그 거리로 잰다."""
        self.eng.kt.skill["max_loss_per_trade_krw"] = 20000
        self.skill.prices["229200"] = D(10500)
        self.eng.tick()
        qty = self.buys()[0]
        self.assertLessEqual(qty * 20000 * 2 * (1 - 10100 / 10500), 20000)

    def test_06_zero_means_off_and_too_small_buys_nothing(self):
        self.eng.kt.skill["max_loss_per_trade_krw"] = 100
        self.eng.tick()
        self.assertEqual(self.buys(), [])
        self.assertIn("1주도 못 삼", self.eng.st["gap"]["note"])
        self.eng.st["gap_day"] = None
        self.eng.kt.skill["max_loss_per_trade_krw"] = 0
        self.eng.tick()
        self.assertEqual(self.buys(), [49])

    # ---- 7
    def restart(self):
        broker = self.eng.broker
        self.eng = E.KrTrader(self.eng.kt, self.skill, self.notes, Path(self.tmp.name), clock=self.clock, sleep=self.clock.sleep)
        self.eng.broker = broker
        self.eng.tick()

    def test_07_manual_sale_found_at_restart_is_never_sold_again(self):
        self.eng.tick()
        self.toss.held = -49  # 봇이 꺼진 동안 토스 앱에서 직접 팖
        self.restart()
        self.assertEqual(len(self.eng.st["positions"]), 1)  # 한 번 읽고 바로 버리지는 않는다
        self.run_for(E.GONE_SEC + 10)
        self.assertEqual((self.eng.st["positions"], self.eng.st["orphans"][0]["held"]), ([], 0))
        self.assertTrue(any("장부에서 뺍니다" in t for t in self.titles("error")))
        self.toss.held = 0  # 그 뒤 사용자가 같은 종목을 다시 삼
        self.at(15, 18)
        self.assertEqual(self.sells(), [])
        self.assertIn("장부에서 뺌 233740", self.eng.status().text())

    def test_07_partial_manual_sale_still_exits_the_rest(self):
        """일부를 직접 팔아도 남은 봇 몫은 손절·정리하고, 원래 있던 7주는 남긴다 (통째로 손 떼지 않는다)."""
        self.toss.held = 7
        self.eng.tick()
        self.toss.held = 7 - 20
        self.skill.prices["229200"] = D(10100)
        self.eng.tick()
        self.assertEqual((self.sells(), self.toss.total()), ([("MARKET", 29)], 7))
        self.run_for(E.GONE_SEC + 20)
        self.assertEqual((self.sells(), self.toss.total(), self.eng.st["positions"]), ([("MARKET", 29)], 7, []))
        self.assertLess(self.eng.st["cash"], 1_010_000)  # 없는 20주만 어림해 돌려놓음 (두 번 더하지 않음)

    def test_07_one_share_short_is_not_abandoned_at_1518(self):
        self.eng.tick()
        self.toss.held = -1
        self.at(15, 18)
        self.assertEqual(self.sells(), [("MARKET", 48)])

    def test_07_user_shares_not_sold_when_holdings_lookup_fails(self):
        self.toss.held = 7
        self.eng.tick()
        self.toss.held = 7 - 49  # 봇 몫을 다 직접 팖
        self.toss.errs["holding"] = [DOWN] * 999  # 매도가능 수량(7주)만 읽힘
        self.at(15, 18)
        self.run_for(300)
        self.assertEqual((self.sells(), self.toss.total()), ([], 7))

    def test_07_mixed_shares_wait_until_account_is_readable(self):
        self.toss.held = 7
        self.eng.tick()
        self.toss.errs.update(holding=[DOWN] * 2, sellable=[DOWN] * 2)
        self.at(15, 18)
        self.assertEqual(self.sells(), [])
        self.assertTrue(any("계좌 보유 확인 실패" in t for t in self.titles("warn")))
        self.run_for(15)
        self.assertEqual((self.sells(), self.toss.total()), ([("MARKET", 49)], 7))

    def test_07_lost_sell_reply_after_partial_fill_is_settled(self):
        """매도가 접수돼 20주만 팔렸는데 응답이 끊김: 직접 판 것으로 오해하지 않고 그 주문을 정산한 뒤 나머지를 판다."""
        self.eng.tick()
        place = self.toss.place_order

        def place_order(**kw):
            oid = place(**kw)
            if kw["side"] == "SELL" and len(self.toss.placed("SELL")) == 1 and self.toss.orders[oid]["filled"] == 49:
                self.toss.orders[oid].update(status="PARTIAL_FILLED", filled=20)
                raise TossError(0, "network-error", "timeout")
            return oid
        self.toss.place_order = place_order
        self.at(15, 18)
        self.run_for(15)
        self.assertEqual((self.sells(), self.toss.total(), self.eng.st["positions"]), ([("MARKET", 49), ("MARKET", 29)], 0, []))
        self.assertFalse(self.eng.st.get("orphans"))

    def test_07_own_shares_are_kept_apart(self):
        self.toss.held = 7
        self.eng.tick()
        self.restart()
        self.assertEqual(self.eng.st["positions"][0]["before"], 7)
        self.at(15, 18)
        self.assertEqual((self.sells(), self.toss.total()), ([("MARKET", 49)], 7))

    def test_07_brief_short_reading_or_failed_lookup_still_exits(self):
        self.eng.tick()
        self.skill.prices["229200"] = D(10100)
        self.toss.held = -49
        self.eng.tick()  # 보유가 한 번 모자라게 보임: 팔지도, 손 떼지도 않는다
        self.assertEqual((self.sells(), len(self.eng.st["positions"])), ([], 1))
        self.toss.held = 0
        self.toss.errs["holding"] = [DOWN]  # 확인을 못 하면 손절이 우선
        self.eng.tick()
        self.assertEqual(self.sells(), [("MARKET", 49)])

    def test_07_no_buy_when_holdings_unknown_and_no_buy_over_leftover(self):
        self.toss.errs["holding"] = [DOWN] * 99
        self.run_for(60)
        self.assertEqual(self.buys(), [])
        self.toss.errs, self.eng.st["gap_day"], self.eng._fails = {}, None, {}
        self.eng.tick()
        self.assertEqual(self.buys(), [49])
        self.toss.errs["reject"] = [REFUSED] * 999
        self.at(15, 18)
        self.set_gap(10200)
        self.at(9, 1, 5, day=17)  # 전날 것을 아직 못 팔았으면 새로 안 산다
        self.assertEqual(self.buys(), [49])

    # ---- 8
    def test_08_one_ref_failure_does_not_sell_at_converted_stop(self):
        self.eng.tick()
        self.clock.t = datetime(2026, 12, 16, 11, 0)
        self.skill.prices = {"229200": DOWN, "233740": D(19000)}  # 환산 손절가 아래
        self.eng.tick()
        self.assertEqual(self.sells(), [])
        self.skill.prices["229200"] = D(10190)  # 바로 돌아옴: 손절선 위
        self.run_for(60)
        self.assertEqual(self.sells(), [])
        self.skill.prices["229200"] = None
        self.run_for(25)
        self.assertEqual(self.sells(), [])
        self.run_for(10)  # 30초 넘게 이어지면 환산 손절가로
        self.assertEqual(self.sells(), [("MARKET", 49)])

    # ---- 12
    def test_12_short_price_failure_is_retried(self):
        self.skill.prices["233740"] = DOWN
        self.run_for(15)
        self.assertEqual((self.buys(), self.eng.st.get("gap_day")), ([], None))
        self.skill.prices["233740"] = D(20000)
        self.eng.tick()
        self.assertEqual(self.buys(), [49])
        self.run_for(60)
        self.assertEqual(self.buys(), [49])

    def test_12_gives_up_after_limit_with_alert(self):
        self.skill.prices["233740"] = None
        self.run_for(40)
        self.assertIn("5번 실패", self.eng.st["gap"]["note"])
        self.assertEqual(len([t for t in self.titles("warn") if "갭 매매 안 함" in t]), 1)
        self.skill.prices["233740"] = D(20000)
        self.run_for(30)
        self.assertEqual(self.buys(), [])

    # ---- 13
    def refused_sells(self):
        return 9999 - len(self.toss.errs["reject"])

    def test_13_refused_sell_backs_off_stops_and_resumes_at_1518(self):
        self.eng.tick()
        self.toss.errs["reject"] = [REFUSED] * 9999
        self.clock.t = datetime(2026, 12, 16, 10, 0)
        self.skill.prices["229200"] = D(10100)
        self.run_for(60)
        self.assertEqual(self.refused_sells(), 4)  # 0·5·15·35초 (5초마다면 12번)
        self.run_for(3600)
        self.assertEqual(self.refused_sells(), E.EXIT_MAX)
        self.assertEqual(len([t for t in self.titles("error") if "매도 12번 거절" in t]), 1)
        self.toss.errs["reject"] = []
        self.at(15, 17)
        self.assertEqual(self.sells(), [])
        self.at(15, 18)
        self.assertEqual(self.sells(), [("MARKET", 49)])

    def test_13_refusals_from_1518_do_not_push_exit_into_the_auction(self):
        self.eng.tick()
        self.toss.errs["reject"] = [REFUSED] * 9999
        self.clock.t = datetime(2026, 12, 16, 15, 18)
        self.run_for(80)  # 15:19:20 까지 거절
        self.toss.errs["reject"] = []
        while not self.sells() and self.clock.t < datetime(2026, 12, 16, 15, 21):
            self.run_for(5)
        self.assertEqual(self.sells(), [("MARKET", 49)])
        self.assertLessEqual(self.clock.t, datetime(2026, 12, 16, 15, 19, 40))

    def test_13_no_sell_order_outside_market_hours(self):
        self.eng.tick()
        self.toss.errs["reject"] = [REFUSED] * 9999
        self.at(15, 29, 50)
        n = self.refused_sells()
        self.clock.t = datetime(2026, 12, 16, 15, 30)
        self.run_for(1800)
        self.at(8, 59, 50, day=17)
        self.assertEqual(self.refused_sells(), n)
        self.assertEqual(len([t for t in self.titles() if "매도 대기" in t]), 1)
        self.toss.errs["reject"] = []
        self.at(9, 0, 0, day=17)
        self.assertEqual(self.sells(), [("MARKET", 49)])

    def test_13_network_failure_keeps_retrying_every_tick(self):
        self.eng.tick()
        self.toss.errs["sellable"] = [DOWN] * 20
        self.skill.prices["229200"] = D(10100)
        self.clock.t = datetime(2026, 12, 16, 10, 0)
        self.run_for(110)
        self.assertEqual(self.sells(), [("MARKET", 49)])

    # ---- 15
    def fill_later(self, how):
        """시장가 매도가 바로 다 안 차는 토스: how(주문 번호, 수량) 가 체결시킨다."""
        place = self.toss.place_order

        def place_order(**kw):
            oid = place(**kw)
            if kw["side"] == "SELL":
                o = self.toss.orders[oid]
                o.update(status="PENDING", filled=0, avg=None)
                how(oid, kw["qty"])
            return oid
        self.toss.place_order = place_order

    def test_15_partial_fills_finish_before_the_auction(self):
        self.eng.tick()
        self.fill_later(lambda oid, qty: self.toss.fill(oid, (qty + 1) // 2, D(19900)))
        self.at(15, 18)
        self.assertEqual(self.eng.st["positions"], [])
        self.assertEqual(sum(o["filled"] for o in self.toss.orders.values() if o["side"] == "SELL"), 49)
        self.assertLess(self.clock.t, datetime(2026, 12, 16, 15, 19, 30))

    def test_15_auction_order_is_left_until_the_close(self):
        self.eng.tick()
        self.fill_later(lambda oid, qty: None)
        get = self.toss.get_order

        def get_order(oid):
            if self.clock.t >= datetime(2026, 12, 16, 15, 30) and self.toss.orders[oid]["status"] == "PENDING":
                self.toss.fill(oid, self.toss.orders[oid]["qty"], D(19900))
            return get(oid)
        self.toss.get_order = get_order
        saved = []
        self.eng.save = lambda save=self.eng.save: (saved.append([p.get("exit_order_id") for p in self.eng.st["positions"]]), save())
        self.at(15, 20, 1)
        self.assertEqual((self.sells(), self.eng.st["positions"]), ([("MARKET", 49)], []))  # 취소하고 다시 내지 않음
        self.assertIn(["oid-2"], saved)  # 기다리는 동안 꺼져도 주문 번호가 남는다


class KrPaperTest(unittest.TestCase):
    """모의 엔진(krlev·krgap1 과 같은 코드)도 4·5·6번이 같은 기준."""
    tearDown = KR.KrGapTest.tearDown

    def setUp(self):
        KR.KrGapTest.setUp(self)
        self.skill.prices = {"229200": D(10190), "233740": D(20000)}

    def test_04_paper_needs_todays_trade(self):
        ref = list(reversed(self.bars))
        self.skill.bars_1m = lambda sym: ref if sym == E.GAP_REF else ref[1:]  # ETF 는 오늘 거래량 0 봉뿐
        self.eng.tick()
        self.assertEqual(self.eng.st["positions"], [])
        self.skill.bars_1m = lambda sym: ref
        self.eng.tick()
        self.assertEqual(len(self.eng.st["positions"]), 1)

    def test_05_paper_gap_cap(self):
        self.bars[-1] = KR.candle(TODAY + "T09:02", 8700, 8700)
        self.eng.tick()
        self.assertIn("상한", self.eng.st["gap"]["note"])
        self.assertEqual((self.eng.st["positions"], self.notes.sent[-1].level), ([], "warn"))

    def test_06_paper_loss_limit(self):
        self.eng.kt.skill["max_loss_per_trade_krw"] = 50000
        self.eng.tick()
        [p] = self.eng.st["positions"]
        self.assertLessEqual(p["max_loss"], 50000)
        self.assertLess(p["qty"], 249)


class UsGapTest(unittest.TestCase):
    setUp, make, at, _go = US.EngineTest.setUp, US.EngineTest.make, US.EngineTest.at, US.GapEngineTest._go

    def test_05_abnormal_gap_blocks_live_rule_and_paper_variants(self):
        for extra in ("", "gap_tqqq=true\n", "gap_orb=true\n"):
            with self.subTest(extra):
                self.setUp()
                eng = self.go_none("116", extra)
                self.assertEqual((eng.positions, self.broker.entered), ([], []))
                self.assertIn("상한 ±15%", eng.state["day"]["gap"]["note"])
                self.assertIsNone(eng.state["day"].get("orb"))
                self.assertEqual(len([t for t in self.cap.titles() if "갭이 너무 커서" in t]), 1)

    def go_none(self, open_, extra):
        """_go 와 같지만 entry_mode = none (모의 조합은 이 모드에서만 켜진다)."""
        make = self.make
        self.make = lambda extra: make(extra=extra.replace('"lasthour"', '"none"'))
        try:
            return self._go(open_, extra)
        finally:
            del self.make

    def test_05_cap_is_configurable(self):
        eng = self._go("116", "gap_max_pct=20\n")
        self.assertEqual(US.pos1(eng).symbol, "SOXL")

    def test_06_limit_applies_only_when_switch_is_on(self):
        self.skill.qty = 1000  # 스킬 계산이 한도를 넘겨 줘도
        eng = self._go(extra="gap_risk_limits=true\n")
        p = US.pos1(eng)
        self.assertLessEqual(p.qty * (p.entry - p.stop), 50)
        self.assertGreater((p.qty + 1) * (p.entry - p.stop), 50)

    def test_06_switch_off_stays_all_cash(self):
        self.assertEqual(US.pos1(self._go()).qty, 88)  # 사용자가 정한 값 그대로

    def test_14_status_tells_the_real_rule(self):
        eng = self.go_none("101", "")
        text = eng.status().text()
        self.assertIn("장부 현금 전부 (1회 손실 한도 안 씀)", text)
        self.assertNotIn("약 -$50", text)

    def test_14_status_shows_limit_when_on(self):
        eng = self._go("101", "gap_risk_limits=true\n")
        self.assertIn("1회 손실 $50", eng.status().text())


class UsRecoveryTest(unittest.TestCase):
    """9번으로 조회 제한이 짧아진 뒤에도 미장이 산 주식을 잊지 않는다."""
    setUp, make, at = US.EngineTest.setUp, US.EngineTest.make, US.EngineTest.at
    _kill_during_wait, _go = US.FinalFixTest._kill_during_wait, US.GapEngineTest._go

    def test_09_filled_buy_is_found_after_a_long_outage(self):
        self._kill_during_wait(fill_now=True)
        self.toss.holdings["NVDA"] = US.Holding(10, "100.2")
        holding, self.toss.open_orders_fail = self.toss.holding, True
        self.toss.holding = mock.Mock(side_effect=DOWN)
        self.clock.t = US.et(10, 1)
        eng = self.make(dry_run=False)
        eng.reconcile()
        for m in (2, 3, 4):  # 몇 분째 조회가 안 됨: '안 샀다' 로 닫지 않고, 새로 사지도 않는다
            self.at(US.et(10, m))
            self.assertEqual((eng.positions, eng.state["pending_entry"]["symbol"]), ([], "NVDA"))
        self.assertEqual(len([t for t in self.cap.titles() if "진입 주문 결과를 모름" in t]), 1)
        self.toss.holding, self.toss.open_orders_fail = holding, False
        self.at(US.et(10, 5))
        self.assertEqual((US.pos1(eng).qty, eng.state["pending_entry"]), (10, None))
        self.assertEqual(len(eng.state["day"]["entries"]), 1)

    def test_09_gap_entry_survives_a_short_price_failure(self):
        price, fails = self.toss.price, [DOWN, DOWN]

        def flaky(sym):
            if sym == "SOXX" and self.clock.t >= US.et(9, 31) and fails:
                raise fails.pop()
            return price(sym)
        self.toss.price = flaky
        self.assertEqual((US.pos1(self._go()).symbol, fails), ("SOXL", []))


class ConfigTextTest(unittest.TestCase):
    def test_05_gap_max_defaults_and_guards(self):
        self.assertEqual((_load_krtrade({"budget_krw": 1}).gap_max_pct, _load_daytrade({}).gap_max_pct), (12.0, 15.0))
        for bad in (0, 1.5, True, "12", 101, float("nan")):
            with self.assertRaises(ConfigError):
                _load_krtrade({"budget_krw": 1, "gap_max_pct": bad})
            with self.assertRaises(ConfigError):
                _load_daytrade({"gap_max_pct": bad})

    def test_06_bad_loss_limit_is_refused(self):
        for bad in (-1, "50000", True, float("nan")):
            with self.assertRaises(ConfigError):
                _load_krtrade({"budget_krw": 1, "skill": {"max_loss_per_trade_krw": bad}})

    def test_14_no_paper_only_claims_left(self):
        import tomllib
        text = (ROOT / "config.example.toml").read_text(encoding="utf-8")
        kr = tomllib.loads(text)["krtrade"]
        self.assertEqual((kr["live_orders"], kr["gap_max_pct"]), (False, 12))
        for f in ("config.example.toml", "laoer/__main__.py", "laoer/config.py", "laoer/krtrade/engine.py", "README.md"):
            for stale in ("주문이 나가는 경로가 없다", "주문은 모의뿐", "모의 체결만)", "내부 모의 체결만", "기본 gap_fade=true", "`false` 만 됩니다"):
                self.assertNotIn(stale, (ROOT / f).read_text(encoding="utf-8"), f)


class SilentServer:
    """연결만 받고 답이 없는 서버."""

    def __enter__(self):
        self.s = socket.create_server(("127.0.0.1", 0))
        return f"http://127.0.0.1:{self.s.getsockname()[1]}"

    def __exit__(self, *a):
        self.s.close()


class QuoteTimeoutTest(unittest.TestCase):
    def calls(self, method, path, **kw):
        """매번 시간 초과 나는 토스: (시도마다 준 제한 시간, 다 합쳐 걸린 시간)."""
        now, waits = [0.0], []

        class Opener:
            def open(self, req, timeout):
                waits.append(timeout)
                now[0] += timeout
                raise TimeoutError("timed out")

        def sleep(sec):
            now[0] += sec
        c = TossClient("c", "s", base_url="http://x", opener=Opener(), sleep=sleep, **kw)
        c._access_token = "tok"
        with mock.patch.object(T.time, "monotonic", lambda: now[0]), self.assertRaises(TossError):
            c._call(method, path)
        return waits, now[0]

    def test_09_reads_are_short_and_bounded(self):
        waits, total = self.calls("GET", "/api/v1/prices", **READ_LIMITS)
        self.assertGreater(len(waits), 1)  # 한 번은 다시 해 본다
        self.assertLessEqual(max(waits), 5)
        self.assertLessEqual(total, 10)

    def test_09_orders_and_tecl_client_unchanged(self):
        self.assertEqual(self.calls("POST", "/api/v1/orders", **READ_LIMITS)[0], [15.0] * 5)
        self.assertEqual(self.calls("GET", "/api/v1/prices")[0], [15.0] * 5)

    def test_09_silent_server_does_not_block(self):
        lim = {"read_timeout": 0.3, "read_total": 1.0}
        with SilentServer() as url, tempfile.TemporaryDirectory() as d:
            f = Path(d) / "token.json"
            f.write_text(json.dumps({"access_token": "t", "expires_at": time.time() + 9999}), encoding="utf-8")
            t0 = time.monotonic()
            with self.assertRaises(TossError):
                TossClient("c", "s", base_url=url, token_path=f, **lim).price("SOXL")
            with self.assertRaises(krtoken.toss.TossError):  # 국장 스킬 시세 클라이언트
                krtoken.SharedTokenClient(("c", "s"), base=url, token_path=str(f), limits=lim).prices(["233740"])
            self.assertLess(time.monotonic() - t0, 3)

    def test_09_rate_limit_waits_are_bounded_for_kr_quotes(self):
        with tempfile.TemporaryDirectory() as d:
            f, slept = Path(d) / "token.json", []
            f.write_text(json.dumps({"access_token": "t", "expires_at": time.time() + 9999}), encoding="utf-8")
            c = krtoken.SharedTokenClient(("c", "s"), transport=lambda *a: (429, {"Retry-After": "60"}, "{}"), sleep=slept.append,
                                          token_path=str(f), limits=READ_LIMITS)
            with self.assertRaises(krtoken.toss.TossError):
                c.prices(["233740"])
            self.assertLess(sum(slept), 10)

    def test_09_bots_use_the_limits(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(S.KrSkill(Path(d), KR.kt(), "c", "s")._quotes()._limits, READ_LIMITS)
        src = (ROOT / "laoer" / "__main__.py").read_text(encoding="utf-8")
        self.assertEqual(src.count("**READ_LIMITS"), 3)  # 미장(실전·모의 공용), 국장 모의, 국장 실전


class SharedTokenTest(unittest.TestCase):
    def setUp(self):
        self.fake = HT.FakeToss()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), HT.make_handler(self.fake))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.file = self.dir / "token.json"

    def kr(self):
        return krtoken.SharedTokenClient(("c", "s"), base=self.url, token_path=str(self.file))

    def bot(self):
        return TossClient("c", "s", base_url=self.url, token_path=self.file)

    def test_10_kr_quotes_reuse_the_token_another_bot_renewed(self):
        kr, bot = self.kr(), self.bot()
        kr.prices(["TECL"])
        bot.price("TECL")
        self.assertEqual(self.fake.tokens_issued, 1)
        self.fake.valid_token = "expired"
        bot.price("TECL")  # 다른 봇이 먼저 새로 받음
        self.assertEqual(self.fake.tokens_issued, 2)
        kr.prices(["TECL"])  # 옛 토큰으로 401 → 파일을 지우거나 또 받지 않고 새 토큰을 읽는다
        bot.price("TECL")
        self.assertEqual(self.fake.tokens_issued, 2)
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8"))["access_token"], "tok2")

    def test_10_simultaneous_expiry_issues_once(self):
        clients = [self.kr(), self.bot(), self.kr(), self.bot()]
        ask = [lambda c=c: (c.prices(["TECL"]) if isinstance(c, krtoken.SharedTokenClient) else c.price("TECL")) for c in clients]
        for f in ask:
            f()
        self.fake.valid_token = "expired"
        errs = []

        def run(f):
            try:
                f()
            except Exception as e:  # noqa: BLE001
                errs.append(e)
        ts = [threading.Thread(target=run, args=(f,)) for f in ask]
        [t.start() for t in ts]
        [t.join(30) for t in ts]
        self.assertEqual((errs, self.fake.tokens_issued), ([], 2))

    def test_10_skill_scripts_run_with_the_shared_client(self):
        """python krtoken.py <스크립트>: 스킬이 자기 방식대로 만든 클라이언트가 우리 것이고, 인자·종료 코드가 그대로다."""
        script = self.dir / "x.py"
        script.write_text("import sys\nfrom krcommon import data\nprint(type(data.client()).__name__, sys.argv[1:])\nsys.exit(3)\n", encoding="utf-8")
        with tempfile.TemporaryDirectory() as d:
            sk = S.KrSkill(Path(d), KR.kt(), "c", "s")
            sk.home.mkdir(parents=True)
            cmd = sk._cmd("trader-kr-lab/lab.py", ["run"])
            self.assertEqual((cmd[1], cmd[2].endswith("lab.py"), cmd[3:]), (krtoken.__file__, True, ["run"]))
            cp = subprocess.run([sys.executable, krtoken.__file__, str(script), "a", "b"], cwd=d, env=sk.env(), capture_output=True,
                                text=True, encoding="utf-8", timeout=60)
            self.assertEqual((cp.returncode, cp.stdout.strip()), (3, "SharedTokenClient ['a', 'b']"), cp.stderr)
            for rel in ("trader-kr-lab/lab.py", "trader-kr-risk/check.py", "trader-kr-news/news.py"):
                cp = subprocess.run(sk._cmd(rel, ["--help"]), cwd=d, env=sk.env(), capture_output=True, text=True, encoding="utf-8", timeout=60)
                self.assertEqual(cp.returncode, 0, cp.stderr)
            cp = subprocess.run([sys.executable, str(ROOT / "laoer/krtrade/today_run.py"), "1.5", "--help"], cwd=d, env=sk.env(),
                                capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(cp.returncode, 0, cp.stderr)


@unittest.skipUnless(shutil.which("powershell") or shutil.which("pwsh"), "PowerShell 없음")
class DeployGateTest(unittest.TestCase):
    """auto-deploy.ps1 의 판정 함수만 떼어 돌린다. 스크립트 전체(가져오기·재시작)는 절대 실행하지 않는다."""

    def run_ps(self, *names, body):
        src = (ROOT / "auto-deploy.ps1").read_text(encoding="utf-8-sig").replace("\r\n", "\n")
        funcs = [re.search(rf"^function {n}\b(?:[^\n]*}}|.*?^}})$", src, re.S | re.M)[0] for n in names]
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "t.ps1"
            f.write_text("\n".join(funcs) + "\n" + body, encoding="utf-8-sig")
            cp = subprocess.run([shutil.which("powershell") or shutil.which("pwsh"), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(f)],
                                capture_output=True, text=True, errors="replace", timeout=60)
        self.assertEqual(cp.returncode, 0, cp.stderr)
        return cp.stdout.split()

    def test_11_busy_time_windows(self):
        busy = "08:55 09:01 09:15 15:10 15:18 15:25 22:25 22:31 22:45 22:55 23:25 23:31 23:45 23:55 04:50 05:00 05:58 06:05".split()
        free = "08:54 09:16 12:00 15:09 15:26 18:00 22:24 22:56 23:24 23:56 00:00 04:49 06:06".split()
        out = self.run_ps("Test-BusyTime", body="".join(f"Test-BusyTime ([datetime]'2026-12-16T{t}:30')\n" for t in busy + free))
        self.assertEqual(dict(zip(busy + free, out)), {t: "True" if t in busy else "False" for t in busy + free})

    def test_11_kr_position_or_open_buy_defers(self):
        docs = ['{"positions": [], "live_entry": null}', '{"positions": []}', '{"positions": [{"id": 1}]}', '{"positions": [], "live_entry": {"symbol": "233740"}}']
        out = self.run_ps("Test-KrBusy", body="".join(f"Test-KrBusy ('{d}' | ConvertFrom-Json)\n" for d in docs))
        self.assertEqual(out, ["False", "False", "True", "True"])

    def test_11_stuck_alert_after_30_minutes_then_daily(self):
        body = """$stuck = Join-Path $PSScriptRoot 'stuck.txt'
function Send-Note($m, $level) { $script:sent++ }
$script:sent = 0
$t = [datetime]'2026-12-25T00:00:00'
foreach ($m in 0, 29, 30, 31, 600, 1469, 1470) { Set-Stuck 'why' $t.AddMinutes($m); $script:sent }
Clear-Stuck
Set-Stuck 'why' $t.AddMinutes(2000); $script:sent
"""
        out = self.run_ps("Read-Text", "Set-Stuck", "Clear-Stuck", body=body)
        self.assertEqual(out, ["0", "0", "1", "1", "1", "1", "2", "2"])

    def test_11_gates_come_before_fetch_and_restart(self):
        src = (ROOT / "auto-deploy.ps1").read_text(encoding="utf-8-sig")
        body = src[src.index("$lock = Join-Path"):]
        first = min(body.index("Restart-Bots $short"), body.index("git fetch"))
        self.assertLess(body.index("if (Test-BusyTime (Get-Date)) { exit 0 }"), first)
        self.assertLess(body.index("if (Test-KrBusy "), first)


if __name__ == "__main__":
    unittest.main()
