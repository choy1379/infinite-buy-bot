import json
import subprocess
import tempfile
import unittest
from dataclasses import replace
from unittest import mock
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from laoer.daytrade.journal import public_text
from laoer.daytrade.skill import ExitPlan, Hit, Limits, Skill, SkillError

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / "vendor" / "day-trader-skill"
FIX = VENDOR / "tests" / "fixtures"
ET4 = timezone(timedelta(hours=-4))

LIMITS = Limits(max_loss_per_trade=Decimal("50"), max_daily_loss=Decimal("150"), max_trades_per_day=3,
                max_order_usd=Decimal("4000"), max_position_pct=75, cash_buffer_pct=10)


def at_et(y, mo, d, h, mi):
    """A fixed clock at a New York (EDT) wall time."""
    return lambda: datetime(y, mo, d, h, mi, tzinfo=ET4)


class FakeRunner:
    """Stands in for subprocess.run: records argv/cwd and answers like the script would."""

    def __init__(self, stdout="", returncode=0, stderr=""):
        self.stdout, self.returncode, self.stderr = stdout, returncode, stderr
        self.calls = []

    def __call__(self, args, cwd=None, **kw):
        self.calls.append({"args": list(args), "cwd": cwd, "timeout": kw.get("timeout")})
        return subprocess.CompletedProcess(args, self.returncode, self.stdout, self.stderr)


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.wd = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def tsla_plan(self):
        return ExitPlan("TSLA", Decimal("364.18"), Decimal("358.32"), Decimal("370.04"), Decimal("5.86"),
                        date="2026-10-19", entry_time="10:15 AM", stop_rule="or_mid", target_r=1.0)


class TestAdapterWithFakeRunner(Base):
    def test_orb_hits_parses_in_skill_order(self):
        doc = {"mode": "orb", "as_of": "2026-10-19 10:15 ET", "hits": [
            {"symbol": "AAA", "setups": ["orb"], "price": 2.97, "at": "9:50 AM", "bar_start": "09:45",
             "bar_index": 3, "or_high": 2.96, "or_low": 2.9, "pct_over": 0.5},
            {"symbol": "BBB", "setups": ["orb"], "price": 364.18, "at": "10:15 AM", "bar_start": "10:10",
             "bar_index": 8, "or_high": 362.18, "or_low": 354.47, "pct_over": 0.55},
        ]}
        run = FakeRunner(json.dumps(doc))
        hits = Skill(self.wd, python="py", runner=run).orb_hits(["BBB", "AAA"])
        self.assertEqual([h.symbol for h in hits], ["AAA", "BBB"])
        self.assertEqual(hits[0], Hit("AAA", datetime(2026, 10, 19, 9, 50, tzinfo=ET4), Decimal("2.97"),
                                      Decimal("2.96"), Decimal("2.9")))
        self.assertEqual(hits[1].bar_end, datetime(2026, 10, 19, 10, 15, tzinfo=ET4))
        args = run.calls[0]["args"]
        self.assertEqual(args[0], "py")
        self.assertTrue(args[1].replace("\\", "/").endswith("trader-scanner/scan.py"))
        self.assertIn("orb", args)
        self.assertIn("--json", args)
        self.assertEqual(Path(run.calls[0]["cwd"]), self.wd)
        wl = args[args.index("--watchlist") + 1]
        self.assertEqual((self.wd / wl).read_text(encoding="utf-8").split(), ["BBB", "AAA"])

    def test_exit_plan_rejected_returns_none(self):
        run = FakeRunner("", 1, "exit.py: the stop $365.00 (your price) is at or above the entry $364.18\n")
        hit = Hit("TSLA", datetime(2026, 10, 19, 10, 15, tzinfo=ET4), Decimal("364.18"), Decimal("362.18"),
                  Decimal("354.47"))
        self.assertIsNone(Skill(self.wd, runner=run).exit_plan(hit, "or-mid", "2R", 0))

    def test_exit_plan_none_reasons(self):
        hit = Hit("TSLA", datetime(2026, 10, 19, 10, 15, tzinfo=ET4), Decimal("364.18"), Decimal("362.18"),
                  Decimal("354.47"))
        cases = [  # (runner 출력, min_volume_x, 공개되는 분류)
            (("", 1, "exit.py: the stop $365.00 (your price) is at or above the entry $364.18"), 0, "계획 거부 · 손절이 진입가 이상"),
            (("", 1, "exit.py: the stop is $0.10 under the entry, less than 0.05% of the price: too tight to survive"), 0, "계획 거부 · 손절 폭 너무 좁음"),
            (("", 1, "exit.py: the entry at 3:56 PM is at or after your flat-by 15:55"), 0, "계획 거부 · 정리 시각 이후"),
            (("", 1, "exit.py: something new $12.34"), 0, "계획 거부 · 기타"),
            (('{"status": "waiting", "reason": "last close $364.18 (10:10 bar), $1.00 under the range high"}', 1, ""), 1, "진입 미발동 · waiting · 고점 위 종가 없음"),
            (('{"status": "expired", "reason": "no close above the range high $365.00 by 15:30"}', 1, ""), 1, "진입 미발동 · expired · 마감까지 돌파 없음"),
            (('{"status": "triggered", "trigger": {"bar_index": 3, "bar_start": "09:45"}}', 0, ""), 1, "첫 돌파 봉 아님"),
            (('{"status": "triggered", "trigger": {"bar_index": 20, "bar_start": "11:10"}}', 0, ""), 1, "돌파 봉 다름"),
        ]
        for out, mvx, want in cases:
            sk = Skill(self.wd, runner=FakeRunner(*out))
            sk._bar_volume_x = lambda *a: None
            self.assertIsNone(sk.exit_plan(hit, "or-mid", "2R", mvx))
            pub = public_text(sk.rejected_reason)
            self.assertEqual(pub, "스킬 진입 조건 미달 · " + want)
            self.assertLessEqual(len(pub), 60)
            self.assertNotIn("$", pub)

    def test_rvol_vs_same_slot_history(self):
        """RVOL = 돌파 봉 거래량 ÷ 지난 N세션 같은 시각 봉 평균. 기록이 80% 미만이면 None, 미달이면 거절."""
        import types
        hit = Hit("TSLA", datetime(2026, 10, 19, 10, 15, tzinfo=ET4), Decimal("364.18"), Decimal("362.18"), Decimal("354.47"))
        bar = 8  # 10:15 끝 = 10:10 봉 = 슬롯 8
        days = {"2026-10-%02d" % d: {bar: {"v": 100}} for d in range(12, 17)}
        days["2026-10-19"] = {bar: {"v": 250}}
        tm = types.SimpleNamespace(fetch_chart=lambda s: {}, chart_result=lambda *a: {}, parse_bars=lambda *a: (0, [], 0),
                                   split_sessions=lambda b: days)
        sk = Skill(self.wd, runner=FakeRunner("", 1))
        sk._bar_volume_x = lambda *a: 1.0  # 첫 돌파 봉 확인 통과
        with mock.patch("laoer.daytrade.skill._timemachine", return_value=tm):
            self.assertEqual(sk._rvol(hit, bar, 5), 2.5)
            self.assertIsNone(sk._rvol(hit, bar, 10))  # 5세션뿐 -> 10세션의 80% 미만
            self.assertIsNone(sk._rvol(hit, bar + 1, 5))  # 그 시각 봉 없음
            self.assertIsNone(sk.exit_plan(hit, "or-mid", "2R", 3.0, rvol_days=5))  # 2.5 < 3
            self.assertEqual(sk.rejected_volume_x, 2.5)
            sk._bar_volume_x = lambda *a: None  # 첫 돌파 봉이 아니면 RVOL 이 높아도 거절
            self.assertIsNone(sk.exit_plan(hit, "or-mid", "2R", 1.0, rvol_days=5))
            self.assertIn("첫 돌파", sk.rejected_reason)

    def test_risk_check_block_reasons(self):
        out = {"results": [{"index": 1, "symbol": "TSLA", "verdict": "BLOCK", "reasons": [
            "loss: 9 shares x 5.86 risk a share = $52.74 at the stop, over your $50 max loss per trade"]}],
            "pass": 0, "block": 1}
        run = FakeRunner(json.dumps(out), 1)
        ok, reasons = Skill(self.wd, runner=run).risk_check(self.tsla_plan(), 9, LIMITS)
        self.assertFalse(ok)
        self.assertEqual(len(reasons), 1)
        self.assertTrue(reasons[0].startswith("loss:"))
        cfg = json.loads((self.wd / "trader" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["max_loss_per_trade_usd"], 50)
        self.assertEqual(cfg["max_daily_loss_usd"], 150)
        self.assertEqual(cfg["max_trades_per_day"], 3)
        self.assertEqual(cfg["max_order_usd"], 4000)
        self.assertEqual(cfg["max_position_pct"], 75)
        self.assertEqual(cfg["cash_buffer_pct"], 10)
        order = json.loads((self.wd / "trader" / "orders.json").read_text(encoding="utf-8"))["orders"][0]
        self.assertEqual((order["qty"], order["stop_loss_stop_price"], order["take_profit_limit_price"]),
                         ("9", "358.32", "370.04"))

    def test_risk_check_pass(self):
        out = {"results": [{"verdict": "PASS", "reasons": []}], "pass": 1, "block": 0}
        ok, reasons = Skill(self.wd, runner=FakeRunner(json.dumps(out))).risk_check(self.tsla_plan(), 8, LIMITS)
        self.assertEqual((ok, reasons), (True, []))

    def test_nonzero_without_json_raises_skill_error(self):
        run = FakeRunner("", 1, "scan.py: It is 9:40 AM ET: the 15-minute opening range runs 9:30 to 9:45\n")
        with self.assertRaises(SkillError) as cm:
            Skill(self.wd, runner=run).orb_hits(["TSLA"])
        self.assertIn("opening range", str(cm.exception))

    def test_news_never_uses_sec(self):
        out = {"checked": "x", "moves": [], "items": [{"ticker": "TSLA", "title": "Tesla earnings beat", "tags": ["earnings"]}], "notes": []}
        run = FakeRunner(json.dumps(out), 0)
        self.assertEqual(Skill(self.wd, runner=run).news("tsla"), out["items"])
        args = run.calls[0]["args"]
        self.assertIn("--no-sec", args)
        self.assertNotIn("--user-agent", args)
        self.assertEqual(args[args.index("--tickers") + 1], "TSLA")
        self.assertEqual(run.calls[0]["timeout"], 8)  # 짧은 타임아웃

    def test_news_earnings_only_in_summary_is_untagged(self):
        out = {"checked": "x", "moves": [], "notes": [], "items": [
            {"ticker": "TSLA", "title": "Tesla opens a plant", "summary": "Earnings are due.", "tags": ["earnings", "halt"]},
            {"ticker": "TSLA", "title": "Q3 Results are in", "tags": ["earnings"]}]}
        items = Skill(self.wd, runner=FakeRunner(json.dumps(out), 0)).news("TSLA")
        self.assertEqual([it["tags"] for it in items], [["halt"], ["earnings"]])

    def test_news_yahoo_failure_raises(self):
        out = {"checked": "x", "moves": [], "items": [], "notes": ["headlines for TSLA: could not reach ..."]}
        with self.assertRaises(SkillError):
            Skill(self.wd, runner=FakeRunner(json.dumps(out), 1)).news("TSLA")
        with self.assertRaises(SkillError):  # JSON 없는 오류
            Skill(self.wd, runner=FakeRunner("", 2, "boom")).news("TSLA")

    def test_replay_rule_atr_has_no_history(self):
        run = FakeRunner("{}")
        self.assertEqual(Skill(self.wd, runner=run).replay_rule(
            {"stop": "atr:1", "target": "2R", "min_volume_x": 0}, ["TSLA"]), (0.0, 0))
        self.assertEqual(run.calls, [])


class TestRealScriptsOffline(Base):
    def test_offline_fixture_orb(self):
        sk = Skill(self.wd, clock=at_et(2026, 10, 20, 10, 1),
                   offline={"scan": FIX / "trader-scanner" / "TSLA-5m-live-2026-10-20-1001.json"})
        hits = sk.orb_hits(["TSLA"])
        self.assertGreaterEqual(len(hits), 1)
        self.assertEqual(hits[0].symbol, "TSLA")
        self.assertEqual(hits[0].bar_end, datetime(2026, 10, 20, 10, 0, tzinfo=ET4))
        self.assertEqual((hits[0].close, hits[0].range_high), (Decimal("370.58"), Decimal("370.49")))

    def test_write_state_roundtrip_read_by_check(self):
        sk = Skill(self.wd, clock=at_et(2026, 10, 19, 10, 15))
        entries = [{"symbol": s, "qty": 1, "max_loss": Decimal("10")} for s in ("AAA", "BBB", "CCC")]
        sk.write_state(entries, [], Decimal("5000"), {"TSLA": Decimal("364.18")})
        broker = json.loads((self.wd / "trader" / "state" / "broker.json").read_text(encoding="utf-8"))
        self.assertEqual([r["date"] for r in broker["orders"]], ["2026-10-19"] * 3)
        ok, reasons = sk.risk_check(self.tsla_plan(), 1, LIMITS)
        self.assertFalse(ok)
        self.assertTrue(any(r.startswith("trades:") for r in reasons), reasons)
        # two entries: the same order passes
        sk.write_state(entries[:2], [], Decimal("5000"), {"TSLA": Decimal("364.18")})
        self.assertEqual(sk.risk_check(self.tsla_plan(), 1, LIMITS), (True, []))

    def test_write_state_portfolio_and_prices(self):
        sk = Skill(self.wd, clock=at_et(2026, 10, 19, 10, 15))
        sk.write_state([], [{"symbol": "NVDA", "qty": 4, "entry": Decimal("180.50")}], Decimal("1234.56"),
                       {"NVDA": Decimal("181")})
        pf = json.loads((self.wd / "trader" / "portfolio.json").read_text(encoding="utf-8"))
        self.assertEqual(pf["cash"], 1234.56)
        self.assertEqual(pf["positions"][0]["ticker"], "NVDA")
        self.assertEqual(pf["positions"][0]["shares"], 4)
        self.assertEqual(pf["positions"][0]["lots"][0]["cost"], 722.0)
        pr = json.loads((self.wd / "trader" / "prices.json").read_text(encoding="utf-8"))
        self.assertEqual(pr["prices"], {"NVDA": 181.0})
        self.assertEqual(pr["as_of"], "2026-10-19T14:15:00Z")

    def test_exit_plan_real(self):
        hit = Hit("TSLA", datetime(2026, 10, 19, 10, 15, tzinfo=ET4), Decimal("364.18"), Decimal("362.18"),
                  Decimal("354.47"))
        p = Skill(self.wd, clock=at_et(2026, 10, 19, 10, 15),
                  offline={"entry": FIX / "trader-entry" / "TSLA-2026-10-19-5m.json"}).exit_plan(hit, "or-mid", "1R", 0)
        self.assertEqual((p.symbol, p.entry, p.stop, p.target, p.risk_per_share),
                         ("TSLA", Decimal("364.18"), Decimal("358.32"), Decimal("370.04"), Decimal("5.86")))
        self.assertEqual((p.date, p.entry_time), ("2026-10-19", "10:15 AM"))
        self.assertGreater(p.volume_x, 0)  # 거래량 조건을 안 써도 journal 용 배수는 읽는다

    def test_exit_plan_retest_known_volume_half_r(self):
        # 되돌림 진입: 거래량 확인은 엔진이 끝냄 → entry check 없이 스킬 exit 가 0.5R 목표로 계획 (min 1.5배여도 거절 안 함)
        hit = Hit("TSLA", datetime(2026, 10, 19, 10, 40, tzinfo=ET4), Decimal("364.18"), Decimal("362.18"),
                  Decimal("354.47"), known_vx=1.8)
        p = Skill(self.wd, clock=at_et(2026, 10, 19, 10, 40), offline={"entry": Path("/nonexistent")}).exit_plan(
            hit, "or-mid", "0.5R", 1.5)
        self.assertEqual((p.stop, p.target, p.volume_x), (Decimal("358.32"), Decimal("367.11"), 1.8))

    def test_exit_plan_min_volume_moves_trigger_returns_none(self):
        # with --min-volume-x 1 the 10:10 bar is too thin; the trigger moves to 10:35 (SKILL.md reel)
        hit = Hit("TSLA", datetime(2026, 10, 19, 10, 15, tzinfo=ET4), Decimal("364.18"), Decimal("362.18"),
                  Decimal("354.47"))
        sk = Skill(self.wd, clock=at_et(2026, 10, 19, 10, 40),
                   offline={"entry": FIX / "trader-entry" / "TSLA-2026-10-19-5m.json"})
        self.assertIsNone(sk.exit_plan(hit, "or-mid", "2R", 1.0))
        self.assertAlmostEqual(sk.rejected_volume_x, 0.6, places=1)  # 거래량에 걸린 배수 (journal·'샀다면'용)
        for _ in range(3):  # 한 봉에 3번까지만 배수를 더 읽는다 (뒤 후보가 늦지 않게)
            sk.exit_plan(hit, "or-mid", "2R", 1.0)
        self.assertIsNone(sk.rejected_volume_x)
        p = sk.exit_plan(hit, "or-mid", "2R", 0.5)
        self.assertIsNone(sk.rejected_volume_x)
        self.assertIsNotNone(p)
        self.assertGreaterEqual(p.volume_x, 0.5)  # 진입 근거에 남길 돌파 봉 거래량 배수

    def test_size_real(self):
        sk = Skill(self.wd, clock=at_et(2026, 10, 19, 10, 15))
        self.assertEqual(sk.size(self.tsla_plan(), Decimal("5000"), LIMITS), 8)
        half = Limits(Decimal("25"), Decimal("150"), 3, Decimal("4000"), 75, 10)
        self.assertEqual(sk.size(self.tsla_plan(), Decimal("5000"), half), 4)
        wide = ExitPlan("TSLA", Decimal("364.18"), Decimal("300.00"), Decimal("500"), Decimal("64.18"),
                        date="2026-10-19", entry_time="10:15 AM")
        self.assertEqual(sk.size(wide, Decimal("5000"), LIMITS), 0)
        # 다른 종목을 들고 있어 현금 $1,000 만 남음: 계좌 $5,000 의 10% 여유를 빼면 $500 → 1주
        self.assertEqual(sk.size(self.tsla_plan(), Decimal("1000"), LIMITS, budget=Decimal("5000")), 1)

    def test_half_r_target_needs_min_reward_risk_off(self):
        plan = ExitPlan("TSLA", Decimal("364.18"), Decimal("358.32"), Decimal("367.11"), Decimal("5.86"),
                        date="2026-10-19", entry_time="10:15 AM")
        sk = Skill(self.wd, clock=at_et(2026, 10, 19, 10, 15))
        sk.write_state([], [], Decimal("5000"), {"TSLA": Decimal("364.18")})
        self.assertEqual(sk.size(plan, Decimal("5000"), LIMITS), 0)
        self.assertIn("reward:risk 0.50", sk.refusal)
        self.assertFalse(sk.risk_check(plan, 8, LIMITS)[0])
        off = replace(LIMITS, min_reward_risk=0)
        self.assertEqual(sk.size(plan, Decimal("5000"), off), 8)  # 거래당 $50 손실 한도는 그대로
        self.assertEqual(sk.risk_check(plan, 8, off), (True, []))
        self.assertFalse(sk.risk_check(plan, 9, off)[0])

    def test_timemachine_real(self):
        sk = Skill(self.wd, clock=at_et(2026, 10, 19, 10, 49),
                   offline={"timemachine": FIX / "trader-timemachine" / "TSLA-60d5m.json.gz"})
        verdict = sk.timemachine(self.tsla_plan())
        self.assertTrue(verdict.startswith("Close to a coin flip"), verdict)

    def test_replay_rule_real(self):
        sk = Skill(self.wd, clock=at_et(2026, 10, 19, 10, 49),
                   offline={"timemachine": FIX / "trader-timemachine" / "TSLA-60d5m.json.gz"})
        mean_r, n = sk.replay_rule({"stop": "or-mid", "target": "2R", "min_volume_x": 0}, ["TSLA"])
        self.assertEqual(n, 33)
        self.assertAlmostEqual(mean_r, -0.168, places=2)
        mean2, n2 = sk.replay_rule({"stop": "or-mid", "target": "2R", "min_volume_x": 0}, ["TSLA", "TSLA"])
        self.assertEqual(n2, 66)
        self.assertAlmostEqual(mean2, mean_r, places=6)
        _, n_short = sk.replay_rule({"stop": "or-mid", "target": "2R", "min_volume_x": 0}, ["TSLA"], days=20)
        self.assertLess(n_short, n)

    def test_news_offline(self):
        sk = Skill(self.wd, clock=at_et(2026, 10, 19, 10, 15), offline={"news": FIX / "trader-news"})
        items = sk.news("TSLA")
        self.assertTrue(items)
        self.assertTrue(any("earnings" in it["tags"] for it in items))  # 픽스처 10/19 아침 실적 헤드라인
        self.assertFalse(any(it.get("kind") == "filing" for it in items))


class TestTimeout(Base):
    class Rec:
        def __init__(self, raise_timeout=False):
            self.timeouts, self.raise_timeout = [], raise_timeout

        def __call__(self, args, cwd=None, timeout=None, **kw):
            self.timeouts.append(timeout)
            if self.raise_timeout:
                raise subprocess.TimeoutExpired(args, timeout)
            return subprocess.CompletedProcess(args, 0, json.dumps({"mode": "orb", "as_of": "2026-10-19", "hits": []}), "")

    def test_default_timeout_180(self):
        run = self.Rec()
        Skill(self.wd, python="py", runner=run).orb_hits(["AAA"])
        self.assertEqual(run.timeouts, [180])

    def test_replay_and_daily_get_longer_timeouts(self):
        from laoer.daytrade import skill as sk
        run = self.Rec()
        s = Skill(self.wd, python="py", runner=run, clock=at_et(2026, 10, 19, 17, 0))
        s.daily_watchlist()
        s.replay_rule({"stop": "or-mid", "target": "2R"}, ["AAA"])
        self.assertEqual(run.timeouts[0], sk.WATCHLIST_TIMEOUT)
        self.assertGreaterEqual(sk.WATCHLIST_TIMEOUT, 600)
        self.assertTrue(all(t == sk.REPLAY_TIMEOUT for t in run.timeouts[1:]))
        self.assertEqual(sk.REPLAY_TIMEOUT, 1800)

    def test_timeout_is_skill_error(self):
        with self.assertRaises(SkillError) as cm:
            Skill(self.wd, python="py", runner=self.Rec(raise_timeout=True)).orb_hits(["AAA"])
        self.assertIn("시간 초과", str(cm.exception))


if __name__ == "__main__":
    unittest.main()


class TestWhatIf(Base):
    """건너뛴 후보 '샀다면': 그날 실제 5분봉으로 trader-timemachine history 재현과 같은 규칙."""

    def _chart(self, bars):
        start = int(datetime(2026, 12, 15, 14, 30, tzinfo=timezone.utc).timestamp())  # 9:30 EST
        q = {k: [b[i] for b in bars] for i, k in enumerate(("open", "high", "low", "close"))}
        doc = {"chart": {"result": [{"meta": {"symbol": "XYZ", "dataGranularity": "5m"},
                                     "timestamp": [start + 300 * i for i in range(len(bars))],
                                     "indicators": {"quote": [{**q, "volume": [1000] * len(bars)}]}}]}}
        p = self.wd / "XYZ-60d5m.json"
        p.write_text(json.dumps(doc), encoding="utf-8")
        return Skill(self.wd, clock=lambda: datetime(2026, 12, 15, 21, 5, tzinfo=timezone.utc), offline={"timemachine": p})

    def _bars(self, path):
        bars = [(100, 101, 99, 100)] * 3 + [(100, 100.5, 99.8, 100.2)] * 2 + [(100.2, 101.6, 100.1, 101.5)]
        bars += path
        return bars + [(101.4, 101.6, 101.2, 101.4)] * (78 - len(bars))

    def test_target_first(self):
        # OR 101/99 → or-mid 손절 100.00, 진입 101.5 × 1.002 = 101.70, 위험 1.70, 2R 목표 105.10
        sk = self._chart(self._bars([(101.5, 102, 101, 101.8)] * 4 + [(101.8, 105.2, 101.7, 105)]))
        w = sk.whatif("XYZ", "2026-12-15", "09:55", "or-mid", 2.0, Decimal("0.2"))
        self.assertEqual(w, {"exit_reason": "target", "exit_time": "10:25", "pnl_r": "2.00", "mae_r": "-0.41", "mfe_r": "2.00"})

    def test_flat_at_until_and_unknown_rules(self):
        sk = self._chart(self._bars([]))
        w = sk.whatif("XYZ", "2026-12-15", "09:55", "or-mid", 2.0, Decimal("0.2"))
        self.assertEqual((w["exit_reason"], w["exit_time"], w["pnl_r"]), ("flat", "15:55", "-0.18"))
        self.assertIsNone(sk.whatif("XYZ", "2026-12-15", "09:55", "atr:1", 2.0, Decimal("0.2")))  # atr 은 재현 규칙 없음
        self.assertIsNone(sk.whatif("XYZ", "2026-12-14", "09:55", "or-mid", 2.0, Decimal("0.2")))  # 그날 봉 없음

    def test_stop_wins_when_both_in_one_bar(self):
        sk = self._chart(self._bars([(101.5, 106, 99.9, 101)]))
        w = sk.whatif("XYZ", "2026-12-15", "09:55", "or-low", 2.0, Decimal("0.2"))
        self.assertIsNotNone(w)  # or-low 손절 99.00 은 안 닿음 → 목표 (101.70 + 2 × 2.70 = 107.10) 도 안 닿음
        self.assertEqual(w["exit_reason"], "flat")
        w = sk.whatif("XYZ", "2026-12-15", "09:55", "or-mid", 2.0, Decimal("0.2"))
        self.assertEqual((w["exit_reason"], w["pnl_r"], w["mae_r"]), ("stop", "-1.00", "-1.00"))


class RetestCheckTest(unittest.TestCase):
    """되돌림 진입 판정 (스킬 이탈, 순수 함수)."""

    def bars(self, *rest):
        b = lambda h, l, c, v=1000: {"h": h, "l": l, "c": c, "v": v}
        D = {0: b(99, 98, 98.5), 1: b(98.8, 98.2, 98.6), 2: b(98.9, 98.3, 98.7)}  # 범위 99/98, or-mid 98.50
        for i, x in enumerate(rest, 3):
            D[i] = b(*x)
        return D

    def test_enter_on_first_hold(self):
        from laoer.daytrade.skill import retest_check
        D = self.bars((100.1, 98.9, 100, 2000), (100.5, 99.5, 100.2), (100.1, 98.9, 100.0))
        self.assertEqual(retest_check(D, 4)[0], "wait")
        self.assertEqual(retest_check(D, 5), ("enter", 3, 2.0))
        self.assertEqual(retest_check(D, 3)[0], "wait")  # 첫 돌파 봉 자체는 아님

    def test_mid_touch_invalidates(self):
        from laoer.daytrade.skill import retest_check
        D = self.bars((100.1, 98.9, 100), (100.0, 98.5, 99.5), (100.1, 98.9, 100.0))
        self.assertEqual(retest_check(D, 5)[0], "done")  # 4번 봉 저가 98.50 = or-mid

    def test_missed_retest_is_late(self):
        from laoer.daytrade.skill import retest_check
        D = self.bars((100.1, 98.9, 100), (100.1, 98.9, 100.0), (100.3, 99.5, 100.2))
        self.assertEqual(retest_check(D, 5)[0], "done")  # 되돌림은 4번 봉이었다: 5번에서 사면 늦은 진입

    def test_bar_not_in_yet_waits(self):
        from laoer.daytrade.skill import retest_check
        D = self.bars((100.1, 98.9, 100), (100.5, 99.5, 100.2))
        self.assertEqual(retest_check(D, 5)[0], "wait")
        self.assertEqual(retest_check(self.bars(), 4)[0], "wait")  # 아직 돌파 없음


def lh(o, c, hi, lo):
    """마지막 1시간 시험용 오늘 5분봉 0~65 (모든 봉이 같은 고가·저가, 0번 시가 o, 65번 종가 c)."""
    return {i: {"o": o, "h": hi, "l": lo, "c": c, "v": 1000} for i in range(66)}


class LastHourPickTest(unittest.TestCase):
    def test_rules_match_backtest(self):
        from laoer.daytrade.skill import lasthour_pick
        up = lh(500, 501, 501, 500)
        bars = {"NVDA": lh(100, 103, 103.2, 99.5), "AMD": lh(100, 102.5, 102.6, 99.9),
                "LOW": lh(100, 101.9, 102, 99),        # +1.9% < 2%
                "FADE": lh(100, 103, 106, 99),         # 종가가 범위 위 25% 밖 (106 - 0.25*7 = 104.25)
                "HOLE": {k: v for k, v in lh(100, 110, 110, 99).items() if k != 62}}  # 60~65 봉 빠짐
        sym, sig = lasthour_pick(bars, up)
        self.assertEqual((sym, sig["high"], sig["low"], sig["close"]), ("NVDA", 103.2, 99.5, 103))
        self.assertAlmostEqual(sig["move"], 0.03)
        self.assertEqual(lasthour_pick({"BBB": lh(100, 103, 103, 99), "AAA": lh(100, 103, 103, 99)}, up)[0], "AAA")  # 같으면 이름 앞
        self.assertIsNone(lasthour_pick(bars, lh(500, 500, 501, 499)))  # QQQ 가 시가 위가 아님
        self.assertIsNone(lasthour_pick(bars, {}))
        self.assertIsNone(lasthour_pick({"LOW": bars["LOW"]}, up))
