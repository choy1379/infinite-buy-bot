import json
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path

from laoer.config import load_config
from laoer.daytrade.ai import Change, Decision
from laoer.daytrade.broker import BrokerError, DtBroker, PaperBroker, Position
from laoer.daytrade.engine import DayTrader, StartRefused
from laoer.daytrade import journal as J
from laoer.daytrade.ledger import Ledger
from laoer.daytrade.skill import ExitPlan, Hit, SkillError
from laoer.notify import Message
from laoer.toss import TossError


def pos1(eng):
    """첫 포지션 (없으면 None). 엔진은 여러 종목을 들 수 있다."""
    return eng.positions[0] if eng.positions else None

UTC = timezone.utc
ET = timezone(timedelta(hours=-5))
DAY = "2026-12-15"  # 화요일, 표준시 (09:30 ET = 14:30Z)


def et(h, m, s=0, day=15):
    return datetime(2026, 12, day, h, m, s, tzinfo=ET)


def sess(date, start, end):
    return {"date": date, "regularMarket": {"startTime": start, "endTime": end}}


CALENDAR = {
    "previousBusinessDay": sess("2026-12-14", "2026-12-14T14:30:00Z", "2026-12-14T21:00:00Z"),
    "today": sess(DAY, "2026-12-15T14:30:00Z", "2026-12-15T21:00:00Z"),
    "nextBusinessDay": sess("2026-12-16", "2026-12-16T14:30:00Z", "2026-12-16T21:00:00Z"),
}


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t

    def sleep(self, sec):
        self.t += timedelta(seconds=sec)


class Holding:
    def __init__(self, qty, avg):
        self.qty, self.avg = D(qty), D(avg)


class FakeToss:
    """시세·보유·주문. open_orders(symbol) 은 symbol 로 거른다 (실제 토스처럼). BUY 지정가는 바로 체결."""

    def __init__(self):
        self.prices: dict[str, D] = {}
        self.items: list[dict] = []          # holdings_all 의 items
        self.holdings: dict[str, Holding] = {}
        self.bp = D("10000")
        self.orders: dict[str, dict] = {}
        self.calls: list[tuple] = []
        self.calendar = CALENDAR
        self.fill_buys = True
        self.fail_next_sell = False  # 지정가 매도를 접수해 놓고 응답 없이 실패 (네트워크)
        self.rows_have_cid = True    # 미체결 목록 행에 clientOrderId 가 있는지 (토스 문서 미확인)
        self.open_orders_fail = False
        self.commission = "0"        # 체결이 있는 주문마다 붙는 수수료 (실거래 손익 테스트)
        self.candles: list | Exception | None = None  # None = day_candles() (돌파 확인됨)
        self.default_price: D | None = D("100.5")  # prices 에 없는 종목의 현재가 (None = 조회 실패)

    def market_calendar_us(self):
        return self.calendar

    def candles_1m(self, symbol, since=None, count=200):
        self.calls.append(("candles", symbol, since))
        if isinstance(self.candles, Exception):
            raise self.candles
        return day_candles() if self.candles is None else self.candles

    def price(self, symbol):
        self.calls.append(("price", symbol))
        if symbol not in self.prices and self.default_price is not None:  # 진입 직전 재확인용 (돌파 유지 가격)
            return self.default_price
        if symbol not in self.prices:
            raise TossError(503, "x", "no price")
        return self.prices[symbol]

    def holdings_all(self):
        return {"items": list(self.items)}

    def holding(self, symbol):
        return self.holdings.get(symbol)

    def buying_power(self, currency="USD"):
        return self.bp

    def sellable_quantity(self, symbol):
        h = self.holdings.get(symbol)
        return h.qty if h else D(0)

    def open_orders(self, symbol=None):
        if self.open_orders_fail:
            raise TossError(503, "x", "orders down")
        rows = [{"orderId": oid, "symbol": o["symbol"], "side": o["side"], "price": str(o["price"]),
                 "quantity": str(o["qty"]), "clientOrderId": o["cid"]}
                for oid, o in self.orders.items()
                if o["status"] in ("PENDING", "PARTIAL_FILLED") and (symbol is None or o["symbol"] == symbol)]
        if not self.rows_have_cid:
            for r in rows:
                del r["clientOrderId"]
        return rows

    def place_order(self, *, symbol, side, tif, qty, price, client_order_id, order_type="LIMIT"):
        self.calls.append(("place", symbol, side, order_type, qty, price, client_order_id))
        for oid, o in self.orders.items():  # clientOrderId 중복 제거 (토스 10분)
            if o["cid"] == client_order_id:
                return oid
        oid = f"oid-{len(self.orders) + 1}"
        self.orders[oid] = {"symbol": symbol, "side": side, "qty": qty, "price": price, "status": "PENDING",
                            "filled": 0, "avg": None, "cid": client_order_id}
        if (side == "BUY" and self.fill_buys) or order_type == "MARKET":
            fill_price = price if price is not None else self.prices[symbol]
            self.fill(oid, qty, fill_price)
        if side == "SELL" and order_type == "LIMIT" and self.fail_next_sell:
            self.fail_next_sell = False
            raise TossError(0, "network", "응답 없음")
        return oid

    def fill(self, oid, qty, price):
        o = self.orders[oid]
        o["filled"], o["avg"] = qty, D(price)
        o["status"] = "FILLED" if qty == o["qty"] else "PARTIAL_FILLED"

    def get_order(self, oid):
        o = self.orders[oid]
        q, p = o["filled"], o["avg"]
        return {"status": o["status"], "execution": {
            "filledQuantity": str(q), "averageFilledPrice": None if p is None else str(p),
            "filledAmount": str(q * (p or 0)), "commission": self.commission if q else "0", "tax": None}}

    def cancel_order(self, oid):
        self.calls.append(("cancel", oid))
        o = self.orders[oid]
        if o["status"] in ("PENDING", "PARTIAL_FILLED"):
            o["status"] = "CANCELED"
        return oid

    def placed(self):
        return [c for c in self.calls if c[0] == "place"]


KST9 = timezone(timedelta(hours=9))


def candle(t, high, close):
    return {"timestamp": t.astimezone(KST9).isoformat(timespec="milliseconds"), "openPrice": close,
            "highPrice": high, "lowPrice": "1", "closePrice": close, "volume": "100"}


def day_candles(or_high="99", close="100", missing=()):
    """토스 1분봉 (최신부터). 개장 15분 고가 or_high, 그 뒤 종가 close. 프리·애프터마켓은 150 (무시돼야 함)."""
    rows = [candle(et(9, 0) + timedelta(minutes=i), "150", "150") for i in range(30)]
    t = et(9, 30)
    while t < et(16, 0):
        if t not in missing:
            rows.append(candle(t, or_high if t < et(9, 45) else close, close))
        t += timedelta(minutes=1)
    rows += [candle(et(16, i), "150", "150") for i in range(10)]
    return rows[::-1]


def hit(symbol, end, close="100", hi="99", lo="98"):
    return Hit(symbol, end, D(close), D(hi), D(lo))


class FakeSkill:
    def __init__(self):
        self.watch = ["NVDA", "AMD", "AAPL", "TECL"]
        self.hits: list | Exception = []
        self.qty = 10
        self.risk: dict[str, tuple] = {}
        self.states: list[list] = []
        self.sizes: list[tuple] = []
        self.orb_calls = 0
        self.exit_calls: list[str] = []
        self.universe = 0
        self.daily_calls = 0
        self.daily_fail: list = []
        self.on_orb = None
        self.news_items: dict[str, list | Exception] = {}

    def refresh_universe(self):
        self.universe += 1

    def daily_watchlist(self):
        self.daily_calls += 1
        if self.daily_fail:
            raise self.daily_fail.pop(0)
        return list(self.watch)

    def orb_hits(self, symbols):
        assert symbols, "orb_hits([]) 금지"
        self.orb_calls += 1
        if self.on_orb:
            self.on_orb()
        if isinstance(self.hits, Exception):
            raise self.hits
        return list(self.hits)

    def exit_plan(self, h, stop, target, mvx, entry=None, rvol_days=0):
        self.exit_calls.append(h.symbol)
        self.exit_entries = getattr(self, "exit_entries", []) + [entry]
        e = h.close if entry is None else entry
        mid = (h.range_high + h.range_low) / 2
        r = e - mid
        return ExitPlan(h.symbol, e, mid, e + 2 * r, r, date=DAY, entry_time="10:00 AM",
                        stop_rule="or_mid", target_r=2.0, flat_by="15:55")

    def timemachine(self, plan):
        return "trade it"

    def whatif(self, symbol, date, bar, stop_rule, target_r, slip, live=None):
        self.whatifs = getattr(self, "whatifs", []) + [(symbol, date, bar, stop_rule, target_r, slip)]
        if live is not None:
            return {"exit_reason": "open", "exit_time": "10:40", "pnl_r": "0.40", "mae_r": "-0.30", "mfe_r": "0.80"}
        if symbol == "BAD":
            raise SkillError("timemachine: Yahoo 429")
        return {"exit_reason": "target", "exit_time": "10:40", "pnl_r": "2.00", "mae_r": "-0.30", "mfe_r": "2.00"}

    def size(self, plan, cash, limits, budget=None):
        self.sizes.append((plan, cash, limits))
        self.budgets = getattr(self, "budgets", []) + [budget]
        return self.qty

    def write_state(self, entries_today, positions, cash, prices):
        json.dumps(entries_today)  # JSON 이어야 한다
        self.states.append([dict(e) for e in entries_today])
        self.portfolios = getattr(self, "portfolios", []) + [([dict(p) for p in positions], cash, dict(prices))]

    def risk_check(self, plan, qty, limits):
        if plan.symbol in self.risk:
            return self.risk[plan.symbol]
        placed = self.states[-1] if self.states else []
        if len(placed) >= limits.max_trades_per_day:  # check.py 의 trades/day 규칙 흉내
            return False, ["max_trades_per_day reached"]
        return True, []

    def news(self, symbol):
        got = self.news_items.get(symbol, [])
        if isinstance(got, Exception):
            raise got
        return got

    def replay_rule(self, params, symbols, days=60):
        return 0.0, 0


class FakeAI:
    def __init__(self, available=True):
        self.available = available
        self.unavailable_reason = "" if available else "anthropic 패키지 없음"
        self.go: dict[str, Decision] = {}
        self.decided: list[str] = []
        self.on_decide = None
        self.reviews: list[dict] = []
        self.proposals: list = []
        self.proposed = 0
        self.cost_usd_today = D("0.12")

    def decide(self, ctx, timeout=60):
        self.decided.append(ctx["symbol"])
        if self.on_decide:
            self.on_decide()
        return self.go.get(ctx["symbol"], Decision(True, "거래량 동반 돌파 @everyone"))

    def review(self, day):
        self.reviews.append(day)
        return "오늘은 잘했다. " + "길다 " * 600

    def propose(self, week):
        self.proposed += 1
        return list(self.proposals)


class Capture:
    def __init__(self):
        self.msgs: list[Message] = []

    def send(self, m):
        self.msgs.append(m)

    def titles(self):
        return [m.title for m in self.msgs]

    def text(self):
        return "\n".join(m.text() for m in self.msgs)


class ScriptedPaper(PaperBroker):
    """모의 브로커 + enter 오류 주입 + check 기록."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.enter_err: dict[str, list] = {}
        self.entered: list[tuple] = []
        self.checks = 0
        self.on_error = None  # 오류를 내기 직전에 부름 (토스 쪽 상태를 바꿔 '접수됐었음'을 흉내)

    def enter(self, symbol, qty, limit, timeout_sec, date, n):
        self.entered.append((symbol, qty, limit, date, n))
        errs = self.enter_err.get(symbol)
        if errs:
            if self.on_error:
                self.on_error(symbol, qty, limit, date, n)
            raise errs.pop(0)
        return super().enter(symbol, qty, limit, timeout_sec, date, n)

    def check(self, pos, flat_by):
        self.checks += 1
        return super().check(pos, flat_by)


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.clock = Clock(et(9, 0))
        self.toss = FakeToss()
        self.toss.items = [{"symbol": "TECL", "quantity": "5"}, {"symbol": "AAPL", "quantity": "3"}]
        self.skill = FakeSkill()
        self.ai = FakeAI()
        self.cap = Capture()
        self.awake: list[bool] = []

    def make(self, *, dry_run=True, broker=None, extra=""):
        p = self.dir / "config.toml"
        p.write_text(
            '[toss]\nclient_id="a"\nclient_secret="b"\n[strategy]\nsymbol="TECL"\ncapital_usd=1000\n'
            f'[run]\nstate_dir="{(self.dir / "state").as_posix()}"\n'
            f'[daytrade]\nenabled=true\ndry_run={"true" if dry_run else "false"}\n{extra}[daytrade.ai]\nenabled=true\n',
            encoding="utf-8")
        cfg = load_config(p)
        self.cfg = cfg
        dt = cfg.daytrade
        ledger = Ledger(cfg.run.state_dir / "daytrade.json", dt.budget_usd, dt.dry_run,
                        stop_equity_pct=dt.stop_equity_pct, pause_days=dt.pause_days)
        if broker is None:
            broker = ScriptedPaper(self.toss, self.clock, self.clock.sleep) if dry_run \
                else DtBroker(self.toss, self.clock, self.clock.sleep)
        self.broker = broker
        from laoer.notify import Notifier
        eng = DayTrader(cfg, self.toss, Notifier([self.cap]), self.skill, self.ai, ledger, broker,
                        self.clock, self.clock.sleep, awake=self.awake.append)
        eng.live_whatif_on = False
        self.eng = eng
        return eng

    def at(self, t):
        self.clock.t = t
        return self.eng.tick()

    # ------------------------------------------------------------------ 하루 흐름

    def test_full_day_one_trade_target(self):
        eng = self.make()
        self.toss.prices["NVDA"] = D("100.5")
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))  # 새 세션
        wait = self.at(et(10, 0, 5))
        self.assertEqual(self.broker.entered, [("NVDA", 10, D("100.20"), DAY, 1)])
        self.assertEqual(wait, eng.dt.watch_sec)
        entry = [m for m in self.cap.msgs if "진입" in m.title][0]
        self.assertTrue(entry.title.startswith("[단타] 진입 NVDA 10주 @ $100.20 · 손절 $98.50 · 목표 $103.60"))
        self.assertIn("@​everyone", entry.text())
        self.assertNotIn("@everyone", entry.text())
        self.assertIn(True, self.awake)
        # 손절 위·목표 아래 → 감시 계속
        self.assertEqual(self.at(et(10, 0, 10)), eng.dt.watch_sec)
        # 대시보드 보유 카드용 현재가·시각이 저장 상태에 남음
        st = json.loads(eng.path.read_text(encoding="utf-8"))["paper"]
        saved = st["positions"][0]
        self.assertEqual((saved["last"], saved["last_at"]), ("100.5", et(10, 0, 10).isoformat()))
        self.assertEqual(st["position"], saved)  # 예전 코드(재시작 전 TECL 대시보드·배포 스크립트)용 단일 키
        self.toss.prices["NVDA"] = D("104")
        self.at(et(10, 30))
        self.assertIsNone(pos1(eng))
        self.assertTrue(any(t.startswith("[단타] 청산 NVDA 목표 도달 +$31.96 · 장부 $4,471.96") for t in self.cap.titles()))
        self.assertEqual(eng.ledger.equity(), D("4471.96"))  # 모의 수수료 0.1%×2 = $2.04
        self.assertEqual(self.awake[-1], False)
        # 진입 근거: 판단에 쓴 값이 거래 기록에 남고, 알림에 한 줄로
        b = eng.ledger.trades[-1]["basis"]
        self.assertEqual((b["bar"], b["stopRule"], b["target"], b["volX"]), ("09:55", "or-mid", "2R", None))
        self.assertTrue(b["tossClose"] and b["tossOrHigh"] and b["orHigh"] and b["close"])
        self.assertEqual(entry.lines[0], "근거 09:55 봉 종가 $100.00 > 레인지 고가 $99.00 (+1.01%) · 토스 $100.00 > $99.00"
                                         " · 거래량 조건 없음 · 손절 개장 15분 범위 중간 · 익절은 손절까지 거리의 2배")
        # journal: 끝난 거래가 한 줄 (R·MAE·MFE·근거), 기존 줄은 그대로
        from laoer.daytrade import journal as J
        rows = J.read(eng.journal_path)
        self.assertEqual([(r["kind"], r["symbol"], r["exit_reason"]) for r in rows], [("trade", "NVDA", "target")])
        self.assertEqual((rows[0]["entry_evidence"]["bar"], rows[0]["approved"], rows[0]["rule_violation"]), ("09:55", True, ""))
        self.assertIsNotNone(rows[0]["pnl_r"])
        self.assertIsNotNone(rows[0]["mfe_r"])
        # 장 마감 뒤 → 하루 결과 + 복기 (한 번만)
        self.at(et(16, 1))
        self.at(et(16, 10))
        days = [m for m in self.cap.msgs if "오늘 결과" in m.title]
        self.assertEqual(len(days), 1)
        self.assertEqual(days[0].title, "[단타] 오늘 결과 12/15 · 1건 · +$31.96 · 장부 $4,471.96")
        self.assertIn("AI 비용 오늘 $0.12", days[0].text())
        self.assertLess(len(days[0].text()), 1800)  # 복기는 잘린다
        self.assertEqual(len(self.ai.reviews), 1)
        journal = self.cfg.run.state_dir / "daytrade" / "journal" / f"{DAY}.md"
        self.assertTrue(journal.exists())
        self.assertIn("오늘은 잘했다", journal.read_text(encoding="utf-8"))
        # 상태 파일은 JSON
        json.loads((self.cfg.run.state_dir / "daytrade_engine.json").read_text(encoding="utf-8"))

    def test_waits_for_bar_close_plus_5s(self):
        self.make()
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        wait = self.at(et(10, 0, 2))
        self.assertEqual(self.skill.orb_calls, 0)
        self.assertAlmostEqual(wait, 3.0)
        self.at(et(10, 0, 5))
        self.assertEqual(self.skill.orb_calls, 1)

    def test_stale_hit_ignored(self):
        self.make()
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 30, 5))
        self.assertEqual(self.skill.orb_calls, 1)
        self.assertEqual(self.broker.entered, [])
        self.assertEqual(self.skill.exit_calls, [])

    def test_whatif_skips_held_and_survives_errors(self):
        self.make()
        from laoer.daytrade import journal as J
        p = self.eng.params()
        for sym, why in (("AAPL", J.HELD + " (이미 보유 중이라 진입 안 함)"), ("BAD", "risk BLOCK: x"), ("AMD", "수량 0")):
            J.append(self.eng.journal_path, J.candidate_row(date=DAY, symbol=sym, entry_time="10:00", basis=None,
                                                            reason=why, params=p, paper=self.eng.paper))
        self.assertEqual(self.eng._whatif(DAY), 1)
        self.assertEqual([s[0] for s in self.skill.whatifs], ["BAD", "AMD"])  # 보유 종목은 재현도 안 함
        self.assertEqual([r["symbol"] for r in J.read(self.eng.journal_path) if r["kind"] == "whatif"], ["AMD"])
        self.assertEqual(J.stats(J.read(self.eng.journal_path))["n"], 0)  # 실제 거래 통계엔 안 섞임

    def test_live_whatif_writes_separate_file_not_journal(self):
        self.make()
        import json
        from laoer.daytrade import journal as J
        p = self.eng.params()
        for sym, why in (("AAPL", J.HELD + " (이미 보유 중이라 진입 안 함)"), ("AMD", "거래량 미달: 0.40배 < 1.5배")):
            J.append(self.eng.journal_path, J.candidate_row(date=DAY, symbol=sym, entry_time="10:00", basis=None,
                                                            reason=why, params=p, paper=self.eng.paper))
        self.eng.state["day"] = {"date": DAY}
        self.assertEqual(self.eng.live_whatif(), 1)
        doc = json.loads(self.eng.journal_path.with_name("whatif-live.json").read_text(encoding="utf-8"))
        self.assertEqual([(r["symbol"], r["exit_reason"], r["pnl_r"]) for r in doc["rows"]], [("AMD", "open", "0.40")])  # 보유 종목 제외
        self.assertFalse([r for r in J.read(self.eng.journal_path) if r["kind"] == "whatif"])  # 학습용 journal 엔 안 들어감

    def test_blocked_symbols(self):
        self.make()
        self.skill.hits = [hit("TECL", et(10, 0)), hit("AAPL", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual(self.broker.entered, [])
        self.assertEqual(self.skill.exit_calls, [])

    def test_ai_skip_tries_next_candidate(self):
        self.make()
        self.ai.go["NVDA"] = Decision(False, "실적 발표 전날, 갭 위험")
        self.skill.hits = [hit("NVDA", et(10, 0)), hit("AMD", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual([e[0] for e in self.broker.entered], ["AMD"])
        self.assertIn("[단타] AI 거름 NVDA · 실적 발표 전날, 갭 위험", self.cap.titles())

    def test_toss_confirms_breakout_ignoring_extended_hours(self):
        self.make()  # 모의도 토스로 확인한다. 프리마켓 고가 150 이 레인지에 섞이면 돌파 아님이 된다
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertIn(("candles", "NVDA", et(9, 30)), self.toss.calls)
        self.assertEqual([e[0] for e in self.broker.entered], ["NVDA"])
        self.assertEqual(self.eng.state["day"]["skipped"], [])

    def _toss_skip(self, candles):
        self.make()
        self.toss.candles = candles
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual(self.broker.entered, [])
        self.assertEqual(self.ai.decided, [])  # AI 까지 안 간다
        self.assertFalse(any("NVDA" in t for t in self.cap.titles()))  # 건너뜀마다 알림 안 함
        from laoer.daytrade import journal as J
        rows = J.read(self.eng.journal_path)  # 탈락 후보도 사유와 함께 journal 에
        self.assertEqual([(r["kind"], r["symbol"], r["approved"], r["entry_time"]) for r in rows],
                         [("candidate", "NVDA", False, "09:55")])
        self.assertEqual(rows[0]["reject_reason"], self.eng.state["day"]["skipped"][0]["reason"])
        # 장 마감 뒤: 건너뛴 후보를 '샀다면' 한 줄 더 (후보 줄은 그대로, 두 번 돌아도 한 번만)
        self.at(et(16, 1))
        self.eng._whatif(DAY)
        rows = J.read(self.eng.journal_path)
        self.assertEqual([r["kind"] for r in rows], ["candidate", "whatif"])
        self.assertEqual(self.skill.whatifs, [("NVDA", DAY, "09:55", "or-mid", 2.0, self.eng.dt.entry_slip_pct)])
        w = rows[1]
        self.assertEqual((w["symbol"], w["entry_time"], w["exit_reason"], w["pnl_r"], w["approved"], w["reject_reason"]),
                         ("NVDA", "09:55", "target", "2.00", False, rows[0]["reject_reason"]))
        self.assertEqual(rows[0]["entry_evidence"]["pctOver"], "1.01")
        return self.eng.state["day"]["skipped"][0]["reason"]

    def test_toss_close_not_above_range_high_skips(self):
        self.assertTrue(self._toss_skip(day_candles(or_high="100")).startswith("토스 돌파 아님"))

    def test_toss_yahoo_mismatch_skips(self):
        self.assertTrue(self._toss_skip(day_candles(close="100.6")).startswith("토스·야후 가격 차이"))

    def test_toss_missing_minutes_still_confirm(self):
        self.make()  # 거래 없는 분은 봉이 없다: 있는 봉의 고가·마지막 종가로 본다
        self.toss.candles = day_candles(missing={et(9, 30), et(9, 44), et(9, 59)})
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual([e[0] for e in self.broker.entered], ["NVDA"])

    def test_toss_afternoon_breakout_confirms(self):
        self.make()  # 13:00 봉은 토스 2페이지가 필요하다 (페이지 넘김은 test_toss)
        self.skill.hits = [hit("NVDA", et(13, 0))]
        self.at(et(9, 30))
        self.at(et(13, 0, 5))
        self.assertEqual([e[0] for e in self.broker.entered], ["NVDA"])

    def test_toss_empty_window_skips(self):
        empty = {et(9, 55) + timedelta(minutes=i) for i in range(5)}
        self.assertEqual(self._toss_skip(day_candles(missing=empty)), "토스 1분봉 빠짐")

    def test_toss_error_skips(self):
        self.assertIn("down", self._toss_skip(TossError(503, "x", "down")))

    def _news_skip(self, news):
        self.make()
        self.skill.news_items["NVDA"] = news
        self.skill.hits = [hit("NVDA", et(10, 0)), hit("AMD", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual([e[0] for e in self.broker.entered], ["AMD"])  # 다음 후보는 그대로
        self.assertNotIn("NVDA", self.ai.decided)
        from laoer.daytrade import journal as J
        rows = [r for r in J.read(self.eng.journal_path) if r["kind"] == "candidate"]
        reason = self.eng.state["day"]["skipped"][0]["reason"]
        self.assertEqual([(r["symbol"], r["reject_reason"]) for r in rows], [("NVDA", reason)])
        nvda = [it for it in self.eng.state["day"]["watch"]["items"] if it["symbol"] == "NVDA"]
        return reason, nvda[0].get("news")

    def test_news_earnings_tag_skips(self):
        reason, tag = self._news_skip([{"title": "Nvidia beats", "tags": ["analyst"]},
                                       {"title": "Nvidia earnings tonight", "tags": ["earnings", "macro"]}])
        self.assertEqual((reason, tag), ("뉴스 실적 꼬리표 (earnings: Nvidia earnings tonight)", "earnings"))
        from laoer.daytrade.journal import public_text
        self.assertEqual(public_text(reason), "뉴스 실적 꼬리표")  # 공개본엔 제목 없이

    def test_news_halt_tag_skips(self):
        self.assertEqual(self._news_skip([{"title": "NVDA halted", "tags": ["halt"]}])[1], "halt")

    def test_news_failure_skips(self):
        reason, tag = self._news_skip(SkillError("news: 시간 초과 (8s)"))
        self.assertEqual((reason, tag), ("뉴스 확인 실패 (news: 시간 초과 (8s))", "fail"))

    def test_news_pass_clears_old_tag(self):
        self.make()
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.eng.state["day"]["news"] = {"NVDA": "fail"}  # 앞 봉에서 확인 실패
        self.at(et(10, 0, 5))
        self.assertEqual([e[0] for e in self.broker.entered], ["NVDA"])
        self.assertNotIn("NVDA", self.eng.state["day"]["news"])

    def _recheck_skip(self, during_ai):
        """AI 판단 중에 바뀐 것을 주문 직전에 다시 본다: 사지 않고 journal 에 사유."""
        self.make()
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.ai.on_decide = during_ai
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual(self.broker.entered, [])
        rows = J.read(self.eng.journal_path)
        self.assertEqual([r["symbol"] for r in rows], ["NVDA"])
        return self.eng.state["day"]["skipped"][-1]["reason"]

    def test_recheck_price_below_stop(self):
        why = self._recheck_skip(lambda: self.toss.prices.update(NVDA=D("98.4")))  # 손절 98.50
        self.assertTrue(why.startswith("주문 직전 재확인: 현재가 98.4 ≤ 손절"), why)

    def test_recheck_breakout_lost(self):
        why = self._recheck_skip(lambda: self.toss.prices.update(NVDA=D("98.9")))  # 레인지 고가 99
        self.assertTrue(why.startswith("주문 직전 재확인: 돌파 깨짐"), why)

    def test_recheck_no_price(self):
        def gone():
            self.toss.default_price = None
        self.assertEqual(self._recheck_skip(gone), "주문 직전 재확인: 토스 현재가 조회 실패")

    def test_recheck_reruns_risk(self):
        why = self._recheck_skip(lambda: self.skill.risk.update(NVDA=(False, ["cash buffer"])))
        self.assertEqual(why, "주문 직전 재확인: risk BLOCK: cash buffer")

    def test_recheck_ledger_stopped_during_ai(self):
        def stop():
            self.eng.state["day"]["entry_blocked"] = True
        self.assertEqual(self._recheck_skip(stop), "주문 직전 재확인: 진입 멈춤 (손실 한도 또는 정리 안 된 주문)")

    def test_timemachine_failure_skips(self):
        self.make()
        self.skill.timemachine = lambda plan: (_ for _ in ()).throw(SkillError("Yahoo 429"))
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual(self.broker.entered, [])
        self.assertEqual(self.ai.decided, [])
        self.assertEqual(self.eng.state["day"]["skipped"][-1]["reason"], "timemachine 실패: Yahoo 429")

    def test_risk_block_tries_next_candidate(self):
        self.make()
        self.skill.risk["NVDA"] = (False, ["duplicate"])
        self.skill.hits = [hit("NVDA", et(10, 0)), hit("AMD", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual([e[0] for e in self.broker.entered], ["AMD"])
        self.assertEqual(self.ai.decided, ["AMD"])  # 막힌 후보는 AI 까지 안 감

    def test_entry_plan_uses_limit_and_half_limit(self):
        eng = self.make()
        eng.ledger.mode = "half"
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        plan, cash, limits = self.skill.sizes[0]
        self.assertEqual(plan.entry, D("100.20"))
        self.assertEqual(cash, D("4440"))
        self.assertEqual(limits.max_loss_per_trade, D("25"))

    def test_rejected_symbol_tries_next(self):
        self.make()
        self.broker.enter_err["NVDA"] = [TossError(400, "unsupported", "미지원 종목")]
        self.skill.hits = [hit("NVDA", et(10, 0)), hit("AMD", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual([e[0] for e in self.broker.entered], ["NVDA", "AMD"])
        self.assertEqual(pos1(self.eng).symbol, "AMD")
        self.assertEqual(self.broker.entered[1][4], 1)  # 거절된 건 거래 수로 안 셈

    def test_network_error_retries_same_order_id(self):
        self.make()
        self.broker.enter_err["NVDA"] = [TossError(503, "x", "down"), TossError(0, "net", "timeout")]
        self.skill.hits = [hit("NVDA", et(10, 0)), hit("AMD", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual(self.broker.entered, [("NVDA", 10, D("100.20"), DAY, 1)] * 3 + [("AMD", 10, D("100.20"), DAY, 2)])
        # 동시 보유 제한 없음: 같은 봉의 다음 후보도 들어간다 (거래 번호는 2)
        self.assertEqual([p.symbol for p in self.eng.positions], ["NVDA", "AMD"])

    def test_late_wakeup_skips_old_bar(self):
        self.make()
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        wait = self.at(et(10, 4))  # 10:00 봉이 닫히고 4분 뒤
        self.assertEqual(self.skill.orb_calls, 0)
        self.assertEqual(self.broker.entered, [])
        self.assertAlmostEqual(wait, 65.0)  # 10:05:05 봉을 기다림
        self.skill.hits = [hit("NVDA", et(10, 5))]
        self.at(et(10, 5, 5))
        self.assertEqual(self.skill.orb_calls, 1)
        self.assertEqual([e[0] for e in self.broker.entered], ["NVDA"])

    def test_slow_candidate_chain_stops_after_2_minutes(self):
        self.make()
        for s in ("NVDA", "AMD", "MSFT", "META"):
            self.ai.go[s] = Decision(False, "아님")
        self.ai.on_decide = lambda: self.clock.sleep(50)
        self.skill.hits = [hit(s, et(10, 0)) for s in ("NVDA", "AMD", "MSFT", "META")]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual(self.ai.decided, ["NVDA", "AMD", "MSFT"])  # 5s, 55s, 105s 에 시작 / 155s 에 멈춤

    def test_candidate_chain_stops_at_entry_end(self):
        self.make()
        for s in ("NVDA", "AMD"):
            self.ai.go[s] = Decision(False, "아님")
        # 5분 격자에선 2분 한도가 먼저 걸리므로, entry_end 만 걸리게 봉 끝을 15:29 로 직접 준다
        self.ai.on_decide = lambda: self.clock.sleep(60)
        self.skill.hits = [hit("NVDA", et(15, 29)), hit("AMD", et(15, 29))]
        self.at(et(9, 30))
        self.clock.t = et(15, 29, 10)
        self.eng._scan_bar(self.eng_window(), et(15, 29))
        self.assertEqual(self.ai.decided, ["NVDA"])  # 다음 후보 땐 15:30:10 (2분 한도 전, 진입 마감 뒤)

    def eng_window(self):
        from laoer.daytrade.schedule import window
        return window(self.eng._sessions()[1])

    # ------------------------------------------------------------------ 접수 여부 모르는 매수

    def test_ambiguous_entry_then_filled_is_adopted(self):
        self.make()
        self.toss.prices["NVDA"] = D("100.5")
        self.broker.enter_err["NVDA"] = [TossError(503, "x", "down")] * 3
        self.broker.on_error = lambda *a: self.toss.holdings.update(NVDA=Holding(10, "100.2"))
        self.skill.hits = [hit("NVDA", et(10, 0)), hit("AMD", et(10, 0))]
        self.at(et(9, 30))
        self.assertEqual(self.at(et(10, 0, 5)), self.eng.dt.watch_sec)
        self.assertEqual(len(self.broker.entered), 3)
        self.assertNotIn("AMD", [e[0] for e in self.broker.entered])
        pos = pos1(self.eng)
        self.assertEqual((pos.symbol, pos.qty, pos.stop, pos.target), ("NVDA", 10, D("98.5"), D("103.60")))
        self.assertTrue(any("보유 10주 확인" in t for t in self.cap.titles()))
        before = self.broker.checks
        self.at(et(10, 0, 10))
        self.assertEqual(self.broker.checks, before + 1)

    def test_ambiguous_entry_found_in_open_orders(self):
        self.make()
        self.toss.prices["NVDA"] = D("100.5")
        self.broker.enter_err["NVDA"] = [TossError(0, "net", "timeout")] * 3

        def accepted(symbol, qty, limit, date, n):
            from laoer.daytrade.broker import client_id
            if "pending" not in self.toss.orders:
                self.toss.orders["pending"] = {"symbol": symbol, "side": "BUY", "qty": qty, "price": limit,
                                               "status": "PARTIAL_FILLED", "filled": 3, "avg": limit,
                                               "cid": client_id(date, symbol, n, "buy")}
        self.broker.on_error = accepted
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual(pos1(self.eng).qty, 3)
        self.assertEqual(pos1(self.eng).entry_order_id, "pending")
        self.assertIn(("cancel", "pending"), self.toss.calls)

    def test_slow_scan_does_not_skip_next_bar(self):
        self.make()
        self.ai.go["NVDA"] = Decision(False, "아님")
        self.ai.on_decide = lambda: self.clock.sleep(150)
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        wait = self.at(et(10, 0, 5))
        self.assertAlmostEqual(wait, 150.0)  # 시계를 다시 읽음: 10:02:35 → 10:05:05
        self.ai.on_decide = None
        self.skill.hits = [hit("AMD", et(10, 5))]
        self.at(self.clock.t + timedelta(seconds=wait))  # 루프가 자고 깬 시각
        self.assertEqual(self.skill.orb_calls, 2)
        self.assertEqual([e[0] for e in self.broker.entered], ["AMD"])

    def test_slow_ai_go_past_candidate_limit_does_not_buy(self):
        self.make()
        self.ai.go["NVDA"] = Decision(True, "좋음")
        self.ai.on_decide = lambda: self.clock.sleep(130)  # 10:00:05 + 130초 > 봉 끝 + 120초
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual(self.broker.entered, [])

    def _accept_partial(self, symbol, qty, limit, date, n):
        if "pending" not in self.toss.orders:
            self.toss.orders["pending"] = {"symbol": symbol, "side": "BUY", "qty": qty, "price": limit,
                                           "status": "PARTIAL_FILLED", "filled": 4, "avg": limit, "cid": "dt-hidden"}
            self.toss.holdings[symbol] = Holding(4, limit)

    def test_ambiguous_entry_no_cid_matches_open_buy(self):
        self.make()
        self.toss.prices["NVDA"] = D("100.5")
        self.toss.rows_have_cid = False
        self.broker.enter_err["NVDA"] = [TossError(503, "x", "down")] * 3
        self.broker.on_error = self._accept_partial
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual(pos1(self.eng).entry_order_id, "pending")  # 보유 증가분이 아니라 주문으로 따라감
        self.assertEqual(pos1(self.eng).qty, 4)
        self.assertIn(("cancel", "pending"), self.toss.calls)  # 남은 매수는 취소
        self.assertFalse(self.eng.state["day"].get("entry_blocked"))

    def test_ambiguous_entry_open_orders_down_adopts_and_blocks(self):
        self.make()
        self.toss.prices["NVDA"] = D("100.5")
        self.toss.open_orders_fail = True
        self.broker.enter_err["NVDA"] = [TossError(503, "x", "down")] * 3
        self.broker.on_error = self._accept_partial
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual(pos1(self.eng).qty, 4)
        self.assertTrue(self.eng.state["day"]["entry_blocked"])
        self.assertIn("매수 주문이 아직 남아 있을 수 있음, 토스 앱 확인", self.cap.text())
        self.assertIn("진입 중단", self.eng.status().text())

    def test_4xx_on_retry_is_ambiguous_no_next_candidate(self):
        self.make()
        self.broker.enter_err["NVDA"] = [TossError(503, "x", "down"), TossError(400, "dup", "invalid")]
        self.skill.hits = [hit("NVDA", et(10, 0)), hit("AMD", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual([e[0] for e in self.broker.entered], ["NVDA", "NVDA"])
        self.assertIsNone(pos1(self.eng))

    def test_unconfirmable_entry_alerts_and_blocks_session(self):
        self.make()
        self.broker.enter_err["NVDA"] = [TossError(503, "x", "down")] * 3
        self.skill.hits = [hit("NVDA", et(10, 0)), hit("AMD", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertIn("[단타] 매수 주문 확인 불가 NVDA: 토스 앱 확인", self.cap.titles())
        self.assertEqual(len(self.eng.state["day"]["entries"]), 1)
        self.skill.hits = [hit("AMD", et(10, 5))]
        self.at(et(10, 5, 5))
        self.assertEqual(self.skill.orb_calls, 1)
        self.assertNotIn("AMD", [e[0] for e in self.broker.entered])

    def test_arm_target_network_error_retries_then_stop_flattens(self):
        self.make(dry_run=False)
        self.toss.prices["NVDA"] = D("100.5")
        self.toss.holdings["NVDA"] = Holding(10, "100.2")
        self.toss.fail_next_sell = True
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        tps = [c for c in self.toss.placed() if c[2] == "SELL" and c[3] == "LIMIT"]
        self.assertEqual(len(tps), 2)
        self.assertEqual(tps[0][6], tps[1][6])  # 같은 -tp ID 로 재시도
        tp_oid = pos1(self.eng).target_order_id
        self.assertEqual(self.toss.orders[tp_oid]["cid"], tps[0][6])
        self.assertEqual(len([o for o in self.toss.orders.values() if o["side"] == "SELL"]), 1)
        self.toss.prices["NVDA"] = D("98")
        self.at(et(10, 1))
        self.assertIn(("cancel", tp_oid), self.toss.calls)
        self.assertEqual(len([c for c in self.toss.placed() if c[3] == "MARKET"]), 1)
        self.assertIsNone(pos1(self.eng))

    def test_arm_target_unconfirmed_found_in_open_orders(self):
        self.make(dry_run=False)
        self.toss.prices["NVDA"] = D("100.5")

        class Flaky(DtBroker):
            def arm_target(s, pos):
                super().arm_target(pos)
                raise TossError(503, "x", "down")

        self.eng.broker = Flaky(self.toss, self.clock, self.clock.sleep)
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        sells = [oid for oid, o in self.toss.orders.items() if o["side"] == "SELL"]
        self.assertEqual(len(sells), 1)
        self.assertEqual(pos1(self.eng).target_order_id, sells[0])

    def test_week_notes_are_cleaned(self):
        from laoer.daytrade.messages import week_msg
        m = week_msg(["[단타] 주간 조정 미적용: 메뉴 밖 제안 stop=@everyone " + "x" * 500])
        self.assertNotIn("@everyone", m.text())
        self.assertLessEqual(len(m.lines[0]), 300)

    def test_no_entry_after_entry_end(self):
        self.make()
        self.skill.hits = [hit("NVDA", et(15, 30))]
        self.at(et(9, 30))
        self.at(et(15, 30, 5))
        self.assertEqual(self.skill.orb_calls, 0)
        self.assertEqual(self.broker.entered, [])

    def test_three_trades_then_stops(self):
        eng = self.make()
        self.at(et(9, 30))
        for i, (sym, m) in enumerate([("NVDA", 0), ("AMD", 10), ("MSFT", 20), ("META", 30)]):
            self.toss.prices[sym] = D("100.5")
            self.skill.hits = [hit(sym, et(10, m))]
            self.at(et(10, m, 5))
            if pos1(eng):
                self.toss.prices[sym] = D("110")
                self.at(et(10, m + 1))
                self.assertIsNone(pos1(eng))
        self.assertEqual([e[0] for e in self.broker.entered], ["NVDA", "AMD", "MSFT"])
        self.assertEqual([e[4] for e in self.broker.entered], [1, 2, 3])
        self.assertEqual(self.skill.orb_calls, 4)  # 3건 뒤에도 스캔은 돌려 후보를 사유와 함께 남긴다
        rows = J.read(eng.journal_path)
        self.assertTrue(any(r["symbol"] == "META" and r["reject_reason"].startswith("하루 진입 수 한도")
                            and r["entry_evidence"] for r in rows))
        self.assertEqual(self.eng.state["day"]["watch"]["note"], "max_trades")

    def test_three_trades_skill_block_still_applies(self):
        self.make()
        self.at(et(9, 30))
        self.eng.state["day"]["entries"] = [{"symbol": "X", "qty": 1, "max_loss": "1", "stop": "1",
                                             "date": DAY, "at": "", "status": "unfilled"}] * 2
        self.skill.risk["NVDA"] = (False, ["max daily loss"])
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(10, 0, 5))
        self.assertEqual(self.broker.entered, [])

    def test_yahoo_down_keeps_stop_watch(self):
        eng = self.make()
        self.toss.prices["NVDA"] = D("100.5")
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertIsNotNone(pos1(eng))
        self.skill.hits = SkillError("scan: HTTP 429")
        before = self.broker.checks
        for s in (10, 15, 20):
            self.assertEqual(self.at(et(10, 5, s)), eng.dt.watch_sec)
        self.assertEqual(self.broker.checks, before + 3)
        self.toss.prices["NVDA"] = D("98")
        self.at(et(10, 6))
        self.assertTrue(any("청산 NVDA 손절" in t for t in self.cap.titles()))

    def test_yahoo_down_while_flat_alerts_once(self):
        self.make()
        self.skill.hits = SkillError("scan: HTTP 429")
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.at(et(10, 5, 5))
        self.assertEqual(self.skill.orb_calls, 2)
        errs = [m for m in self.cap.msgs if m.title == "[단타] 오류"]
        self.assertEqual(len(errs), 1)
        self.assertIn("429", errs[0].text())

    # ------------------------------------------------------------------ 재시작

    def _enter_nvda(self):
        self.toss.prices["NVDA"] = D("100.5")
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertIsNotNone(pos1(self.eng))

    def test_restart_mid_session_resumes_watch(self):
        self.make()
        self._enter_nvda()
        eng = self.make()  # 재시작: 같은 파일에서 다시 읽음
        self.assertEqual(pos1(eng).symbol, "NVDA")
        self.assertEqual(pos1(eng).stop, D("98.50"))
        self.clock.t = et(11, 0)
        eng.reconcile()
        self.assertTrue(any("감시 재개" in m.text() for m in self.cap.msgs))
        self.assertEqual(self.at(et(11, 0, 5)), eng.dt.watch_sec)
        self.assertEqual(self.broker.checks, 1)
        self.assertIsNotNone(pos1(eng))

    def test_restart_after_flat_time_sells(self):
        self.make()
        self._enter_nvda()
        eng = self.make()
        self.clock.t = et(15, 57)
        self.toss.prices["NVDA"] = D("101")
        eng.reconcile()
        self.at(et(15, 57, 1))
        self.assertIsNone(pos1(eng))
        self.assertTrue(any(t.startswith("[단타] 청산 NVDA 장 마감 전 청산 +$5.99") for t in self.cap.titles()))
        self.assertEqual(eng.ledger.trades[-1]["reason"], "flat")

    def test_restart_after_flat_time_sells_live(self):
        self.make(dry_run=False)
        self._enter_nvda()
        self.toss.holdings["NVDA"] = Holding(10, "100.2")
        eng = self.make(dry_run=False)
        self.clock.t = et(15, 57)
        eng.reconcile()
        self.at(et(15, 57, 1))
        sells = [c for c in self.toss.placed() if c[2] == "SELL" and c[3] == "MARKET"]
        self.assertEqual(len(sells), 1)
        self.assertEqual(sells[0][4], 10)
        self.assertTrue(sells[0][6].startswith("dt-"))
        self.assertIsNone(pos1(eng))

    def test_restart_mismatch_only_warns(self):
        self.make(dry_run=False)
        self._enter_nvda()
        self.toss.holdings["NVDA"] = Holding(4, "100.2")  # 상태는 10주
        eng = self.make(dry_run=False)
        n_calls = len(self.toss.placed())
        self.clock.t = et(11, 0)
        eng.reconcile()
        self.assertTrue(any("불일치" in m.text() and m.level == "warn" for m in self.cap.msgs))
        tp = [oid for oid, o in self.toss.orders.items() if o["side"] == "SELL"][0]
        self.assertIn(f"목표 지정가 매도 주문 {tp}", self.cap.text())  # 남은 -tp 주문을 이름으로 알림
        self.at(et(11, 0, 5))
        self.at(et(15, 57))
        self.assertEqual(len(self.toss.placed()), n_calls)  # 사지도 팔지도 않음
        self.assertFalse(any(c[0] == "cancel" for c in self.toss.calls))
        self.assertIsNone(pos1(eng))

    # ------------------------------------------------------------------ 정지·AI·주간

    def test_paused_no_entries_but_review_runs(self):
        eng = self.make()
        eng.ledger.mode, eng.ledger.paused_until = "paused", "2026-12-14"
        eng.ledger.save()
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual(self.skill.orb_calls, 0)
        self.assertEqual(self.broker.entered, [])
        self.at(et(16, 1))
        self.assertEqual(len(self.ai.reviews), 1)
        day = [m for m in self.cap.msgs if "오늘 결과" in m.title][0]
        self.assertIn("정지 중", day.text())

    def test_resume_counts_rested_sessions(self):
        eng = self.make()
        eng.ledger.mode, eng.ledger.paused_until = "paused", "2026-12-08"
        eng.ledger.save()
        eng.state["sessions_seen"] = ["2026-12-09", "2026-12-10", "2026-12-11", "2026-12-12"]
        self.at(et(9, 30))  # 12/14 (calendar prev) 포함 5 거래일 쉼 → 재개
        self.assertEqual(eng.ledger.mode, "half")
        self.assertTrue(any("재개" in t for t in self.cap.titles()))

    def test_reserve_tecl_off_uses_full_buying_power(self):
        st = self.dir / "state"
        st.mkdir(parents=True)
        (st / "state.json").write_text(json.dumps({"cycle": {"id": 1, "seed": "1000", "unit": "50"}}), encoding="utf-8")
        self.toss.bp = D("3000")
        self.assertEqual(self.make(dry_run=False).cash(), D("2000"))
        self.assertEqual(self.make(dry_run=False, extra="reserve_tecl=false\n").cash(), D("3000"))

    def test_tecl_skip_if_open_orders_unaffected(self):
        st = self.dir / "state"
        st.mkdir(parents=True)
        (st / "state.json").write_text(json.dumps({"cycle": {"id": 1, "seed": "1000", "unit": "50"}}), encoding="utf-8")
        tecl_before = (st / "state.json").read_text(encoding="utf-8")
        self.toss.holdings["TECL"] = Holding(5, "100")       # TECL 잔여 예산 1000 - 500 = 500
        self.toss.orders["manual"] = {"symbol": "TECL", "side": "BUY", "qty": 2, "price": D("100"),
                                      "status": "PENDING", "filled": 0, "avg": None, "cid": "lab-x"}
        self.toss.bp = D("3000")
        eng = self.make(dry_run=False)
        self.toss.prices["NVDA"] = D("100.5")
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual(self.skill.sizes[0][1], D("2700"))  # 3000 - (500 - 걸린 TECL 매수 200)
        self.assertEqual(pos1(eng).symbol, "NVDA")
        self.assertEqual(len(self.toss.open_orders("NVDA")), 1)  # 단타 목표 주문
        self.assertEqual([o["clientOrderId"] for o in self.toss.open_orders("TECL")], ["lab-x"])
        for c in self.toss.placed():
            self.assertTrue(c[6].startswith("dt-"))
            self.assertNotEqual(c[1], "TECL")
        self.assertEqual((st / "state.json").read_text(encoding="utf-8"), tecl_before)

    def test_live_entry_asks_gate_and_gate_failure_does_not_block(self):
        for boom in (False, True):
            with self.subTest(boom=boom):
                if boom:
                    self.setUp()
                asked = []

                class Gate:
                    def review(s, date, sym, facts):
                        asked.append(sym)
                        if boom:
                            raise ValueError("깨짐")

                eng = self.make(dry_run=False)
                eng.gate = Gate()
                self.toss.prices["NVDA"] = D("100.5")
                self.skill.hits = [hit("NVDA", et(10, 0))]
                self.at(et(9, 30))
                self.at(et(10, 0, 5))
                self.assertEqual(asked, ["NVDA"])
                self.assertEqual(pos1(eng).symbol, "NVDA")

    def test_ai_unavailable_runs_rules_only(self):
        self.ai = FakeAI(available=False)
        self.make()
        self.eng.announce_start()
        self.assertIn("AI 꺼짐 (anthropic 패키지 없음)", self.cap.text())
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual(self.ai.decided, [])
        self.assertEqual([e[0] for e in self.broker.entered], ["NVDA"])
        self.at(et(16, 1))
        self.assertEqual(self.ai.reviews, [])

    def test_ai_turns_off_mid_run_alerts_once(self):
        self.make()
        self.at(et(9, 30))
        self.ai.available, self.ai.unavailable_reason = False, "인증 실패 (401)"
        self.at(et(9, 40))
        self.at(et(9, 45))
        self.assertEqual(sum("AI 꺼짐" in m.text() for m in self.cap.msgs), 1)

    def test_weekly_tuning_once_on_saturday_kst(self):
        self.make()
        self.ai.proposals = [Change("target", "2.5R", "더 크게")]
        self.clock.t = datetime(2026, 12, 19, 1, 0, tzinfo=UTC)  # 토 10:00 KST
        self.eng.tick()
        self.clock.t += timedelta(hours=3)
        self.eng.tick()
        self.assertEqual(self.cap.titles().count("[단타] 주간 규칙 제안"), 1)  # 한 주에 한 번, 제안만
        self.assertEqual(self.ai.proposed, 0)
        self.assertEqual(self.eng.state["last_week"], "2026-W51")

    # ------------------------------------------------------------------ 실거래 진입 주문 확인 실패

    def test_broker_error_adopts_filled_entry(self):
        self.toss.fill_buys = False
        eng = self.make(dry_run=False)

        class Boom(DtBroker):
            def enter(s, symbol, qty, limit, timeout_sec, date, n):
                oid = s.toss.place_order(symbol=symbol, side="BUY", tif="DAY", qty=qty, price=limit,
                                         client_order_id="dt-x-buy")
                s.toss.fill(oid, 4, limit)
                raise BrokerError("취소 미확인", order_id=oid)

        eng.broker = Boom(self.toss, self.clock, self.clock.sleep)
        self.toss.prices["NVDA"] = D("100.5")
        self.skill.hits = [hit("NVDA", et(10, 0)), hit("AMD", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual(pos1(eng).qty, 4)  # 체결분만 바로 감시
        self.assertIsNone(pos1(eng).target_order_id)
        self.assertEqual(pos1(eng).stop, D("98.50"))
        self.at(et(10, 0, 10))  # 아직 열려 있음 → 취소 시도
        self.assertIn(("cancel", "oid-1"), self.toss.calls)
        self.at(et(10, 0, 15))  # 닫힘 확인 → 목표 주문
        self.assertIsNotNone(pos1(eng).target_order_id)
        tp = [c for c in self.toss.placed() if c[2] == "SELL"]
        self.assertEqual(tp[0][4], 4)
        self.assertNotIn("AMD", [c[1] for c in self.toss.placed()])


class SellAllAndBrokerStopTest(unittest.TestCase):
    setUp, make, at, _enter_nvda = EngineTest.setUp, EngineTest.make, EngineTest.at, EngineTest._enter_nvda

    def _live(self):
        self.oco = None

        def place_oco(**kw):
            self.toss.calls.append(("oco", kw["symbol"], kw["qty"]))
            leg = lambda: {"status": "WATCHING", "triggeredOrderId": None}
            self.oco = {"status": "WATCHING", "first": leg(), "second": leg()}
            return "c-1"

        def get_conditional(cid):
            if self.oco is None:
                raise TossError(404, "not-found", "")
            return self.oco

        def cancel_conditional(cid):
            self.toss.calls.append(("oco-cancel", cid))
            self.oco = None

        self.toss.place_oco, self.toss.get_conditional, self.toss.cancel_conditional = place_oco, get_conditional, cancel_conditional
        eng = self.make(dry_run=False)
        self._enter_nvda()
        self.assertEqual(pos1(eng).oco_id, "c-1")
        self.assertFalse([c for c in self.toss.placed() if c[2] == "SELL"])
        self.toss.holdings["NVDA"] = Holding(pos1(eng).qty, "100.2")
        self.toss.holdings["TECL"] = Holding(205, "190")
        self.toss.prices["NVDA"] = D("101")
        return eng

    def test_sell_all_sells_only_daytrade_qty_and_cancels_oco(self):
        eng = self._live()
        qty = pos1(eng).qty
        self.clock.t = et(11, 0)
        before = len(self.toss.calls)
        self.assertEqual(eng.sell_all(), [])
        acts = [c for c in self.toss.calls[before:] if c[0] in ("place", "cancel", "oco", "oco-cancel")]
        self.assertEqual([c[0] for c in acts], ["oco-cancel", "place"])
        self.assertEqual(acts[1][1:5], ("NVDA", "SELL", "MARKET", qty))
        self.assertEqual(eng.positions, [])
        self.assertTrue(eng.state["day"]["entry_blocked"])

    def test_sell_all_outside_regular_hours_touches_nothing(self):
        eng = self._live()
        self.clock.t = et(17, 0)
        before = len(self.toss.calls)
        self.assertIn("정규장이 아니라", " ".join(eng.sell_all()))
        self.assertFalse([c for c in self.toss.calls[before:] if c[0] in ("place", "cancel", "oco-cancel")])
        self.assertEqual(pos1(eng).oco_id, "c-1")

    def test_sell_all_never_sells_tecl_even_if_in_state(self):
        eng = self._live()
        pos1(eng).symbol = "TECL"
        eng.save()
        self.toss.holdings["TECL"] = Holding(pos1(eng).qty, "190")
        self.clock.t = et(11, 0)
        self.assertIn("TECL", " ".join(eng.sell_all()))
        self.assertFalse([c for c in self.toss.placed() if c[2] == "SELL"])

    def test_paper_sell_all_sends_nothing(self):
        eng = self.make()
        self._enter_nvda()
        self.clock.t = et(11, 0)
        self.assertEqual(eng.sell_all(), [])
        self.assertEqual(eng.positions, [])
        self.assertEqual(self.toss.placed(), [])

    def test_stop_fired_while_bot_was_off_is_closed_not_orphaned(self):
        eng = self._live()
        qty = pos1(eng).qty
        self.toss.orders["srv"] = {"symbol": "NVDA", "side": "SELL", "qty": qty, "price": D("96.53"), "status": "PENDING",
                                   "filled": 0, "avg": None, "cid": None}
        self.toss.fill("srv", qty, "98.4")
        self.oco = {"status": "COMPLETED", "first": {"status": "CANCELED"},
                    "second": {"status": "COMPLETED", "triggeredOrderId": "srv"}}
        del self.toss.holdings["NVDA"]
        eng = self.make(dry_run=False)
        self.clock.t = et(11, 0)
        eng.reconcile()
        self.assertFalse(eng.state["orphans"])
        self.at(et(11, 0, 5))
        self.assertIsNone(pos1(eng))
        self.assertFalse([c for c in self.toss.placed() if c[2] == "SELL"])
        self.assertTrue(any("손절" in m.text() for m in self.cap.msgs))


class Killed(BaseException):
    """프로세스 강제 종료 흉내 (_stage 의 except Exception 을 빠져나간다)."""


class FinalFixTest(unittest.TestCase):
    setUp, make, at, _enter_nvda = EngineTest.setUp, EngineTest.make, EngineTest.at, EngineTest._enter_nvda

    # ------------------------------------------------------------------ #2 진입 대기 중 종료
    def _kill_during_wait(self, fill_now):
        self.toss.fill_buys = fill_now
        eng = self.make(dry_run=False)

        class Killer(DtBroker):
            def enter(s, symbol, qty, limit, timeout_sec, date, n):
                from laoer.daytrade.broker import client_id
                s.toss.place_order(symbol=symbol, side="BUY", tif="DAY", qty=qty, price=limit,
                                   client_order_id=client_id(date, symbol, n, "buy"))
                raise Killed()

        eng.broker = Killer(self.toss, self.clock, self.clock.sleep)
        self.toss.prices["NVDA"] = D("100.5")
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        with self.assertRaises(Killed):
            self.at(et(10, 0, 5))
        st = json.loads((self.cfg.run.state_dir / "daytrade_engine.json").read_text(encoding="utf-8"))["live"]
        pe = st["pending_entry"]
        self.assertEqual((pe["symbol"], pe["n"], pe["qty"], pe["limit"], pe["before"]), ("NVDA", 1, 10, "100.20", 0))
        self.assertEqual((D(pe["stop"]), D(pe["target"])), (D("98.5"), D("103.60")))
        self.assertTrue(pe["cid"].startswith("dt-20261215-NVDA-1-buy"))
        return [oid for oid, o in self.toss.orders.items() if o["side"] == "BUY"][0]

    def test_kill_during_entry_wait_then_restart_adopts_open_order(self):
        oid = self._kill_during_wait(fill_now=False)
        self.toss.fill(oid, 4, D("100.2"))  # 멈춘 동안 4주 체결, 주문은 열린 채
        self.toss.holdings["NVDA"] = Holding(4, "100.2")
        self.clock.t = et(10, 1)
        eng = self.make(dry_run=False)
        eng.reconcile()
        self.assertEqual((pos1(eng).symbol, pos1(eng).qty, pos1(eng).stop), ("NVDA", 4, D("98.50")))
        self.assertIn(("cancel", oid), self.toss.calls)
        self.assertIsNone(eng.state["pending_entry"])
        self.assertTrue(any("진입 주문 결과를 모름" in t for t in self.cap.titles()))
        self.assertEqual(len(eng.state["day"]["entries"]), 1)  # 같은 n(같은 주문 ID) 재사용 방지
        self.at(et(10, 1, 5))  # 매수 주문이 닫힘 → 목표 주문
        self.assertIsNotNone(pos1(eng).target_order_id)
        self.toss.prices["NVDA"] = D("98")
        self.at(et(10, 1, 10))
        self.assertIsNone(pos1(eng))  # 손절까지 감시됨

    def test_kill_during_entry_wait_then_restart_adopts_holding(self):
        self._kill_during_wait(fill_now=True)  # 다 체결돼 미체결 목록엔 없음
        self.toss.holdings["NVDA"] = Holding(10, "100.2")
        self.clock.t = et(10, 1)
        eng = self.make(dry_run=False)
        eng.reconcile()
        self.assertEqual(pos1(eng).qty, 10)
        self.assertIsNotNone(pos1(eng).target_order_id)
        self.assertIsNone(eng.state["pending_entry"])

    def test_pending_entry_cleared_after_normal_entry(self):
        eng = self.make()
        self._enter_nvda()
        self.assertIsNone(eng.state["pending_entry"])

    # ------------------------------------------------------------------ #3 목표 주문 다시 찾기
    def test_lost_target_relooked_once_a_minute(self):
        eng = self.make(dry_run=False)

        class NoTp(DtBroker):
            def arm_target(s, pos):
                raise TossError(400, "x", "거절")

        eng.broker = NoTp(self.toss, self.clock, self.clock.sleep)
        self.toss.holdings["NVDA"] = Holding(10, "100.2")
        calls = []
        orig = self.toss.open_orders
        self.toss.open_orders = lambda symbol=None: (calls.append(symbol), orig(symbol))[1]
        self._enter_nvda()  # 진입한 tick 의 감시(감시 현황 사이)에서 한 번 찾음
        self.assertIsNone(pos1(eng).target_order_id)
        self.at(et(10, 0, 10))
        self.at(et(10, 0, 15))
        self.assertEqual([c for c in calls if c == "NVDA"], ["NVDA"])  # TECL 은 진입 현금 계산 (TECL 예비분)
        from laoer.daytrade.broker import client_id
        self.toss.orders["late-tp"] = {"symbol": "NVDA", "side": "SELL", "qty": 10, "price": D("103"),
                                       "status": "PENDING", "filled": 0, "avg": None,
                                       "cid": client_id(DAY, "NVDA", 1, "tp")}
        self.at(et(10, 1, 11))
        self.assertEqual(pos1(eng).target_order_id, "late-tp")

    # ------------------------------------------------------------------ #5 다른 모드
    def test_refuses_start_when_other_mode_has_position(self):
        self.make(dry_run=False)
        self.toss.holdings["NVDA"] = Holding(10, "100.2")
        self._enter_nvda()
        eng = self.make(dry_run=True)
        checks = self.broker.checks
        with self.assertRaises(StartRefused):
            eng.run_forever()
        self.assertTrue(any(m.level == "error" and "시작 거부" in m.title and "실거래" in m.title for m in self.cap.msgs))
        self.assertEqual(self.broker.checks, checks)
        self.assertIsNone(self.make(dry_run=False).other_mode_problem())  # 실거래 쪽에서 보면 모의는 비어 있음

    def test_refuses_live_when_paper_has_orphans(self):
        eng = self.make(dry_run=True)
        eng.state["orphans"] = [{"symbol": "AMD"}]
        eng.save()
        with self.assertRaises(StartRefused):
            self.make(dry_run=False).run_forever()
        self.assertIn("AMD", self.cap.text())

    def test_beat_sleep(self):
        eng = self.make(dry_run=True)
        slept = []
        eng.save()  # 상태 폴더를 만든다
        eng.sleep = slept.append
        eng._beat_sleep(150.0)
        self.assertEqual(slept, [60.0, 60.0, 30.0])
        slept.clear()
        from unittest import mock
        with mock.patch("laoer.daytrade.engine.time.time", side_effect=[1000.0, 9000.0]):  # 자는 동안 PC 가 절전
            eng._beat_sleep(1800.0)
        self.assertEqual(slept, [60.0])
        self.assertTrue((Path(eng.cfg.run.state_dir) / "daytrade.beat").exists())

    # ------------------------------------------------------------------ #7 주간 조정은 세션 밖에서만
    def test_weekly_tuning_not_during_friday_session(self):
        self.toss.calendar = {
            "previousBusinessDay": sess("2026-12-17", "2026-12-17T14:30:00Z", "2026-12-17T21:00:00Z"),
            "today": sess("2026-12-18", "2026-12-18T14:30:00Z", "2026-12-18T21:00:00Z"),
            "nextBusinessDay": sess("2026-12-21", "2026-12-21T14:30:00Z", "2026-12-21T21:00:00Z")}
        self.make()
        self.ai.proposals = [Change("target", "2.5R", "더 크게")]
        self.at(et(10, 0, day=18))  # 금 10:00 ET = 토 00:00 KST, 세션 중
        self.assertNotIn("[단타] 주간 규칙 제안", self.cap.titles())
        self.at(et(16, 1, day=18))  # 마감·복기 뒤
        self.assertEqual(len(self.ai.reviews), 1)
        self.assertIn("[단타] 주간 규칙 제안", self.cap.titles())

    # ------------------------------------------------------------------ #9 수수료
    def test_live_pnl_subtracts_toss_fees(self):
        eng = self.make(dry_run=False)
        self.toss.commission = "1.00"
        self.toss.holdings["NVDA"] = Holding(10, "100.2")
        self._enter_nvda()
        self.toss.fill(pos1(eng).target_order_id, 10, D("103"))
        self.at(et(10, 5, 1))
        t = eng.ledger.trades[-1]
        self.assertEqual((t["gross"], t["fees"], t["pnl"]), ("28.00", "2.00", "26.00"))
        self.assertTrue(any(x.startswith("[단타] 청산 NVDA 목표 도달 +$26.00") for x in self.cap.titles()))
        self.assertIn("수수료·세금 $2.00 뺀 순손익", self.cap.text())

    def test_paper_fee_pct(self):
        eng = self.make()
        self._enter_nvda()
        self.toss.prices["NVDA"] = D("98")
        self.at(et(10, 1))
        t = eng.ledger.trades[-1]
        # 손절가 98.50 아래 98 에 청산: gross (98-100.2)*10 = -22, 수수료 (100.2+98)*10*0.1% = 1.98
        self.assertEqual((t["gross"], t["fees"], t["pnl"]), ("-22.00", "1.98", "-23.98"))

    # ------------------------------------------------------------------ #10 감시 목록은 장 전에
    def test_watchlist_built_in_prep_not_at_first_scan(self):
        self.make()
        self.at(et(8, 0))
        self.assertEqual(self.skill.daily_calls, 1)
        self.skill.hits = [hit("NVDA", et(9, 50))]
        self.at(et(9, 50, 5))
        self.assertEqual(self.skill.daily_calls, 1)
        self.assertEqual(self.skill.orb_calls, 1)
        self.assertEqual([e[0] for e in self.broker.entered], ["NVDA"])

    def test_watchlist_prep_failure_retries(self):
        self.make()
        self.skill.daily_fail = [SkillError("scan daily: 시간 초과")]
        wait = self.at(et(8, 0))
        self.assertLessEqual(wait, 300)
        self.assertIsNone(self.eng.state["day"]["watchlist"])
        self.at(et(8, 5))
        self.assertEqual(self.skill.daily_calls, 2)
        self.assertEqual(self.eng.state["day"]["watchlist"], ["NVDA", "AMD", "AAPL", "TECL"])

    def test_watch_status_after_scan(self):
        self.make()
        self.toss.candles = day_candles(or_high="100", close="99.5")
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        w = self.eng.state["day"]["watch"]
        self.assertEqual((w["bar"], w["note"]), ("09:55", None))
        self.assertEqual([i["symbol"] for i in w["items"]], ["NVDA", "AMD"])  # TECL·보유 AAPL 은 뺌
        self.assertEqual(w["items"][0], {"symbol": "NVDA", "pctOver": "-0.50", "volX": "1.00", "needVolX": None,
                                         "breakout": False, "volumeOk": True, "spent": False,
                                         "bars": ["-0.50"] * 3})  # 09:45·09:50·09:55 5분봉
        self.assertEqual(datetime.fromisoformat(w["until"]), et(15, 30))
        self.assertIsInstance(w["scanSec"], float)
        self.toss.candles = TossError(503, "x", "down")  # 실패해도 매매는 그대로, 종목만 오류 표시
        self.skill.hits = [hit("NVDA", et(10, 5))]
        self.at(et(10, 5, 5))
        self.assertEqual(self.broker.entered, [])  # 토스 1분봉 실패라 진입 안 함 (기존 규칙)
        self.assertEqual(self.eng.state["day"]["watch"]["items"], [{"symbol": "NVDA", "error": "fetch"}])  # 첫 오류에서 멈춤
        self.toss.candles = None
        self.ai.go["NVDA"] = Decision(False, "아님")
        self.ai.on_decide = lambda: self.clock.sleep(60)  # 후보 판단이 길어 봉 종료 뒤 60초 넘으면 감시 현황은 시작 안 함
        self.skill.hits = [hit("NVDA", et(10, 10))]
        self.at(et(10, 10, 5))
        self.assertEqual(self.eng.state["day"]["watch"]["items"], [])

    def test_fast_refresh_top_only_skips_when_held_or_429(self):
        import json
        eng = self.make(extra="fast_watch_n=1\n")
        self.toss.candles = day_candles(or_high="100", close="99.5")
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        path = eng.journal_path.with_name("watch-fast.json")
        self.clock.t = et(10, 1, 20)
        self.toss.candles = day_candles(or_high="100", close="100.4")
        n0 = len(self.toss.calls)
        self.assertEqual(eng.fast_refresh(), 1)  # 상위 1종목만 호출
        self.assertEqual(len(self.toss.calls) - n0, 1)
        doc = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((doc["date"], [i["symbol"] for i in doc["items"]], doc["items"][0]["pctOver"]), (DAY, ["NVDA"], "0.40"))
        self.assertNotIn("0.40", json.dumps(eng.state["day"]["watch"]))  # 상태(5분 스캔 결과)는 안 건드림
        path.unlink()
        self.toss.candles = TossError(429, "x", "slow")  # 429: 이번 분 건너뜀, 파일 안 씀
        self.assertEqual(eng.fast_refresh(), 0)
        self.assertFalse(path.exists())
        self.toss.candles = None
        eng._scanning = True  # 5분 스캔 중
        self.assertEqual(eng.fast_refresh(), 0)
        eng._scanning = False
        eng.positions.append(object())  # 보유 중: 토스 안 부름
        n0 = len(self.toss.calls)
        self.assertEqual(eng.fast_refresh(), 0)
        self.assertEqual(len(self.toss.calls), n0)
        eng.positions.pop()

    def test_watch_status_covers_whole_watchlist_within_budget(self):
        from types import SimpleNamespace
        from unittest import mock

        from laoer.daytrade import engine as E
        eng = self.make()
        self.at(et(9, 30))
        syms = [f"S{i}" for i in range(25)]
        due = []
        eng._watch_due = lambda: due.append(1)
        item = lambda sym, *a: {"symbol": sym}
        far = self.clock() + timedelta(seconds=60)
        with mock.patch.object(E, "watch_item", item):
            eng._watch_status(SimpleNamespace(open=et(9, 30)), et(9, 50), syms, deadline=far)
            self.assertEqual([i["symbol"] for i in eng.state["day"]["watch"]["items"]], syms)
            self.assertEqual(len(due), 25)  # 종목마다 손절 감시 끼워넣기
            eng._watch_status(SimpleNamespace(open=et(9, 30)), et(9, 50), syms, deadline=self.clock() - timedelta(seconds=1))
            self.assertEqual(eng.state["day"]["watch"]["items"], [])  # 예산이 지나면 멈춤

    def test_watch_item_spent_after_earlier_breakout(self):
        from laoer.daytrade.engine import watch_item
        from laoer.daytrade.schedule import Window
        w = Window("2026-12-16", et(9, 30), et(16, 0), et(9, 50), et(15, 30), et(15, 55))
        rows = [candle(et(9, 30) + timedelta(minutes=i), "100", "99") for i in range(15)]
        rows += [candle(et(9, 45) + timedelta(minutes=i), "101", "101" if i < 5 else "99.5") for i in range(10)]
        it = watch_item("NVDA", rows[::-1], w, et(9, 55), 0)
        self.assertEqual((it["bars"], it["spent"], it["breakout"]), (["1.00", "-0.50"], True, False))  # 09:45 봉에서 이미 돌파
        it = watch_item("NVDA", rows[::-1], w, et(9, 50), 0)
        self.assertEqual((it["bars"], it["spent"], it["breakout"]), (["1.00"], False, True))  # 지금 봉이 첫 돌파 = 대상

    def test_watchlist_capped_and_late_bar_noted(self):
        self.make()
        self.skill.watch = [f"S{i}" for i in range(100)]
        seen = []
        orig = self.skill.orb_hits
        self.skill.orb_hits = lambda syms: (seen.append(list(syms)), orig(syms))[1]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual(seen[0], [f"S{i}" for i in range(60)])  # 거래대금 상위 60
        self.skill.on_orb = lambda: self.clock.sleep(70)
        self.at(et(10, 5, 5))
        self.assertEqual(self.eng.state["day"]["watch"]["note"], "late")

    def test_late_and_held_hits_journaled(self):
        """trader-risk: 건너뛴 후보는 사유와 함께 journal 에. 보유 종목은 공개본에서 뺀다."""
        eng = self.make()
        self.toss.items = [{"symbol": "AAPL"}]
        self.skill.hits = [hit("AAPL", et(10, 0)), hit("NVDA", et(10, 0))]
        self.skill.on_orb = lambda: self.clock.sleep(70)
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        rows = {r["symbol"]: r["reject_reason"] for r in J.read(eng.journal_path)}
        self.assertTrue(rows["AAPL"].startswith("보유 종목"))
        self.assertTrue(rows["NVDA"].startswith("스캔 늦음"))
        self.assertEqual([r["symbol"] for r in J.public(J.read(eng.journal_path))], ["NVDA"])
        self.assertEqual([s["symbol"] for s in eng.state["day"]["skipped"]], ["NVDA"])  # 대시보드 공개본에도 안 나감
        self.assertEqual(self.broker.entered, [])

    def test_exit_plan_gets_limit_entry(self):
        """trader-exit: 목표가 = 실제 진입가(지정가) + R x 위험."""
        self.make()
        self.toss.prices["NVDA"] = D("100.5")
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        h = hit("NVDA", et(10, 0))
        self.assertEqual(self.skill.exit_entries[0], (h.close * D("1.002")).quantize(D("0.01")))

    def test_volume_reject_keeps_volx_for_whatif(self):
        """거래량 조건에 걸린 후보: 사유와 배수를 journal 후보 줄에 남긴다 ('샀다면' 비교용). 진입은 안 함."""
        self.make()
        self.toss.prices["NVDA"] = D("100.5")
        self.skill.hits = [hit("NVDA", et(10, 0))]
        def reject(h, stop, target, mvx, entry=None, rvol_days=0):
            self.skill.rejected_volume_x = 0.8
            return None
        self.skill.exit_plan = reject
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual(self.eng.positions, [])
        c = [r for r in J.read(self.eng.journal_path) if r.get("kind") == "candidate" and r["symbol"] == "NVDA"]
        self.assertTrue(c[0]["reject_reason"].startswith("거래량 미달: 0.80배"))
        self.assertEqual(c[0]["entry_evidence"]["volX"], "0.8")
        self.assertEqual(J.public_text(c[0]["reject_reason"]), "거래량 미달")
        self.assertEqual(J.vol_why(c[0]["reject_reason"]), "0.80배 < %g배" % float(self.eng.params()["min_volume_x"]))
        self.assertIsNone(J.vol_why("거래량 미달: $364.18"))

    def test_plan_none_reason_goes_to_journal_and_skipped(self):
        self.make()
        self.toss.prices["NVDA"] = D("100.5")
        self.skill.hits = [hit("NVDA", et(10, 0))]
        why = "스킬 진입 조건 미달 · 첫 돌파 봉 아님: trigger bar_index 3, 이 봉 5, 시작 09:45"
        def reject(h, stop, target, mvx, entry=None, rvol_days=0):
            self.skill.rejected_reason = why
            return None
        self.skill.exit_plan = reject
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        c = [r for r in J.read(self.eng.journal_path) if r.get("kind") == "candidate" and r["symbol"] == "NVDA"]
        self.assertEqual(c[0]["reject_reason"], why)
        self.assertEqual(self.eng.state["day"]["skipped"][0]["reason"], why)
        self.assertEqual(J.public_text(why), "스킬 진입 조건 미달 · 첫 돌파 봉 아님")

    def test_holding_still_scans_and_enters_another_symbol(self):
        """daytrader 스킬엔 동시 보유 제한이 없다: 보유 중에도 다음 봉 스캔, 다른 종목이면 스킬 size·risk 를 거쳐 진입."""
        self.make()
        self.toss.prices.update(NVDA=D("100.5"), AMD=D("100.5"))
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual([p.symbol for p in self.eng.positions], ["NVDA"])
        w = self.eng.state["day"]["watch"]
        self.assertIsNone(w["note"])
        self.assertNotIn("NVDA", [i["symbol"] for i in w["items"]])  # 든 종목은 감시 현황에서 빠짐 (보유 카드에 나옴)
        # 다음 봉: NVDA 는 다시 안 사고 (이미 보유), AMD 는 들어감
        self.skill.hits = [hit("NVDA", et(10, 5)), hit("AMD", et(10, 5))]
        self.at(et(10, 5, 5))
        self.assertEqual([p.symbol for p in self.eng.positions], ["NVDA", "AMD"])
        self.assertEqual([e[0] for e in self.broker.entered], ["NVDA", "AMD"])
        # 스킬 risk 에 지금 보유(NVDA 10주)와 그만큼 줄어든 현금을 넘김
        held, cash, prices = self.skill.portfolios[-1]
        self.assertEqual([(h["symbol"], h["qty"]) for h in held], [("NVDA", 10)])
        self.assertEqual(cash, self.eng.ledger.equity() - D("100.20") * 10 * 1)
        self.assertIn("NVDA", prices)
        # 스킬 size: 비중·현금 여유는 장부 전체(budget)로, 살 수 있는 상한은 남은 현금(cash)으로
        self.assertEqual(self.skill.budgets[-1], self.eng.ledger.equity())
        self.assertEqual(self.skill.sizes[-1][1], cash)
        # 둘 다 따로 감시: AMD 손절, NVDA 는 그대로
        self.toss.prices["AMD"] = D("90")
        self.at(et(10, 5, 15))
        self.assertEqual([p.symbol for p in self.eng.positions], ["NVDA"])
        self.assertTrue(any(t.startswith("[단타] 청산 AMD 손절") for t in self.cap.titles()))
        st = json.loads(self.eng.path.read_text(encoding="utf-8"))["paper"]
        self.assertEqual([p["symbol"] for p in st["positions"]], ["NVDA"])

    def test_stop_fires_while_scan_is_slow(self):
        """보유 중 스캔이 오래 걸려도(작업 스레드) 메인 스레드가 손절을 본다. 매도는 한 번만, 상태 파일엔 남지 않음."""
        import threading
        self.make()
        self.eng._guard_poll = 0.01
        self.toss.prices["NVDA"] = D("100.5")
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual([p.symbol for p in self.eng.positions], ["NVDA"])
        closed = threading.Event()
        cap_send = self.cap.send

        def send(m):
            cap_send(m)
            if m.title.startswith("[단타] 청산 NVDA 손절"):
                closed.set()
        self.cap.send = send

        def slow_scan():  # 스캔 도중 가격이 손절 아래로: 스캔이 끝나기 전에 청산돼야 한다
            self.toss.prices["NVDA"] = D("90")
            self.assertTrue(closed.wait(5), "스캔 중 손절 감시가 멈춤")
        self.skill.on_orb = slow_scan
        self.skill.hits = []
        self.at(et(10, 5, 5))
        self.assertEqual(self.eng.positions, [])
        self.assertEqual(sum(t.startswith("[단타] 청산 NVDA") for t in self.cap.titles()), 1)
        st = json.loads(self.eng.path.read_text(encoding="utf-8"))["paper"]
        self.assertEqual(st["positions"], [])

    def test_guarded_reraises_worker_error(self):
        self.make()
        self.eng.positions = [Position("NVDA", 1, D("100"), D("90"), D("110"), None, et(10, 0).isoformat(), None, 1,
                                       date=DAY)]
        self.eng.positions[0].flat_by = et(15, 55).isoformat()

        def boom():
            raise SkillError("x")
        with self.assertRaises(SkillError):
            self.eng._guarded(boom)

    def test_old_single_position_state_is_carried_over(self):
        """예전 상태 파일(position + pos_flat_by) 을 positions 로 이어받는다 (재배포 때 SHOP 보유 유지)."""
        self.make()
        self.toss.prices["NVDA"] = D("100.5")
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        data = json.loads(self.eng.path.read_text(encoding="utf-8"))
        st = data["paper"]
        old = {k: v for k, v in st["positions"][0].items() if k != "flat_by"}
        st["pos_flat_by"], st["position"] = st["positions"][0]["flat_by"], old
        del st["positions"]
        self.eng.path.write_text(json.dumps(data), encoding="utf-8")
        eng = self.make()
        self.assertEqual([(p.symbol, p.qty, p.flat_by) for p in eng.positions], [("NVDA", 10, st["pos_flat_by"])])
        self.toss.prices["NVDA"] = D("90")
        self.at(et(10, 0, 20))
        self.assertEqual(eng.positions, [])

    def test_slow_orb_scan_skips_bar(self):
        self.make()
        self.skill.on_orb = lambda: self.clock.sleep(70)
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual(self.skill.orb_calls, 1)
        self.assertEqual(self.skill.exit_calls, [])
        self.assertEqual(self.broker.entered, [])

    # ------------------------------------------------------------------ AI 실패 알림은 봉마다 한 번
    def test_ai_failure_skip_messages_throttled_per_bar(self):
        self.make()
        for sym in ("NVDA", "AMD"):
            self.ai.go[sym] = Decision(False, "AI 응답 없음: timeout")
        self.skill.hits = [hit("NVDA", et(10, 0)), hit("AMD", et(10, 0))]
        self.at(et(9, 30))
        self.at(et(10, 0, 5))
        self.assertEqual(sum("AI 거름" in t for t in self.cap.titles()), 1)
        self.skill.hits = [hit("NVDA", et(10, 5)), hit("AMD", et(10, 5))]
        self.at(et(10, 5, 5))
        self.assertEqual(sum("AI 거름" in t for t in self.cap.titles()), 2)
        self.assertEqual(len(self.eng.state["day"]["skipped"]), 4)  # 기록은 다 남김


class BookNoteTest(unittest.TestCase):
    def test_writes_best_levels_and_swallows_errors(self):
        from types import SimpleNamespace as NS
        with tempfile.TemporaryDirectory() as d:
            t = DayTrader.__new__(DayTrader)
            t.journal_path = Path(d) / "journal.jsonl"
            t.clock = lambda: datetime(2026, 12, 18, 15, 0, tzinfo=timezone.utc)
            t.toss = NS(orderbook=lambda s: {"asks": [{"price": "10.02", "volume": "5"}], "bids": [{"price": "10.00", "volume": "7"}]})
            t._book_note("ABC", 3, NS(entry=D("10.05")), 1, "2026-12-18")
            row = json.loads((Path(d) / "book.jsonl").read_text(encoding="utf-8"))
            self.assertEqual((row["ask"], row["bid"], row["limit"], row["qty"]), ("10.02", "10.00", "10.05", 3))
            t.toss = NS(orderbook=lambda s: 1 / 0)
            t._book_note("ABC", 3, NS(entry=D("10.05")), 2, "2026-12-18")  # 예외 없이 지나감
            self.assertEqual(len((Path(d) / "book.jsonl").read_text(encoding="utf-8").splitlines()), 1)


def soxx_bars(open_="101", after=()):
    """09:30 부터 1분봉 (KST 표기). 처음 60개는 고가 102·저가 100·종가 101, after = 10:30 부터의 종가들 (고저 = 종가)."""
    t0 = datetime(2026, 12, 15, 23, 30, tzinfo=timezone(timedelta(hours=9)))
    rows = [(101, 102, 100, 101)] * 60 + [(c, c, c, c) for c in after]
    return [{"timestamp": (t0 + timedelta(minutes=i)).isoformat(), "openPrice": str(open_ if i == 0 else o), "highPrice": str(h),
             "lowPrice": str(l), "closePrice": str(c)} for i, (o, h, l, c) in enumerate(rows)][::-1]


class GapOrbTest(unittest.TestCase):
    """모의 gap_orb: 갭 신호 없는 날만 첫 60분 돌파 + 전날 MACD, 손절 = 반대편, 익절 = 손절폭 2배, 15:58 정리."""
    setUp, make, at = EngineTest.setUp, EngineTest.make, EngineTest.at
    CFG = 'entry_mode="none"\ngap_follow=true\ngap_orb=true\nstop_equity_pct=0\n'

    def go(self, after, open_="101", rising=True):
        eng = self.make(extra=self.CFG)
        self.skill.gap_daily = lambda: gap_daily(rising=rising)
        self.toss.candles = soxx_bars(open_, after)
        self.toss.prices.update({"SOXX": D(str(after[-1] if after else 101)), "SOXL": D("50"), "SOXS": D("20")})
        self.at(et(9, 30))
        self.at(et(9, 31, 5))
        return eng

    def test_up_break_buys_soxl_whole_ledger_once_then_takes_profit_on_soxx(self):
        eng = self.go([101, 103])  # 10:31 봉 종가 103 > 102
        self.assertEqual(self.at(et(10, 30)), 65)  # 첫 봉(10:30) 마감 + 5초
        self.at(et(10, 31, 5))
        self.assertEqual(eng.positions, [])  # 101 은 범위 안
        self.at(et(10, 32, 5))
        p = pos1(eng)
        self.assertEqual((p.symbol, p.qty, p.ref_symbol, D(p.ref_stop), p.ref_side), ("SOXL", 88, "SOXX", D("100"), 1))
        self.assertEqual((D(p.basis["refTarget"]), p.basis["entryMode"], p.basis["bar"]), (D("109"), "orb", "10:31"))  # 103 + 2×(103−100)
        self.assertEqual(datetime.fromisoformat(p.flat_by), et(15, 58))
        self.assertEqual(datetime.fromisoformat(p.stop_until), et(15, 58))
        self.assertTrue(any("익절 SOXX $109.00" in t for t in self.cap.titles()))
        self.toss.prices["SOXX"] = D("108.9")
        self.at(et(11, 0))
        self.assertEqual(len(eng.positions), 1)
        self.toss.prices["SOXX"] = D("109")
        self.at(et(11, 1))
        self.assertEqual((eng.positions, eng.ledger.trades[-1]["reason"]), ([], "target"))
        self.at(et(11, 5, 5))
        self.assertEqual(len(self.broker.entered), 1)  # 하루 한 번

    def test_down_break_with_macd_down_buys_soxs_and_stops_at_range_high(self):
        eng = self.go([98], open_="99.5", rising=False)
        self.at(et(10, 31, 5))
        p = pos1(eng)
        self.assertEqual((p.symbol, p.ref_side, D(p.ref_stop), D(p.basis["refTarget"])), ("SOXS", -1, D("102"), D("90")))
        self.toss.prices["SOXX"] = D("102")
        self.at(et(10, 40))
        self.assertEqual(eng.ledger.trades[-1]["reason"], "stop")

    def test_first_break_against_macd_ends_the_day(self):
        eng = self.go([99, 103])  # 처음이 아래 돌파인데 MACD 는 위 → 뒤의 위 돌파는 안 봄
        self.at(et(10, 31, 5))
        self.at(et(10, 32, 5))
        self.assertEqual((eng.positions, self.broker.entered), ([], []))
        self.assertTrue(eng.state["day"]["orb"]["done"])

    def test_gap_signal_day_never_breaks_out(self):
        eng = self.go([103], open_="103")
        self.assertEqual(pos1(eng).basis["entryMode"], "gap")
        self.assertNotIn("orb", eng.state["day"])
        self.toss.prices["SOXX"] = D("101")  # 갭 손절
        self.at(et(10, 0))
        self.toss.prices["SOXX"] = D("103")
        self.at(et(10, 31, 5))
        self.assertEqual((eng.positions, len(self.broker.entered)), ([], 1))

    def test_late_wake_after_break_does_not_chase(self):
        eng = self.go([103])
        self.at(et(10, 40))  # 10:31 마감 돌파를 9분 늦게 봄
        self.assertEqual((eng.positions, eng.state["day"]["orb"]["done"]), ([], True))

    def test_break_needs_to_be_before_1400(self):
        eng = self.go([101] * 210 + [103])  # 14:00 봉(t=270) 돌파는 늦음
        for m in (0, 1, 2):
            self.at(et(14, m, 5))
        self.assertEqual(eng.positions, [])
        self.assertTrue(eng.state["day"]["orb"]["done"])

    def test_live_config_cannot_turn_it_on(self):
        from laoer.config import ConfigError, _load_daytrade
        with self.assertRaises(ConfigError):
            _load_daytrade({"enabled": True, "dry_run": False, "entry_mode": "none", "gap_follow": True, "gap_orb": True})
        self.assertFalse(self.make(extra='entry_mode="none"\ngap_follow=true\n').dt.gap_orb)

if __name__ == "__main__":
    unittest.main()


def bar5(h, l, c, v=1000):
    return {"h": h, "l": l, "c": c, "v": v}


# 범위 고가 99·저가 98 (or-mid 98.50). 9:45 봉 첫 돌파(거래량 2배) → 9:50·9:55 봉은 범위 위 → 10:00 봉이 99 까지 내려왔다 100 마감
RETEST_BARS = {0: bar5(99, 98, 98.5), 1: bar5(98.8, 98.2, 98.6), 2: bar5(98.9, 98.3, 98.7), 3: bar5(100.1, 98.9, 100, 2000),
               4: bar5(100.5, 99.5, 100.2), 5: bar5(100.3, 99.2, 99.6), 6: bar5(100.1, 98.9, 100.0)}
RETEST_CFG = 'entry_mode="retest"\nretest_target="0.5R"\nretest_min_volume_x=1.5\nretest_until="12:00"\n'


class RetestEngineTest(unittest.TestCase):  # EngineTest 의 준비만 빌림 (그 시험들을 두 번 돌리지 않게)
    setUp, make, at = EngineTest.setUp, EngineTest.make, EngineTest.at

    def test_waits_for_retest_then_enters(self):
        eng = self.make(extra=RETEST_CFG)
        self.skill.today_bars = lambda sym: dict(RETEST_BARS)
        seen = []
        orig = self.skill.exit_plan
        self.skill.exit_plan = lambda h, *a, **k: (seen.append((h.close, h.known_vx)), orig(h, *a, **k))[1]
        self.toss.prices["NVDA"] = D("100.5")
        self.skill.hits = [hit("NVDA", et(9, 50))]
        self.at(et(9, 30))
        self.at(et(9, 50, 5))  # 첫 돌파 봉: 사지 않고 기록만
        self.assertEqual(self.broker.entered, [])
        self.assertIn("되돌림 기다림", eng.state["day"]["skipped"][-1]["reason"])
        self.at(et(9, 55, 5))
        self.at(et(10, 0, 5))
        self.assertEqual(self.broker.entered, [])
        self.at(et(10, 5, 5))  # 10:00 봉이 되돌림 확인 봉
        self.assertEqual(self.broker.entered, [("NVDA", 10, D("100.20"), DAY, 1)])
        self.assertEqual(eng.params()["target"], "0.5R")
        b = pos1(eng).basis
        self.assertEqual((b["entryMode"], b["bar"]), ("retest", "10:00"))
        self.assertEqual(seen, [(D("100.0"), 2.0)])  # 되돌림 봉 종가, 거래량은 첫 돌파 봉 배수로 넘김
        self.assertEqual(eng.state["day"]["retest_done"], ["NVDA"])

    def test_min_reward_risk_off_only_for_paper_retest(self):
        eng = self.make(extra=RETEST_CFG)
        self.assertEqual(eng._limits().min_reward_risk, 0)
        eng.paper = False  # 실거래는 스킬 기본값 그대로
        self.assertIsNone(eng._limits().min_reward_risk)
        self.assertIsNone(self.make()._limits().min_reward_risk)  # 다른 규칙

    def test_low_breakout_volume_never_enters(self):
        self.make(extra=RETEST_CFG)
        bars = dict(RETEST_BARS)
        bars[3] = bar5(100.1, 98.9, 100, 1200)  # 1.2배 < 1.5배
        self.skill.today_bars = lambda sym: bars
        self.toss.prices["NVDA"] = D("100.5")
        self.skill.hits = [hit("NVDA", et(9, 50))]
        for t in (et(9, 30), et(9, 50, 5), et(9, 55, 5), et(10, 0, 5), et(10, 5, 5)):
            self.at(t)
        self.assertEqual(self.broker.entered, [])

    def test_no_scan_after_retest_until(self):
        self.make(extra=RETEST_CFG)
        self.skill.today_bars = lambda sym: {}
        self.skill.hits = []
        self.at(et(9, 30))
        self.at(et(11, 55, 5))
        n = self.skill.orb_calls
        self.at(et(12, 0, 5))
        self.at(et(12, 5, 5))
        self.assertEqual(self.skill.orb_calls, n)

    def test_guard_reverts_to_first_rule(self):
        eng = self.make(extra=RETEST_CFG)
        self.assertTrue(eng.retest_on())
        eng.state["retest_stats"] = {"n": 19, "wins": 10, "pnl": "-50"}
        eng._retest_guard(D("-20"))  # 20건 10승 50% → 유지
        self.assertTrue(eng.retest_on())
        eng._retest_guard(D("-20"))  # 21건 10승 48% → 복귀
        self.assertFalse(eng.retest_on())
        self.assertEqual(eng.params(), {"stop": "or-mid", "target": "2R", "min_volume_x": 0})
        self.assertTrue(any("자동 복귀" in t for t in self.cap.titles()))

    def test_guard_loss_limit(self):
        eng = self.make(extra=RETEST_CFG)
        eng._retest_guard(D("-300"))
        self.assertTrue(eng.retest_on())  # 딱 $300 은 아직 (초과일 때만)
        eng._retest_guard(D("-0.01"))
        self.assertFalse(eng.retest_on())

    def test_retest_checked_before_scan_and_retries_late_bar(self):
        self.make(extra=RETEST_CFG)
        calls = []

        def bars(sym):  # 10:05 첫 확인 땐 10:00 봉이 아직 없음 → 3초 뒤 다시 받으면 있음
            calls.append((self.clock.t, self.skill.orb_calls))
            D = dict(RETEST_BARS)
            if self.clock.t == et(10, 5, 5):
                D.pop(6)
            return D
        self.skill.today_bars = bars
        self.toss.prices["NVDA"] = D("100.5")
        self.skill.hits = [hit("NVDA", et(9, 50))]
        for t in (et(9, 30), et(9, 50, 5), et(9, 55, 5), et(10, 0, 5)):
            self.at(t)
        n = self.skill.orb_calls
        self.at(et(10, 5, 5))
        self.assertEqual(self.broker.entered, [("NVDA", 10, D("100.20"), DAY, 1)])
        self.assertEqual([c for c in calls if c[0] >= et(10, 5, 5)], [(et(10, 5, 5), n), (et(10, 5, 8), n)])  # 스캔 전에, 한 번 더

    def test_watch_until_follows_earlier_entry_end(self):
        # 15:30 마감으로 쓰인 감시 현황이 남은 채 되돌림(12:00) 설정으로 재시작 → 12:00 이 지나면 감시 현황 마감도 12:00
        eng = self.make(extra=RETEST_CFG)
        self.skill.today_bars = lambda sym: {}
        self.at(et(9, 30))
        eng.state["day"]["watch"] = {"at": et(13, 0, 30).isoformat(), "until": et(15, 30).isoformat(), "items": []}
        self.at(et(13, 5, 5))
        self.assertEqual(datetime.fromisoformat(eng.state["day"]["watch"]["until"]), et(12, 0))


def lh_bars(o, c, hi, lo):
    return {i: {"o": o, "h": hi, "l": lo, "c": c, "v": 1000} for i in range(66)}


LH_BARS = {"NVDA": lh_bars(100, 103, 103.2, 99.5), "AMD": lh_bars(100, 102.5, 102.6, 99.9), "QQQ": lh_bars(500, 501, 501, 500)}


class LastHourEngineTest(unittest.TestCase):  # EngineTest 의 준비만 빌림
    setUp, make, at = EngineTest.setUp, EngineTest.make, EngineTest.at

    def _enter(self, dry_run=True):
        eng = self.make(dry_run=dry_run, extra='entry_mode="lasthour"\n')
        self.skill.today_bars = lambda sym: dict(LH_BARS.get(sym) or {})
        self.toss.prices["NVDA"] = D("103.1")
        self.at(et(9, 30))
        self.at(et(14, 55, 5))
        self.assertEqual(eng.positions, [])  # 15:00 전엔 안 본다
        self.at(et(15, 0, 5))
        self.assertEqual([(p.symbol, p.qty) for p in eng.positions], [("NVDA", 10)])
        if dry_run:
            self.assertEqual(self.broker.entered, [("NVDA", 10, D("103.21"), DAY, 1)])  # 103 × 1.002, 상승률 큰 NVDA 하나
        p = pos1(eng)
        self.assertEqual((p.stop, p.target, p.basis["entryMode"], p.basis["movePct"]), (D("99.50"), D("0"), "lasthour", "3.00"))
        self.assertEqual(datetime.fromisoformat(p.flat_by), datetime(2026, 12, 16, 14, 30, 10, tzinfo=UTC))  # 다음 거래일 개장 + 10초
        self.assertEqual(datetime.fromisoformat(p.stop_until), et(15, 55))
        return eng

    def test_holds_overnight_and_sells_next_open(self):
        eng = self._enter()
        self.at(et(15, 30))
        self.toss.prices["NVDA"] = D("50")  # 15:55 뒤엔 손절가 아래라도 안 판다 (가격도 안 읽음)
        n = self.broker.checks
        self.at(et(15, 56))
        self.at(et(20, 0))
        self.assertEqual(self.broker.checks, n)
        self.assertEqual(len(eng.positions), 1)
        self.assertTrue(eng.state["day"]["reviewed"])  # 밤샘 보유 중에도 그날 마감 복기
        self.toss.prices["NVDA"] = D("104")
        self.at(datetime(2026, 12, 16, 14, 30, 10, tzinfo=UTC))
        self.assertEqual(eng.positions, [])
        t = eng.ledger.trades[-1]
        self.assertEqual((t["reason"], t["date"], t["exit"]), ("open", DAY, "104.00"))
        self.assertTrue(any("다음 거래일 시가 매도" in x for x in self.cap.titles()))
        eng._close_day()  # 다음 날 마감 보고에 시가 매도 거래가 들어간다
        self.assertIn("NVDA", self.ai.reviews[-1]["trades"][0]["symbol"])

    def test_stop_until_1555(self):
        eng = self._enter()
        self.toss.prices["NVDA"] = D("99.4")
        self.at(et(15, 10))
        self.assertEqual(eng.positions, [])
        self.assertEqual(eng.ledger.trades[-1]["reason"], "stop")

    def test_no_trade_when_qqq_down(self):
        eng = self.make(extra='entry_mode="lasthour"\n')
        bars = {**LH_BARS, "QQQ": lh_bars(500, 499, 501, 498)}
        self.skill.today_bars = lambda sym: dict(bars.get(sym) or {})
        self.at(et(9, 30))
        self.at(et(15, 0, 5))
        self.at(et(15, 1))
        self.assertEqual(self.broker.entered, [])
        self.assertEqual(eng.state["day"]["watch"]["note"], "no_signal")

    def test_picked_one_skipped_means_no_trade(self):
        eng = self.make(extra='entry_mode="lasthour"\n')
        self.skill.today_bars = lambda sym: dict(LH_BARS.get(sym) or {})
        self.skill.news_items["NVDA"] = [{"title": "earnings", "tags": ["earnings"]}]
        self.at(et(9, 30))
        self.at(et(15, 0, 5))
        self.assertEqual(self.broker.entered, [])  # 2등 AMD 로 넘어가지 않는다 (백테스트와 같게)
        self.assertIn("실적", eng.state["day"]["skipped"][-1]["reason"])

    def test_live_no_broker_orders_and_quiet_night(self):
        self.toss.place_oco = lambda **kw: self.toss.calls.append(("oco", kw["symbol"])) or "c-1"
        self.toss.holdings["NVDA"] = Holding(0, 0)
        self._enter(dry_run=False)
        self.assertFalse([c for c in self.toss.calls if c[0] == "oco" or (c[0] == "place" and c[2] == "SELL")])  # 조건주문·목표 주문 없음
        self.at(et(15, 56))
        k = len(self.toss.calls)
        self.at(et(20, 0))
        self.at(datetime(2026, 12, 16, 14, 30, 5, tzinfo=UTC))
        self.assertEqual([c for c in self.toss.calls[k:] if c[0] in ("price", "place")], [])  # 밤새 가격도 안 읽음
        self.toss.prices["NVDA"] = D("104")
        self.toss.holdings["NVDA"] = Holding(10, "103.21")
        self.at(datetime(2026, 12, 16, 14, 30, 10, tzinfo=UTC))
        self.assertTrue([c for c in self.toss.calls if c[0] == "place" and c[2] == "SELL" and c[3] == "MARKET"])


def gap_daily(last="100", rising=True):
    """80 거래일 일봉 (마지막 = 2026-12-14). 꾸준히 오르면 전날 MACD 가 시그널 위."""
    d0 = datetime(2026, 12, 14).date()
    rows = []
    for i in range(80):
        c = float(last) + (i - 79) * (0.5 if rising else -0.5)
        rows.append(((d0 - timedelta(days=79 - i)).isoformat(), c, c))
    return rows


def soxx_open(price):
    return [{"timestamp": "2026-12-15T23:29:00+09:00", "openPrice": "99"},  # 프리마켓 봉은 시각으로 거른다
            {"timestamp": "2026-12-15T23:30:00+09:00", "openPrice": price}]


class GapEngineTest(unittest.TestCase):  # EngineTest 의 준비만 빌림
    setUp, make, at = EngineTest.setUp, EngineTest.make, EngineTest.at

    def _go(self, open_="103", extra="", rising=True):
        eng = self.make(extra='entry_mode="lasthour"\ngap_follow=true\n' + extra)
        self.skill.gap_daily = lambda: gap_daily(rising=rising)
        self.toss.candles = soxx_open(open_)
        self.toss.prices.update({"SOXX": D(open_), "SOXL": D("50"), "SOXS": D("20")})
        self.skill.today_bars = lambda sym: {}  # 15:00 1시간 규칙은 신호 없음
        self.at(et(9, 30))
        self.assertEqual(eng.positions, [])
        self.at(et(9, 31, 5))
        return eng

    def test_gap_up_buys_soxl_whole_ledger_and_stops_on_soxx(self):
        eng = self._go()
        p = pos1(eng)
        # 장부 4440 × 0.997 ÷ 50.10 = 88주, 손절 SOXX 100 × 1.015 = 101.5, 환산 50.10 × (1 − 3 × 1.5/103)
        self.assertEqual((p.symbol, p.qty, p.entry, p.target), ("SOXL", 88, D("50.10"), D("0")))
        self.assertEqual((p.ref_symbol, D(p.ref_stop), p.ref_side, p.stop), ("SOXX", D("101.5"), 1, D("47.91")))
        self.assertEqual(datetime.fromisoformat(p.flat_by), et(15, 58))
        self.assertEqual(datetime.fromisoformat(p.stop_until), et(15, 58))
        self.assertEqual(eng.state["day"]["gap"]["gapPct"], "3.00")
        self.assertTrue(any("손절 SOXX" in x for x in self.cap.titles()))
        self.toss.prices.update({"SOXX": D("101.6"), "SOXL": D("40")})  # ETF 환산 손절 아래라도 SOXX 기준이 아니면 안 판다
        self.at(et(10, 0))
        self.assertEqual(len(eng.positions), 1)
        self.toss.prices["SOXX"] = D("101.5")
        self.at(et(10, 1))
        self.assertEqual(eng.positions, [])
        self.assertEqual((eng.ledger.trades[-1]["reason"], eng.ledger.trades[-1]["exit"]), ("stop", "40.00"))
        self.at(et(10, 31, 5))
        self.assertEqual(len(self.broker.entered), 1)  # 하루 한 번

    def test_held_until_1558(self):
        eng = self._go()
        self.toss.prices["SOXL"] = D("55")
        self.assertLess(eng.cash(), D("50"))  # 15:00 1시간 규칙이 쓸 현금: 갭이 장부를 거의 다 쓰고 있음 (스킬 size 가 0주)
        self.at(et(15, 0, 5))
        self.at(et(15, 55))
        self.assertEqual(len(eng.positions), 1)  # 15:55 에는 아직 안 판다
        self.toss.prices["SOXX"] = D("101.4")    # 15:55~15:58 사이에도 SOXX 손절 감시는 계속
        self.at(et(15, 57))
        self.assertEqual([t["reason"] for t in eng.ledger.trades], ["stop"])

    def test_gap_flat_at_1558(self):
        eng = self._go()
        self.toss.prices["SOXL"] = D("55")
        self.at(et(15, 55))
        self.at(et(15, 57, 55))
        self.assertEqual(len(eng.positions), 1)  # 15:58 전에는 안 판다
        self.at(et(15, 58))
        self.assertEqual([t["reason"] for t in eng.ledger.trades], ["flat"])

    def test_gap_down_against_macd_no_trade(self):
        eng = self._go(open_="97")
        self.assertEqual(eng.positions, [])
        self.assertEqual((eng.state["day"]["gap"]["side"], eng.state["day"]["gap"]["macd"]), (0, 1))

    def test_gap_down_with_macd_down_buys_soxs(self):
        eng = self._go(open_="97", rising=False)
        p = pos1(eng)
        self.assertEqual((p.symbol, p.ref_side, D(p.ref_stop)), ("SOXS", -1, D("98.5")))
        self.toss.prices["SOXX"] = D("98.5")
        self.at(et(10, 0))
        self.assertEqual(eng.ledger.trades[-1]["reason"], "stop")

    def test_small_gap_no_trade(self):
        eng = self._go(open_="101.9")
        self.assertEqual(eng.positions, [])

    def test_risk_limits_switch_uses_skill_with_0930_window(self):
        eng = self._go(extra="gap_risk_limits=true\n")
        self.assertEqual(pos1(eng).qty, 10)  # FakeSkill.size
        self.assertEqual(self.skill.sizes[-1][2].no_entries_before, "09:30")

    def test_late_wake_skips(self):
        eng = self.make(extra="gap_follow=true\n")
        self.skill.gap_daily = lambda: gap_daily()
        self.toss.candles = soxx_open("103")
        self.at(et(9, 34))
        self.assertEqual(eng.positions, [])
        self.assertEqual(eng.state["day"]["gap"], {"note": "late"})

    def test_wakes_for_0931_while_lasthour_waits(self):
        self.make(extra='entry_mode="lasthour"\ngap_follow=true\n')
        self.skill.gap_daily = lambda: gap_daily()
        self.assertLessEqual(self.at(et(9, 30)), 65)

    def test_gap_only_mode_no_other_entries(self):
        eng = self.make(extra='entry_mode="none"\ngap_follow=true\n')
        self.skill.gap_daily = lambda: gap_daily()
        self.skill.hits = [hit("NVDA", et(10, 0))]
        self.toss.candles = soxx_open("101")  # 갭 1%: 신호 없음
        self.at(et(9, 30))
        self.at(et(9, 31, 5))
        for t in (et(9, 55, 5), et(10, 0, 5), et(15, 0, 5)):
            self.at(t)
        self.assertEqual((self.skill.daily_calls, self.skill.orb_calls, self.broker.entered), (0, 0, []))
        self.assertIn("다른 진입 없음", eng.announce_start().text())

    def test_off_by_default(self):
        eng = self.make(extra='entry_mode="lasthour"\n')
        self.toss.candles = soxx_open("103")
        self.at(et(9, 31, 5))
        self.assertNotIn("gap", eng.state["day"])

    def test_soxx_price_outage_falls_back_to_etf_stop(self):
        eng = self._go()
        del self.toss.prices["SOXX"]
        self.toss.default_price = None
        self.toss.prices["SOXL"] = D("47")  # 환산 손절 47.91 아래
        self.at(et(10, 0))
        self.assertEqual(len(eng.positions), 1)  # 60초 전엔 기다린다
        self.at(et(10, 1, 5))
        self.assertEqual(eng.ledger.trades[-1]["reason"], "stop")

    def test_price_outage_long_warning_then_one_recovery(self):
        eng = self._go()
        n = len(self.cap.msgs)
        saved = dict(self.toss.prices)
        self.toss.prices.clear()
        self.toss.default_price = None
        for t in (et(10, 0), et(10, 0, 30), et(10, 1, 5), et(10, 1, 40)):
            self.at(t)
        warns = [m for m in self.cap.msgs[n:] if "1분 넘게" in m.title]
        self.assertEqual(len(warns), 1)
        self.assertIn("토스 앱에서 직접 매도 검토", warns[0].lines[0])
        self.toss.prices.update(saved)
        self.at(et(10, 2))
        self.at(et(10, 2, 30))
        ok = [m for m in self.cap.msgs[n:] if "복구" in m.title]
        self.assertEqual(len(ok), 1)
        self.assertIn("복구, 감시 정상", ok[0].lines[0])
        self.assertEqual(len(eng.positions), 1)

    def test_daily_retry_then_trade(self):
        eng = self.make(extra='entry_mode="retest"\ngap_follow=true\n')
        fails = [SkillError("429")]
        self.skill.gap_daily = lambda: (_ for _ in ()).throw(fails.pop()) if fails else gap_daily()
        self.toss.candles = soxx_open("103")
        self.toss.prices.update({"SOXX": D("103"), "SOXL": D("50")})
        self.assertLessEqual(self.at(et(9, 30)), 65)  # 되돌림 진입(09:50) 이어도 09:31 에 깬다
        self.at(et(9, 31, 5))
        self.assertEqual(pos1(eng).symbol, "SOXL")

    def test_unknown_entry_keeps_soxx_stop(self):
        eng = self.make(extra='gap_follow=true\n')
        eng.state["day"] = None
        self.skill.gap_daily = lambda: gap_daily()
        self.toss.candles = soxx_open("103")
        self.toss.prices.update({"SOXX": D("103"), "SOXL": D("50")})
        self.broker.enter_err["SOXL"] = [BrokerError("모름", order_id="oid-x")]
        self.toss.orders["oid-x"] = {"symbol": "SOXL", "side": "BUY", "qty": 88, "price": D("50.10"), "status": "FILLED",
                                     "filled": 88, "avg": D("50.10"), "cid": "c"}
        self.at(et(9, 30))
        self.at(et(9, 31, 5))
        p = pos1(eng)
        self.assertEqual((p.symbol, p.ref_symbol, D(p.ref_stop)), ("SOXL", "SOXX", D("101.5")))


DAYS = ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18", "2026-12-21", "2026-12-22", "2026-12-23"]


def daily_rows(last: str, closes: list[float]):
    """closes 를 last 날짜로 끝나는 날짜에 붙인 일봉 [(날짜, 종가, 수정종가)] (달력일 간격, 날짜만 오름차순이면 됨)."""
    d0 = datetime.fromisoformat(last).date()
    return [((d0 - timedelta(days=len(closes) - 1 - i)).isoformat(), c, c) for i, c in enumerate(closes)]


class GapRegimeTest(unittest.TestCase):
    """모의 gap_regime: 오르는 장 QQQ 보유 · 횡보장 쉬기 · 내리는 장만 갭."""
    setUp, make, at = EngineTest.setUp, EngineTest.make, EngineTest.at

    def go(self, i, qqq_tail, soxx_open=59.6):
        prev, today, nxt = DAYS[i - 1], DAYS[i], DAYS[i + 1]
        z = lambda d, h: f"{d}T{h}:00Z"
        self.toss.calendar = {"previousBusinessDay": sess(prev, z(prev, "14:30"), z(prev, "21:00")),
                              "today": sess(today, z(today, "14:30"), z(today, "21:00")),
                              "nextBusinessDay": sess(nxt, z(nxt, "14:30"), z(nxt, "21:00"))}
        self.toss.candles = [{"timestamp": f"{today}T23:30:00+09:00", "openPrice": str(soxx_open)}]
        soxx = daily_rows(prev, [20 + 0.5 * i for i in range(80)])
        qqq = daily_rows(prev, [100.0] * 248 + qqq_tail)
        self.skill.gap_daily = lambda sym="SOXX": qqq if sym == "QQQ" else soxx
        d = int(today[-2:])
        self.at(et(9, 0, day=d))
        return self.at(et(9, 31, 5, day=d))

    def test_up_holds_qqq_then_sells_when_regime_ends(self):
        self.toss.prices.update({"SOXX": D("61.5"), "QQQ": D("110"), "SOXL": D("30")})
        eng = self.make(extra='entry_mode="none"\ngap_follow=true\ngap_regime=true\nstop_equity_pct=0\n')
        self.go(1, [108.0, 110.0], soxx_open=61.5)  # 오르는 장: 갭 +3.4% 여도 갭 거래 안 함, QQQ 매수
        self.assertEqual([p.symbol for p in eng.positions], ["QQQ"])
        n = len(self.toss.calls)
        self.at(et(14, 0, day=15))
        self.assertEqual(len(self.toss.calls), n)  # 가격 감시 안 함
        self.go(2, [108.0, 110.0])
        self.assertEqual(len(eng.positions), 1)  # 계속 보유
        self.go(3, [100.0, 101.0])  # 횡보장: 팔고 쉼
        self.assertEqual(eng.positions, [])
        self.assertEqual(eng.ledger.trades[-1]["reason"], "regime")

    def test_down_day_gap_and_side_day_rest(self):
        self.toss.prices.update({"SOXX": D("61.5"), "QQQ": D("90"), "SOXL": D("30")})
        eng = self.make(extra='entry_mode="none"\ngap_follow=true\ngap_regime=true\nstop_equity_pct=0\n')
        self.go(1, [100.0, 100.0], soxx_open=61.5)  # 횡보장: 갭 있어도 쉼
        self.assertEqual(eng.positions, [])
        self.go(2, [90.0, 90.0], soxx_open=61.5)  # 내리는 장: 갭 거래
        self.assertEqual([p.symbol for p in eng.positions], ["SOXL"])

    def test_regime_boundaries_and_live_config_cannot_turn_it_on(self):
        from laoer.config import ConfigError, _load_daytrade
        from laoer.daytrade.skill import regime_signal
        state = lambda tail: regime_signal(daily_rows("2026-12-14", [100.0] * 248 + tail), "2026-12-15")["state"]
        self.assertEqual((state([100.0, 104.0]), state([100.0, 102.0]), state([100.0, 96.0])), ("up", "side", "down"))
        with self.assertRaises(ConfigError):
            _load_daytrade({"enabled": True, "dry_run": False, "entry_mode": "none", "gap_follow": True, "gap_regime": True})


class GapTqqqTest(unittest.TestCase):
    """모의 gap_tqqq: 갭 없는 날 QQQ 전날 -2% 이하·200일선 위면 TQQQ 장부 전부 → 5거래일째 15:58, 갭 날엔 먼저 팔고 갭 거래."""
    setUp, make, at = EngineTest.setUp, EngineTest.make, EngineTest.at

    def day(self, i):  # DAYS[i] 를 오늘로: 달력·SOXX/QQQ 일봉(전날까지)
        prev, today, nxt = DAYS[i - 1], DAYS[i], DAYS[i + 1]
        z = lambda d, h: f"{d}T{h}:00Z"
        self.toss.calendar = {"previousBusinessDay": sess(prev, z(prev, "14:30"), z(prev, "21:00")),
                              "today": sess(today, z(today, "14:30"), z(today, "21:00")),
                              "nextBusinessDay": sess(nxt, z(nxt, "14:30"), z(nxt, "21:00"))}
        self.toss.candles = [{"timestamp": f"{today}T23:30:00+09:00", "openPrice": str(self.soxx_open)}]
        soxx = daily_rows(prev, [20 + 0.5 * i for i in range(80)])  # 오르는 중: MACD 위, 마지막 종가 59.5
        qqq = daily_rows(prev, [100.0] * 248 + self.qqq_tail)
        self.skill.gap_daily = lambda sym="SOXX": qqq if sym == "QQQ" else soxx
        return int(today[-2:])

    def go(self, i, h=9, m=31, s=5):
        d = self.day(i)
        self.at(et(9, 0, day=d))
        return self.at(et(h, m, s, day=d))

    def setup_eng(self):
        self.soxx_open, self.qqq_tail = 59.6, [110.0, 107.5]  # 갭 +0.17% (신호 없음) · QQQ 전날 -2.27%, 200일선(≈100.1) 위
        self.toss.prices.update({"SOXX": D("59.6"), "TQQQ": D("50"), "SOXL": D("30")})
        return self.make(extra='entry_mode="none"\ngap_follow=true\ngap_tqqq=true\nstop_equity_pct=0\n')

    def test_buys_whole_ledger_quiet_then_sells_day5_1558(self):
        eng = self.setup_eng()
        self.go(1)
        p = pos1(eng)
        self.assertEqual((p.symbol, p.qty, p.entry, p.stop, p.target), ("TQQQ", 88, D("50.10"), D("0"), D("0")))  # 4440×0.997÷50.10
        self.assertEqual(p.basis["holdFrom"], "2026-12-15")
        self.assertTrue(any("5거래일째 15:58" in t for t in self.cap.titles()))
        n = len(self.toss.calls)
        self.at(et(14, 0, day=15))
        self.assertEqual(len(self.toss.calls), n)  # 손절 없음: 산 뒤 가격 감시 안 함
        self.qqq_tail = [110.0, 100.0]  # 들고 있는 동안 온 신호는 무시 (연장·추가 매수 없음)
        for i in (2, 3):
            self.go(i)
            self.at(et(15, 59, day=int(DAYS[i][-2:])))
        self.make(extra='entry_mode="none"\ngap_follow=true\ngap_tqqq=true\nstop_equity_pct=0\n')  # 보유 중 재시작
        eng = self.eng
        self.go(4)
        self.at(et(15, 59, day=18))
        self.assertEqual([p.symbol for p in eng.positions], ["TQQQ"])  # 4일째는 안 판다
        self.toss.prices["TQQQ"] = D("55")
        self.go(5)
        self.assertEqual(datetime.fromisoformat(pos1(eng).flat_by), et(15, 58, day=21))
        self.at(et(15, 57, 55, day=21))
        self.assertEqual(len(eng.positions), 1)
        self.at(et(15, 58, day=21))
        self.assertEqual(eng.positions, [])
        t = eng.ledger.trades[-1]
        self.assertEqual((t["symbol"], t["reason"], t["exit"]), ("TQQQ", "flat", "55.00"))
        self.assertEqual(len(eng.ledger.trades), 1)

    def test_gap_day_sells_tqqq_first_then_gap_uses_all_cash(self):
        eng = self.setup_eng()
        self.go(1)
        self.assertEqual(pos1(eng).symbol, "TQQQ")
        self.soxx_open = 61.5  # 전날 종가 59.5 대비 +3.4%, MACD 위 → SOXL
        self.toss.prices.update({"SOXX": D("61.5"), "TQQQ": D("52")})
        self.go(2)
        self.assertEqual([p.symbol for p in eng.positions], ["SOXL"])
        sold = eng.ledger.trades[-1]
        self.assertEqual((sold["symbol"], sold["reason"], sold["exit"]), ("TQQQ", "gapday", "52.00"))
        self.assertEqual(pos1(eng).qty, int(eng.ledger.equity() * D("0.997") / D("30.06")))  # TQQQ 판 돈까지 장부 전부
        self.assertEqual([e[0] for e in self.broker.entered], ["TQQQ", "SOXL"])  # 갭 날엔 TQQQ 새로 안 삼

    def test_missed_day5_close_sells_next_open_not_after_hours(self):
        eng = self.setup_eng()
        self.go(1)
        for i in (2, 3, 4):
            self.go(i)
        self.go(5)
        self.at(et(16, 30, day=21))  # 15:58 을 놓치고 마감 뒤에 깸
        self.assertEqual(len(eng.positions), 1)
        self.assertEqual(datetime.fromisoformat(pos1(eng).flat_by), et(9, 30, 10, day=22))
        self.toss.prices["TQQQ"] = D("51")
        self.go(6, 9, 30, 0)
        self.assertEqual(len(eng.positions), 1)
        self.at(et(9, 30, 10, day=22))
        self.assertEqual((eng.positions, eng.ledger.trades[-1]["exit"]), ([], "51.00"))

    def test_no_signal_no_buy(self):
        eng = self.setup_eng()
        self.qqq_tail = [110.0, 108.0]  # -1.8%
        self.go(1)
        self.assertEqual(eng.positions, [])
        self.assertEqual(eng.state["day"]["tqqq"]["buy"], False)

    def test_signal_boundary_and_200_day_filter(self):
        from laoer.daytrade.skill import tqqq_signal
        rows = lambda tail: daily_rows("2026-12-14", [100.0] * 248 + tail)
        self.assertTrue(tqqq_signal(rows([110.0, 107.8]), "2026-12-15")["buy"])        # -2.0% 경계 포함
        self.assertFalse(tqqq_signal(rows([110.0, 107.9]), "2026-12-15")["buy"])       # -1.9%
        self.assertFalse(tqqq_signal(rows([100.0, 98.0]), "2026-12-15")["buy"])        # -2% 지만 200일 평균(≈100) 아래
        self.assertEqual(tqqq_signal(rows([110.0, 107.8]) + [("2026-12-15", 1.0, 1.0)], "2026-12-15")["prevDate"], "2026-12-14")
        with self.assertRaises(ValueError):
            tqqq_signal(rows([1.0])[-150:], "2026-12-15")

    def test_live_config_cannot_turn_it_on(self):
        from laoer.config import ConfigError, _load_daytrade
        with self.assertRaises(ConfigError):
            _load_daytrade({"enabled": True, "dry_run": False, "entry_mode": "none", "gap_follow": True, "gap_tqqq": True})
        self.assertFalse(self.make(extra='entry_mode="none"\ngap_follow=true\n').dt.gap_tqqq)  # 기본 꺼짐
