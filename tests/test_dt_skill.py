import json
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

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
        out = {"checked": "x", "moves": [], "items": [{"ticker": "TSLA", "title": "t", "tags": ["earnings"]}], "notes": []}
        run = FakeRunner(json.dumps(out), 0)
        self.assertEqual(Skill(self.wd, runner=run).news("tsla"), out["items"])
        args = run.calls[0]["args"]
        self.assertIn("--no-sec", args)
        self.assertNotIn("--user-agent", args)
        self.assertEqual(args[args.index("--tickers") + 1], "TSLA")
        self.assertEqual(run.calls[0]["timeout"], 8)  # 짧은 타임아웃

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

    def test_exit_plan_min_volume_moves_trigger_returns_none(self):
        # with --min-volume-x 1 the 10:10 bar is too thin; the trigger moves to 10:35 (SKILL.md reel)
        hit = Hit("TSLA", datetime(2026, 10, 19, 10, 15, tzinfo=ET4), Decimal("364.18"), Decimal("362.18"),
                  Decimal("354.47"))
        sk = Skill(self.wd, clock=at_et(2026, 10, 19, 10, 40),
                   offline={"entry": FIX / "trader-entry" / "TSLA-2026-10-19-5m.json"})
        self.assertIsNone(sk.exit_plan(hit, "or-mid", "2R", 1.0))
        p = sk.exit_plan(hit, "or-mid", "2R", 0.5)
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
