import json
import os
import re
import tempfile
import unittest
from datetime import datetime, timedelta
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace

from laoer.config import ConfigError, KrtradeConfig, _load_krtrade
from laoer.daytrade import journal as J
from laoer.krtrade import engine as E
from laoer.krtrade import skill as S
from laoer.toss import TossError
from tests import test_dt_broker as dtb

ROOT = Path(__file__).resolve().parents[1]
DOWN = TossError(500, "x", "down")


def kt(**kw):
    base = dict(enabled=True, budget_krw=5_000_000, skill={}, dart_api_key="d", gap_follow=False, entry_mode="first")  # 시초 돌파 테스트
    base.update(kw)
    return KrtradeConfig(**base)


class Proc:
    def poll(self):
        return 0


class FakeSkill:
    def __init__(self, workdir):
        self.workdir = Path(workdir)
        self.prices = {}
        self.today = {"candidates": []}
        self.news_items = []
        self.news_error = None
        self.risk = (True, [], [])
        self.started = 0
        self.inputs = None

    def config(self):
        return S.krx.read_config(None)

    def write_inputs(self, cash, positions, orders):
        self.inputs = (cash, positions, orders)

    def start_today(self):
        self.started += 1
        return Proc()

    def read_today(self):
        return self.today

    def news(self, sym):
        if self.news_error:
            raise S.SkillError(self.news_error)
        return self.news_items

    def risk_again(self, d):
        return self.risk

    def price(self, sym):
        return self.prices.get(sym)


class Notes:
    def __init__(self):
        self.sent = []

    def send(self, m):
        self.sent.append(m)


def cand(**kw):
    c = {"symbol": "005930", "name": "삼성전자", "verdict": "PASS", "reasons": [], "warnings": [],
         "signal_time": "10:15", "signal_price": 72300, "age": 3, "dir": "trader-kr/today/005930",
         "plan": {"entry": 72300, "stop": 71700, "target": 73500, "target_r": 2.0, "stop_label": "범위 중간",
                  "flat_by": "15:15", "risk_per_share": 600},
         "size": {"qty": 50}, "sim": {"verdict": "목표 쪽으로 기웁니다"}}
    c.update(kw)
    return c


class KrEngineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = datetime(2026, 12, 16, 10, 16)  # 수요일, 한국 시간
        self.skill = FakeSkill(self.tmp.name)
        self.notes = Notes()
        self.eng = E.KrTrader(kt(), self.skill, self.notes, Path(self.tmp.name), clock=lambda: self.now)

    def tearDown(self):
        self.tmp.cleanup()

    def rows(self, path="journal.jsonl"):
        return J.read(Path(self.tmp.name) / "krtrade" / path)

    def run_scan(self, *cands):
        self.skill.today = {"candidates": list(cands)}
        self.eng.st["last_scan"] = None
        self.eng.tick()      # 스캔 시작
        return self.eng.tick()  # 결과 처리

    def test_ai_skip_opinion_does_not_block_or_delay_entry(self):
        import threading
        from laoer import aigate
        release, ran = threading.Event(), threading.Event()

        def ask(*a):
            release.wait(10)
            ran.set()
            return {"bull": "a", "bear": "b", "risk": "c", "conclusion": "약함", "decision": "skip"}

        self.eng.gate = aigate.Gate("kr", Path(self.tmp.name) / "krtrade", self.notes, ask=ask)
        self.skill.prices["005930"] = D("72310")
        self.run_scan(cand())
        self.assertFalse(ran.is_set())  # AI 가 답하기 전에 이미 샀다
        self.assertEqual(len(self.eng.st["positions"]), 1)
        release.set()
        for th in threading.enumerate():
            if th.name == "ai-005930":
                th.join(10)

    def test_locked_state_file_does_not_break_tick(self):
        def locked():
            raise PermissionError(5, "액세스가 거부되었습니다")

        real, self.eng.save = self.eng.save, locked
        self.assertEqual(self.eng.tick(), self.eng.kt.watch_sec)
        self.assertFalse(any("저장 실패" in m.title for m in self.notes.sent))  # 잠깐 막힌 것은 조용히
        self.now += timedelta(seconds=61)
        self.eng.tick()
        self.assertTrue(any("저장 실패" in m.title for m in self.notes.sent))
        self.eng.save = real
        self.eng.tick()
        self.assertNotIn("저장", self.eng._fails)

    def test_pass_enters_paper_then_stop_exit_counts_costs(self):
        self.skill.prices["005930"] = D("72310")   # 호가 사이 → 위 호가 72,400 으로 체결
        self.run_scan(cand())
        [pos] = self.eng.st["positions"]
        self.assertEqual(pos["entry"], 72400)
        self.assertTrue(pos["id"].startswith("KR-20261216-005930-"))
        self.assertEqual(self.eng.st["cash"], 5_000_000 - 72400 * 50 - int(72400 * 50 * 0.00015))
        self.assertTrue(self.notes.sent[-1].title.startswith("[국장·모의]"))
        self.skill.prices["005930"] = D("71650")
        self.eng.tick()
        self.assertEqual(self.eng.st["positions"], [])
        [t] = [r for r in self.rows() if r["kind"] == "trade"]
        fill = S.sell_fill(71650)   # 손절 시장가: 아래 호가 71,600
        c = S.krx.trade_costs(72400, fill, 50)
        self.assertEqual((t["exit_reason"], fill), ("stop", 71600))
        self.assertEqual(self.eng.st["closed"][0]["pnl"], (fill - 72400) * 50 - c["total"])
        self.assertLess(float(t["pnl_r"]), -1)   # 비용·밀림 포함이라 -1R 보다 나쁨
        self.assertTrue(c["sell_tax"] > 0)
        self.assertEqual(t["entry_evidence"]["bar"], "10:15")

    def test_target_and_flat_exits(self):
        self.skill.prices["005930"] = D("72300")
        self.run_scan(cand())
        self.skill.prices["005930"] = D("73600")
        self.eng.tick()
        self.assertEqual(self.eng.st["closed"][-1]["reason"], "target")
        self.skill.prices["000660"] = D("200000")
        self.run_scan(cand(symbol="000660", plan=dict(cand()["plan"], stop=198000, target=204000), size={"qty": 5}))
        self.assertEqual(len(self.eng.st["positions"]), 1)
        self.now = datetime(2026, 12, 16, 15, 15)
        self.eng.tick()
        self.assertEqual(self.eng.st["closed"][-1]["reason"], "flat")

    def test_rejections_are_logged_once_with_reason(self):
        self.skill.prices["005930"] = D("72300")
        self.run_scan(cand(verdict="BLOCK", reasons=["VI 발동 중"]))
        self.run_scan(cand(verdict="BLOCK", reasons=["VI 발동 중"]))
        self.run_scan(cand(symbol="111111", age=30))
        self.run_scan(cand(symbol="222222", sim={"verdict": "손절 쪽으로 기웁니다"}))
        self.run_scan(cand(symbol="333333", sim={"error": "세션 부족"}))
        self.skill.news_error = "DART_API_KEY 가 없습니다"
        self.run_scan(cand(symbol="444444"))
        self.skill.news_error = None
        self.skill.news_items = [{"hot": True, "report": "유상증자결정", "rcept_no": "1"}]
        self.run_scan(cand(symbol="555555"))
        self.skill.news_items = []
        self.skill.risk = (False, ["거래정지"], [])
        self.run_scan(cand(symbol="666666"))
        reasons = [r["reject_reason"] for r in self.rows()]
        self.assertEqual(len(reasons), 7)  # 같은 신호·같은 분류는 한 번
        for want in ("BLOCK: VI", "늦은 신호", "타임머신 손절 쪽", "타임머신 실패", "DART 확인 실패", "DART 주요 공시",
                     "위험 점검 다시 BLOCK: 거래정지"):
            self.assertTrue(any(x.startswith(want) for x in reasons), want)
        self.assertEqual(self.eng.st["positions"], [])

    def test_rejection_records_age_and_net_rr_or_none(self):
        self.run_scan(cand(symbol="111111", age=30, size={"qty": 50, "reward_risk_net": 1.62}))
        self.run_scan(cand(symbol="222222", age=None, plan={"target_r": 2.0}, size={}))
        a, b = self.rows()
        self.assertEqual((a["age_min"], a["rr_net"]), (30, 1.62))
        self.assertEqual((b["age_min"], b["rr_net"]), (None, None))  # 모르면 0 이 아니라 None
        pub = {x["symbol"]: x for x in J.public(self.rows())}
        self.assertEqual(pub["111111"]["rr_net"], 1.62)

    def test_rejection_keeps_zero_size_rr_net(self):
        self.run_scan(cand(symbol="333333", plan={"reward_risk_net": 1.9}, size={"reward_risk_net": 0}))
        self.run_scan(cand(symbol="444444", plan={"reward_risk_net": 1.9}, size={}))
        a, b = self.rows()
        self.assertEqual(a["rr_net"], 0)    # size 0 은 plan 값으로 넘어가지 않는다
        self.assertEqual(b["rr_net"], 1.9)  # size 에 없을 때만 plan

    def test_timemachine_numbers_are_journaled_without_prices(self):
        d = Path(self.tmp.name) / "trader-kr/today/005930"
        d.mkdir(parents=True)
        (d / "timemachine.json").write_text(json.dumps({
            "plan": {"date": "2026-12-16", "entry_time": "10:15", "entry": 72300},
            "mc": {"pool_sessions": 60, "replays": 10000, "r_at_target": 2.0, "p_target": 0.0103, "p_stop": 0.1518,
                   "p_neither": 0.8379, "median_close": 72000, "limits": [1, 2]},
            "history": {"rule": {"setup": "orb"}, "sessions": 120, "triggered": 66, "target": 12, "stop": 26, "close": 28,
                        "trades": [{"entry": 72300}]}}), encoding="utf-8")
        c = cand(sim={"verdict": "손절 쪽으로 기웁니다"})
        self.run_scan(c)
        [row] = J.public(self.rows())
        self.assertEqual(row["timemachine_stats"], {"sessions": 60, "replays": 10000, "r": 2.0, "p_target": 0.0103,
                         "p_stop": 0.1518, "p_neither": 0.8379,
                         "hist": {"sessions": 120, "triggered": 66, "target": 12, "stop": 26, "close": 28}})
        self.assertIsNone(self.eng._tm_stats(dict(c, signal_time="11:00")))   # 다른 신호의 파일
        self.assertIsNone(self.eng._tm_stats(dict(c, dir="trader-kr/today/none")))

    def test_whatif_rows_once_without_prices(self):
        calls = []

        def whatif(sym, date, at, label, r):
            calls.append(sym)
            if sym == "333333":
                raise S.SkillError("봉 없음")
            return S.replay([], None, at, label, r, {}) if not label else {"exit_reason": "target", "exit_time": "11:00", "pnl_r": "2.00"}
        self.skill.whatif = whatif
        plan = {"stop_label": "시가 범위 중간값", "target_r": 2.0, "stop": 70000}
        self.run_scan(cand(verdict="BLOCK", reasons=["VI"], plan=plan), cand(symbol="111111", verdict="확인 실패", plan=None),
                      cand(symbol="333333", verdict="BLOCK", reasons=["VI"], plan=plan))
        self.eng._whatif("2026-12-16")
        self.eng._whatif("2026-12-16")
        wi = [r for r in J.public(self.rows()) if r["kind"] == "whatif"]
        self.assertEqual([(r["symbol"], r["exit_reason"], r["pnl_r"]) for r in wi],
                         [("005930", "target", "2.00"), ("111111", "no_plan", None)])
        self.assertEqual(calls.count("005930"), 1)
        self.assertNotIn("70000", json.dumps(wi))

    def test_whatif_replay_rules(self):
        from krcommon import bars as kbars  # noqa: F401
        ses = S.krx.Session(S.krx.parse_day("2026-12-16"))
        t0 = S.krx.ts_of(ses.open_dt)

        def day(special):
            out = []
            for m in range(375):
                h, l, c = (10500, 9500, 10000) if m < 15 else (10650, 10450, 10600)
                h, l, c = special.get(m, (h, l, c))
                out.append({"t": t0 + 60 * m, "o": c, "h": h, "l": l, "c": c, "v": 1})
            return out
        run = lambda sp: S.replay(day(sp), ses, "09:20", "시가 범위 중간값", 2.0, {"flat_by": "15:15"})  # noqa: E731
        up, down = (11900, 10450, 11800), (10650, 9900, 10000)   # 진입 10,600 / 손절 10,000 / 목표 11,800
        self.assertEqual(run({})["exit_reason"], "flat")
        self.assertEqual((run({})["exit_time"], run({})["pnl_r"]), ("15:15", "0.00"))
        self.assertEqual(run({17: down})["exit_reason"], "flat")          # 신호 봉 안의 움직임은 진입 전
        self.assertEqual((run({20: up})["pnl_r"], run({20: up})["exit_time"]), ("2.00", "09:25"))
        self.assertEqual(run({20: down})["pnl_r"], "-1.00")
        self.assertEqual(run({20: up, 22: down})["exit_reason"], "target")  # 같은 5분봉: 1분봉으로 먼저 닿은 쪽
        self.assertEqual(run({20: (11900, 9900, 10000)})["exit_reason"], "stop")  # 못 가리면 손절
        self.assertEqual(S.replay([], ses, "09:20", None, 2.0, {}), {"exit_reason": "no_plan"})

    def test_no_scan_outside_entry_window_or_weekend(self):
        for t in (datetime(2026, 12, 16, 9, 10), datetime(2026, 12, 16, 14, 55), datetime(2026, 12, 19, 10, 0)):
            self.now = t
            self.eng.st["last_scan"] = None
            self.eng.tick()
        self.assertEqual(self.skill.started, 0)
        self.now = datetime(2026, 12, 16, 9, 15)
        self.eng.tick()
        self.assertEqual(self.skill.started, 1)

    def test_weekly_proposal_only_no_apply(self):
        self.now = datetime(2026, 12, 19, 10, 0)  # 토요일
        self.eng.tick()
        [p] = self.rows("proposals.jsonl")
        self.assertFalse(p["applied"])
        self.assertIsNone(p["proposal"])
        self.eng.tick()
        self.assertEqual(len(self.rows("proposals.jsonl")), 1)  # 한 주 한 번

    def test_public_state_has_no_money_and_is_separate(self):
        from laoer.dashboard import krtrade_public
        self.skill.prices["005930"] = D("72300")
        self.run_scan(cand(), cand(symbol="000660", name="SK하이닉스", verdict="주문 없음", reasons=["가격이 올라 손실 한도 초과: 60,000 > 50,000원"]),
                      cand(symbol="035720", name="카카오", verdict="BLOCK", reasons=["손실: 30주 x 위험 2,000원 = 손절 때 60,000, 거래당 최대 손실 50,000 초과",
                                                                        "손익비: 비용 뺀 손익비 1.20 가 최소 1.5 미만"]))
        pub = krtrade_public(Path(self.tmp.name), kt())
        text = json.dumps(pub, ensure_ascii=False)
        self.assertEqual((pub["market"], pub["entries"], pub["positions"][0]["symbol"]), ("KR", 1, "005930"))
        for leak in ("72,", "72300", "72400", "50,000", "qty", "cash", "5000000"):
            self.assertNotIn(leak, text)
        self.assertEqual(pub["skipped"][0]["reason"], "주문 없음")
        self.assertNotIn("risk", pub["skipped"][0])
        self.assertEqual((pub["skipped"][1]["reason"], pub["skipped"][1]["risk"]), ("BLOCK", ["손실", "손익비"]))  # 분류어만, 금액 없음
        for leak in ("60,000", "2,000", "30주", "1.20"):
            self.assertNotIn(leak, text)
        self.assertEqual({r["kind"] for r in pub["journal"]}, {"candidate"})  # 화면용 공개 journal (위 누출 검사에 같이 걸림)
        self.assertTrue(all("fill_price" not in r for r in pub["journal"]))
        self.assertEqual(pub["names"], {"005930": "삼성전자", "000660": "SK하이닉스", "035720": "카카오"})  # 화면 '이름(코드)'용
        # 엔진이 이름을 기억하기 전 기록은 오늘 스캔 폴더의 status.json 에서
        self.eng.st["names"] = {}
        self.eng.save()
        sd = Path(self.tmp.name) / "krtrade" / "trader-kr" / "today" / "035720"
        sd.mkdir(parents=True)
        (sd / "status.json").write_text(json.dumps({"035720": {"stock": {"name": "카카오"}}}), encoding="utf-8")
        self.assertEqual(krtrade_public(Path(self.tmp.name), kt())["names"], {"035720": "카카오"})
        self.assertIsNone(krtrade_public(Path(self.tmp.name), kt(enabled=False)))

    def test_holding_price_and_money_only_in_secret(self):
        from laoer.dashboard import decrypt, krtrade_public, krtrade_view, live_daytrade_fetcher
        sd = Path(self.tmp.name)
        self.skill.prices["005930"] = D("72300")
        self.run_scan(cand())
        self.skill.prices["005930"] = D("72900")
        self.eng.tick()
        v = krtrade_view(sd, kt())
        [p] = v["positions"]
        self.assertEqual((p["last"], p["entry"], p["qty"]), (72900, 72300, 50))
        self.assertEqual(v["equity"], self.eng.st["cash"] + 50 * 72900)
        self.assertNotIn("72900", json.dumps(krtrade_public(sd, kt())))
        dt = type("DT", (), {"enabled": True, "dry_run": True, "budget_usd": D(1), "max_trades_per_day": 1,
                             "max_daily_loss": D(1), "min_volume_x": D(0)})()
        live = live_daytrade_fetcher(sd, dt, "pw-12345678", kt())()
        box = live.pop("secret")
        self.assertNotIn("72900", json.dumps(live))
        self.assertEqual(json.loads(decrypt("pw-12345678", box))["krtrade"]["positions"][0]["last"], 72900)
        self.skill.prices["005930"] = D("73600")
        self.eng.tick()
        [t] = krtrade_view(sd, kt())["trades"]
        self.assertEqual((t["symbol"], t["name"], t["qty"], t["entry"], t["exit"], t["reason"]), ("005930", "삼성전자", 50, 72300, 73500, "target"))
        self.assertEqual(t["pnl"], self.eng.st["closed"][-1]["pnl"])
        self.assertIsNone(krtrade_view(sd, kt(enabled=False)))

    def test_live_symbols_only_in_secret(self):
        """실전 종목·이름은 공개본에 없고 암호문(log)에만. kt 가 늦게 읽은 모의 설정이어도 엔진 파일 기준."""
        from laoer.dashboard import krtrade_public, krtrade_view
        sd = Path(self.tmp.name)
        d, day = sd / "krtrade", "2027-01-04"
        d.mkdir(parents=True, exist_ok=True)
        eng = {"mode": "live", "day": day, "cash": 0, "names": {"900001": "비밀보유", "900002": "비밀매도"},
               "positions": [{"symbol": "900001", "name": "비밀보유", "qty": 1, "entry": 100, "live": True}],
               "closed": [{"date": day, "symbol": "900002", "reason": "flat"}],
               "orders": [{"date": day, "symbol": s, "kind": "entry", "paper": False} for s in ("900001", "900002")],
               "gap": {"date": day, "gapPct": "2.00", "side": "위", "symbol": "900001", "level": 1}}
        rows = [{"kind": "trade", "paper": False, "date": day, "symbol": "900002", "entry_time": "09:01", "pnl_r": "1.00"},
                {"kind": "candidate", "paper": True, "date": "2027-01-01", "symbol": "900003", "reject_reason": "x"}]
        (d / "journal.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        leaks = ("900001", "900002", "비밀")
        for mode in ("live", "paper"):  # paper = 판 뒤 같은 날 모의로 바꿈
            if mode == "paper":
                eng.update(mode="paper", positions=[])
                eng["closed"].append({"date": day, "symbol": "900001", "reason": "flat"})
            (d / "engine.json").write_text(json.dumps(eng, ensure_ascii=False), encoding="utf-8")
            pub = krtrade_public(sd, kt())
            for leak in leaks:
                self.assertNotIn(leak, json.dumps(pub, ensure_ascii=False), mode)
            self.assertEqual((pub["paper"], pub["entries"], pub["gap"]["symbol"]), (mode == "paper", 0, None))
            self.assertEqual([r["symbol"] for r in pub["journal"]], ["900003"])  # 모의 줄은 그대로
            log = krtrade_view(sd, kt())["log"]
            self.assertEqual(log["gap"]["symbol"], "900001")
            self.assertIn("900002", [r["symbol"] for r in log["journal"]])
            self.assertEqual(log["names"]["900002"], "비밀매도")
            if mode == "live":
                self.assertEqual(log["positions"][0]["name"], "비밀보유")
        # 직접 팔아 orphans 로 빠지고 날이 바뀐 뒤 (주문·거래 줄 없음), TECL 봇의 kt 는 아직 실전 설정
        eng.update(orders=[], closed=[], orphans=[{"date": day, "symbol": "900001", "live": True}])
        (d / "engine.json").write_text(json.dumps(eng, ensure_ascii=False), encoding="utf-8")
        pub = krtrade_public(sd, kt(live_orders=True, live_budget_krw=1))
        self.assertEqual((pub["paper"], pub["gap"]["symbol"]), (True, None))  # 상태 파일의 모드가 기준

    def test_live_holding_not_public(self):
        from laoer.dashboard import krtrade_public, krtrade_view
        sd = Path(self.tmp.name)
        self.skill.prices["005930"] = D("72300")
        self.run_scan(cand())
        self.eng.st["mode"] = "live"      # 설정을 옛날에 읽은 프로세스여도 장부가 실전이면 숨김
        self.eng.st["gap"] = {"date": self.eng.st["day"], "gapPct": "1.60", "side": "long", "symbol": "005930"}
        self.eng.save()
        with (sd / "krtrade" / "journal.jsonl").open("a", encoding="utf-8") as f:   # 실전 거래 줄
            f.write(json.dumps({"kind": "trade", "paper": False, "date": self.eng.st["day"], "symbol": "233740"}) + "\n")
        pub = krtrade_public(sd, kt())
        self.assertEqual((pub["paper"], pub["entries"], pub["positions"], pub["closed"], pub["gap"]["gapPct"]), (False, 0, [], [], "1.60"))
        for leak in ("233740", "삼성전자"):
            self.assertNotIn(leak, json.dumps(pub, ensure_ascii=False))
        for leak in ("positions", "closed", "gap", "recaps", "ai"):
            self.assertNotIn("005930", json.dumps(pub[leak]))
        # 같은 날 모의로 끈 뒤: 오늘 실전 주문·청산·거래 줄은 계속 숨김
        self.eng.st["mode"] = "paper"
        held, self.eng.st["positions"] = self.eng.st["positions"], []  # 엔진은 보유가 없을 때만 모드를 바꾼다
        self.eng.st["orders"].append({"date": self.eng.st["day"], "kind": "entry", "symbol": "233740", "paper": False})
        self.eng.st["closed"].append({"date": self.eng.st["day"], "symbol": "233740", "reason": "time"})
        self.eng.save()
        off = krtrade_public(sd, kt())
        self.assertEqual((off["paper"], off["positions"], off["closed"]), (True, [], []))
        self.assertNotIn("233740", json.dumps(off, ensure_ascii=False))
        self.eng.st["mode"], self.eng.st["positions"] = "live", held
        self.eng.save()
        v = krtrade_view(sd, kt())
        self.assertEqual((v["entries"], v["positions"][0]["symbol"], "stop_rule" in v["positions"][0]), (2, "005930", True))

    def test_state_survives_restart(self):
        self.skill.prices["005930"] = D("72300")
        self.run_scan(cand())
        eng2 = E.KrTrader(kt(), self.skill, self.notes, Path(self.tmp.name), clock=lambda: self.now)
        self.assertEqual(eng2.st["positions"][0]["symbol"], "005930")


class PlanHeadTest(unittest.TestCase):
    def test_skill_errors_become_public_categories(self):
        from laoer.daytrade.journal import public_text
        from laoer.krtrade.engine import plan_head
        cases = {
            "exit.py: 목표가 330,500 가 오늘 상한가 318,500 보다 높아 닿을 수 없습니다. 목표를 낮추세요": "계획 없음 · 상한가 330,500 318,500",
            "exit.py: 손절이 진입가보다 5원 아래뿐입니다. 호가 2칸(10원) 또는": "계획 없음 · 손절 폭",
            "exit.py: or-mid 손절은 시가 범위(--or-high, --or-low)가 필요합니다": "계획 없음 · 범위 없음",
            "exit.py: 진입가는 0보다 커야 합니다": "계획 없음",
        }
        for err, want in cases.items():
            self.assertEqual(public_text(f"{plan_head(err)}: {err}"), want)


class KrVolumeTest(unittest.TestCase):
    """vendor today.py 를 합성 봉으로 실제 실행: 거래량 조건이 entry 까지 가고, 걸리면 배수와 함께 남는다."""

    def run_today(self, x):
        import subprocess
        import sys
        from krcommon import demo, krx
        with tempfile.TemporaryDirectory() as t:
            syn = demo.prepare(t)["SYN001"]
            krx.write_json(os.path.join(t, "status.json"), demo.status_doc(syn, demo.price_at(syn, "10:15")))
            cp = subprocess.run([sys.executable, str(ROOT / "laoer" / "krtrade" / "today_run.py"), x, "--offline", "bars",
                                 "--status", "status.json", "--now", "2026-10-28 10:15:30", "--replays", "300"],
                                cwd=t, capture_output=True, env={**os.environ, "PYTHONIOENCODING": "utf-8"}, timeout=180)
            self.assertEqual(cp.returncode, 0, cp.stderr.decode("utf-8", "replace"))
            doc = json.loads((Path(t) / "trader-kr" / "today.json").read_text(encoding="utf-8"))
            return doc["candidates"]

    def test_thin_breakout_is_rejected_with_multiple(self):
        [c] = self.run_today("50")
        self.assertEqual(c["verdict"], "거래량 미달")
        self.assertIsNotNone(J.vol_why(f"{c['verdict']}: {'; '.join(c['reasons'])}"))

    def test_enough_volume_still_passes(self):
        [c] = self.run_today("0.01")
        self.assertEqual(c["verdict"], "PASS")

    def test_start_today_and_config(self):
        calls = []
        for x in (1.5, 0):
            with tempfile.TemporaryDirectory() as t:
                s = S.KrSkill(Path(t), kt(min_volume_x=x), "i", "s", popen=lambda cmd, **kw: calls.append(cmd))
                s.start_today()
        self.assertTrue(calls[0][1].endswith("today_run.py"))
        self.assertEqual(calls[0][2], "1.5")
        self.assertTrue(calls[1][1].endswith("today_run.py"))  # 0 이어도 감싼다 (첫 체결 전 거래량 0 봉 버리기)
        self.assertEqual(calls[1][2], "0")
        self.assertEqual(_load_krtrade({"budget_krw": 1}).min_volume_x, 1.5)
        with self.assertRaises(ConfigError):
            _load_krtrade({"budget_krw": 1, "min_volume_x": -1})


def candle(ts, o, c, v=100):
    return {"timestamp": ts + ":00.000+09:00", "openPrice": str(o), "highPrice": str(max(o, c)), "lowPrice": str(min(o, c)),
            "closePrice": str(c), "volume": str(v)}


class KrGapTest(unittest.TestCase):
    """코스닥150 갭 따라가기 (2026-12-21 사용자 결정)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = datetime(2026, 12, 16, 9, 1, 5)
        self.skill = FakeSkill(self.tmp.name)
        self.bars = [candle("2026-12-15T15:29", 10000, 10000), candle("2026-12-15T15:30", 10000, 10000),
                     candle("2026-12-16T09:01", 10000, 10000, 0),  # 첫 체결 전: 전날 종가·거래량 0
                     candle("2026-12-16T09:02", 10200, 10210)]
        self.skill.bars_1m = lambda sym: list(reversed(self.bars))
        self.notes = Notes()
        self.eng = E.KrTrader(kt(gap_follow=True, entry_mode="none", gap_fade=False, gap_min_pct=1.5), self.skill, self.notes,
                              Path(self.tmp.name), clock=lambda: self.now)

    def tearDown(self):
        self.tmp.cleanup()

    def test_signal_skips_zero_volume_and_uses_prev_close(self):
        sig = E.gap_signal(list(reversed(self.bars)), "2026-12-16")
        self.assertEqual((sig["open"], sig["prevClose"]), (10200.0, 10000.0))
        self.assertIsNone(E.gap_signal(self.bars[:3], "2026-12-16"))  # 오늘 체결 아직 없음

    def test_gap_up_buys_leverage_all_cash_then_ref_stop(self):
        self.skill.prices = {"229200": D(10190), "233740": D(20000)}
        self.eng.tick()
        [p] = self.eng.st["positions"]
        self.assertEqual((p["symbol"], p["flat_by"], p["target"], p["ref"]["level"]), ("233740", "15:18", 0, 10100.0))
        self.assertEqual(p["qty"], 249)  # 500만원 ÷ (20,000 × 1.00015)
        self.assertEqual(self.skill.started, 0)  # 시초 돌파 스캔 안 함
        self.eng.tick()
        self.assertEqual(len(self.eng.st["positions"]), 1)  # 같은 날 두 번 안 삼
        self.skill.prices = {"229200": D(10100), "233740": D(19800)}  # 코스닥150 이 갭 절반 되돌림
        self.eng.tick()
        self.assertEqual(self.eng.st["positions"], [])
        [c] = self.eng.st["closed"]
        self.assertEqual(c["reason"], "stop")
        self.assertEqual(c["pnl"], 249 * (19800 - 20000) - 747 - 739)  # 수수료만, ETF 매도세 없음

    def test_day_summary_review_lines_after_stop(self):
        self.skill.prices = {"229200": D(10190), "233740": D(20000)}
        self.eng.tick()
        self.skill.prices = {"229200": D(10190), "233740": D(20400)}  # 장중 최고
        self.eng.tick()
        self.skill.prices = {"229200": D(10100), "233740": D(19800)}  # 갭 절반 되돌림 → 손절
        self.eng.tick()
        self.now = datetime(2026, 12, 16, 15, 40, 1)
        self.eng.tick()
        m = next(m for m in self.notes.sent if m.title.endswith("하루 정리"))
        [c] = self.eng.st["closed"]
        self.assertEqual((c["peak"], c["trough"]), (249 * 400, 249 * -200))
        self.assertEqual(m.lines[0], f"233740 stop {int(c['pnl']):+,}원 ({c['pnl_r']}R)")
        self.assertTrue(m.lines[1].startswith("최고 대비 되돌림: 장중 최고 +99,600원("))
        self.assertIn("→ 마감 -", m.lines[1])
        self.assertTrue(m.lines[2].startswith("손절선 근접: 장중 최저 -49,800원("))
        self.assertTrue(m.lines[3].startswith("체결 차이(신호 시점 가격 대비): 매수 +0.00% · 매도 "))

    def test_review_lines_today_example_and_regret_rules(self):
        base = {"symbol": "233740", "reason": "flat", "pnl": -3432, "pnl_r": "-0.19", "peak": 29000, "trough": -19000,
                "mfe_r": "1.59", "mae_r": "-1.06", "buy_slip": "0.10", "sell_slip": "-0.05"}
        got = E._review(base)
        self.assertEqual(got[1], "최고 대비 되돌림: 장중 최고 +29,000원(+1.59R) → 마감 -3,432원(-0.19R)")
        self.assertEqual(got[2], "손절선 근접: 장중 최저 -19,000원(-1.06R), 손절선까지 거리의 106%")
        self.assertEqual(got[3], "체결 차이(신호 시점 가격 대비): 매수 +0.10% · 매도 -0.05%")
        self.assertEqual(got[4], "아쉬운 점: 장중 최고 +1.59R 였으나 손실 마감 · 손절선 거리의 106%까지 내려감")
        calm = {**base, "pnl": 5000, "pnl_r": "0.10", "mfe_r": "0.50", "mae_r": "-0.20", "peak": 9000, "trough": -2000}
        self.assertEqual(len(E._review(calm)), 4)  # 아쉬운 점 없음
        self.assertIn("매도 체결 차이 -0.31%", E._review({**calm, "sell_slip": "-0.31"})[-1])
        self.assertEqual(len(E._review({k: v for k, v in base.items() if k != "peak"})), 1)  # 옛 기록

    def test_price_outage_warns_once_then_long_then_recovers_once(self):
        from datetime import timedelta
        self.skill.prices = {"229200": D(10190), "233740": D(20000)}
        self.eng.tick()
        boom = S.SkillError("토스증권 연결 실패")
        self.skill.price = lambda sym: (_ for _ in ()).throw(boom)
        n = len(self.notes.sent)
        for s in (0, 20, 40, 61, 90):
            self.now = datetime(2026, 12, 16, 14, 0, 22) + timedelta(seconds=s)
            self.eng.tick()
        got = [m.title for m in self.notes.sent[n:]]
        self.assertEqual(got, ["[국장] ⚠️ 시세 실패", "[국장] ⚠️ 토스 시세 1분 넘게 실패"])
        self.assertIn("토스 앱에서 직접 매도 검토", self.notes.sent[-1].lines[0])
        self.skill.price = lambda sym: {"229200": D(10190), "233740": D(20000)}[sym]
        self.now = datetime(2026, 12, 16, 14, 2, 5)
        self.eng.tick()
        self.eng.tick()
        self.assertEqual(self.notes.sent[-1].title, "[국장] ✅ 시세 복구")
        self.assertEqual(self.notes.sent[-1].lines, ["14:00:22 오류 → 14:02:05 복구, 감시 정상"])
        self.assertEqual(len(self.notes.sent), n + 3)  # 복구는 한 번만
        self.assertEqual(len(self.eng.st["positions"]), 1)  # 매매는 그대로

    def test_paper_flat_waits_for_price_then_sells(self):  # 모의는 체결가를 지어내지 않고 시세가 돌아온 바퀴에 판다
        self.skill.prices = {"229200": D(10190), "233740": D(20000)}
        self.eng.tick()
        self.now = datetime(2026, 12, 16, 15, 18, 1)
        self.skill.prices = {}
        self.eng.tick()
        self.assertEqual(len(self.eng.st["positions"]), 1)
        self.skill.prices = {"229200": D(10190), "233740": D(20100)}
        self.eng.tick()
        self.assertEqual(self.eng.st["closed"][0]["reason"], "flat")

    def test_gap_down_buys_inverse_and_flat_1518(self):
        self.bars[-1] = candle("2026-12-16T09:02", 9800, 9790)
        self.skill.prices = {"229200": D(9810), "251340": D(5000)}
        self.eng.tick()
        [p] = self.eng.st["positions"]
        self.assertEqual(p["symbol"], "251340")
        self.now = datetime(2026, 12, 16, 15, 18, 1)
        self.skill.prices = {"229200": D(9700), "251340": D(5050)}
        self.eng.tick()
        self.assertEqual(self.eng.st["closed"][0]["reason"], "flat")

    def test_small_gap_or_already_past_stop_no_buy(self):
        self.bars[-1] = candle("2026-12-16T09:02", 10100, 10100)
        self.skill.prices = {"229200": D(10100), "233740": D(20000)}
        self.eng.tick()
        self.assertEqual(self.eng.st["positions"], [])
        self.assertIn("안 삼", self.eng.st["gap"]["note"])
        self.assertTrue(self.notes.sent[-1].title.endswith("오늘 갭 매매 안 함"))
        self.assertIn("안 삼", self.notes.sent[-1].lines[-1])
        self.eng.st["gap_day"] = None
        self.bars[-1] = candle("2026-12-16T09:02", 10200, 10200)
        self.skill.prices = {"229200": D(10090), "233740": D(20000)}
        self.eng.tick()
        self.assertEqual(self.eng.st["positions"], [])
        self.assertIn("손절선", self.eng.st["gap"]["note"])

    def test_late_start_skips_day(self):
        self.now = datetime(2026, 12, 16, 9, 30)
        self.skill.prices = {"229200": D(10190), "233740": D(20000)}
        self.eng.tick()
        self.assertEqual(self.eng.st["positions"], [])
        self.assertIn("늦음", self.eng.st["gap"]["note"])

    def test_small_gap_buys_only_at_one_percent(self):  # 모의 krgap1(1.0%·전부 되돌림) vs 실전(1.5%)
        self.bars[-1] = candle("2026-12-16T09:02", 10120, 10120)
        self.skill.prices = {"229200": D(10115), "233740": D(20000)}
        self.eng.tick()  # 실전 설정 1.5%
        self.assertEqual(self.eng.st["positions"], [])
        self.eng.st["gap_day"] = None
        self.eng.kt = kt(gap_follow=True, entry_mode="none", gap_fade=False, gap_min_pct=1.0, gap_stop_back=1.0)
        self.eng.tick()
        [p] = self.eng.st["positions"]
        self.assertEqual((p["symbol"], p["ref"]["level"], p["flat_by"]), ("233740", 10000.0, "15:18"))

    def test_paper_leverage_only_full_gap_stop(self):
        self.eng.kt = kt(gap_follow=True, entry_mode="none", gap_fade=False, gap_min_pct=1.5, gap_long_only=True, gap_stop_back=1.0)
        self.bars[-1] = candle("2026-12-16T09:02", 9800, 9790)
        self.skill.prices = {"229200": D(9810), "251340": D(5000)}
        self.eng.tick()
        self.assertEqual(self.eng.st["positions"], [])  # 내린 날은 인버스 안 삼
        self.assertIn("안 삼", self.eng.st["gap"]["note"])
        self.eng.st["gap_day"] = None
        self.bars[-1] = candle("2026-12-16T09:02", 10200, 10200)
        self.skill.prices = {"229200": D(10190), "233740": D(20000)}
        self.eng.tick()
        [p] = self.eng.st["positions"]
        self.assertEqual((p["ref"]["level"], p["stop_rule"]), (10000.0, "코스닥150 갭 전부 되돌림"))
        self.skill.prices = {"229200": D(10100), "233740": D(19600)}  # 절반 되돌림으로는 안 팜
        self.eng.tick()
        self.assertEqual(len(self.eng.st["positions"]), 1)
        self.skill.prices = {"229200": D(10000), "233740": D(19200)}
        self.eng.tick()
        self.assertEqual(self.eng.st["closed"][0]["reason"], "stop")

    def test_paper_follow_without_stop(self):  # gap_stop_back = 0 (2026-12-30): 손절 없이 15:18
        self.eng.kt = kt(gap_follow=True, entry_mode="none", gap_fade=False, gap_min_pct=1.5, gap_stop_back=0)
        self.bars[-1] = candle("2026-12-16T09:02", 10200, 10200)
        self.skill.prices = {"229200": D(10050), "233740": D(20000)}  # 이미 절반 넘게 되돌렸어도 산다 (백테스트와 같게)
        self.eng.tick()
        [p] = self.eng.st["positions"]
        self.assertEqual((p["symbol"], p["stop"], p["ref"], p["setup"], self.eng.st["gap"]["level"]), ("233740", 0, None, "gap", None))
        self.assertIn("손절 없음", p["stop_rule"])
        self.skill.prices = {"229200": D(9000), "233740": D(12000)}
        self.now = datetime(2026, 12, 16, 15, 17)
        self.eng.tick()
        self.assertEqual(len(self.eng.st["positions"]), 1)
        self.now = datetime(2026, 12, 16, 15, 18, 1)
        self.eng.tick()
        [c] = self.eng.st["closed"]
        self.assertEqual((c["reason"], c["pnl_r"]), ("flat", None))

    def fade(self):
        self.eng.kt = kt(gap_follow=True, entry_mode="none", gap_fade=True, gap_min_pct=2.0)

    def test_fade_gap_up_buys_inverse_no_stop_flat_1518(self):
        self.fade()
        self.bars[-1] = candle("2026-12-16T09:02", 10250, 10250)  # +2.5%
        self.skill.prices = {"251340": D(5000)}
        self.eng.tick()
        [p] = self.eng.st["positions"]
        self.assertEqual((p["symbol"], p["stop"], p["ref"], p["setup"]), ("251340", 0, None, "gap-fade"))
        self.skill.prices = {"251340": D(3000)}  # 크게 빠져도 손절 없음
        self.now = datetime(2026, 12, 16, 15, 17)
        self.eng.tick()
        self.assertEqual(len(self.eng.st["positions"]), 1)
        self.now = datetime(2026, 12, 16, 15, 18, 1)
        self.eng.tick()
        [c] = self.eng.st["closed"]
        self.assertEqual((c["reason"], c["pnl_r"]), ("flat", None))

    def test_fade_gap_down_buys_leverage_and_small_gap_skips(self):
        self.fade()
        self.skill.prices = {"233740": D(20000)}
        self.eng.tick()  # +2.0% 갭은 기준(2%) 이상 → 반대로 인버스 가격 없음
        self.assertEqual(self.eng.st["positions"], [])
        self.eng.st["gap_day"] = None
        self.bars[-1] = candle("2026-12-16T09:02", 9790, 9790)  # -2.1%
        self.eng.tick()
        [p] = self.eng.st["positions"]
        self.assertEqual(p["symbol"], "233740")
        self.eng.st["gap_day"], self.eng.st["positions"] = None, []
        self.bars[-1] = candle("2026-12-16T09:02", 9850, 9850)  # -1.5% < 2%
        self.eng.tick()
        self.assertEqual(self.eng.st["positions"], [])
        self.assertIn("< ±2%", self.eng.st["gap"]["note"])

    def test_config_defaults_and_guards(self):
        c = _load_krtrade({"budget_krw": 1})
        self.assertEqual((c.gap_follow, c.entry_mode, c.gap_fade, c.gap_min_pct, c.live_orders), (True, "none", False, 1.5, False))
        live = _load_krtrade({"budget_krw": 1, "live_orders": True, "live_budget_krw": 1_000_000})
        self.assertEqual((live.live_orders, live.live_budget_krw), (True, 1_000_000))
        nostop = _load_krtrade({"budget_krw": 1, "live_orders": True, "live_budget_krw": 1_000_000, "gap_stop_back": 0})  # 2026-12-30 실전 허용
        self.assertEqual((nostop.live_orders, nostop.gap_stop_back), (True, 0))
        for bad in ({"budget_krw": 1, "entry_mode": "x"}, {"budget_krw": 1, "gap_follow": "yes"},
                    {"budget_krw": 1, "gap_fade": 1}, {"budget_krw": 1, "gap_min_pct": 0},
                    {"budget_krw": 1, "gap_stop_back": -0.1}, {"budget_krw": 1, "gap_stop_back": 1.1},
                    {"budget_krw": 1, "live_orders": True, "live_budget_krw": 1, "gap_stop_back": 1.0},  # 전부 되돌림은 모의만
                    {"budget_krw": 1, "live_orders": True},  # 실전 예산 없음
                    {"budget_krw": 1, "live_orders": True, "live_budget_krw": 1, "gap_fade": True},  # 반대로는 실전 불가
                    {"budget_krw": 1, "live_orders": True, "live_budget_krw": 1, "entry_mode": "first"},
                    {"budget_krw": 1, "live_orders": "yes", "live_budget_krw": 1}):
            with self.assertRaises(ConfigError):
                _load_krtrade(bad)


class FakeToss:
    def __init__(self):
        self.bp = D(10_000_000)
        self.held = 0

    def holding(self, sym):  # 토스 계좌 보유 (0주면 None)
        return SimpleNamespace(qty=D(self.held)) if self.held else None

    def sellable_quantity(self, sym):
        return D(self.held)

    def buying_power(self, cur):
        assert cur == "KRW"
        return self.bp


class FakeBroker:
    """DtBroker 대역: enter/flatten 만. errs 에 예외를 넣으면 그 순서대로 던진다."""

    def __init__(self):
        self.toss = FakeToss()
        self.enters, self.flats, self.errs, self.fill_qty = [], [], [], None

    def enter(self, symbol, qty, limit, timeout_sec, date, n):
        self.enters.append((symbol, qty, limit, date, n))
        if self.errs:
            raise self.errs.pop(0)
        from laoer.daytrade.broker import Position
        q = qty if self.fill_qty is None else self.fill_qty
        self.toss.held += q
        return None if q == 0 else Position(symbol, q, D("20010"), D(0), D(0), None, "2026-12-16T09:01:05", "OID", n, date=date, fees=D(30))

    def find_entry(self, *a):
        return None  # 토스 주문 목록에 없음

    def flatten(self, p, reason):
        self.flats.append(reason)
        if self.errs:
            p.exit_order_id = "X1"
            raise self.errs.pop(0)
        self.toss.held -= p.qty - p.exit_qty
        p.exit_qty, p.exit_amount, p.fees, p.exit_order_id = p.qty, D(19800) * p.qty, p.fees + D(1500), None
        return D(19800)


class KrLiveGapTest(unittest.TestCase):
    """국장 실전 (2026-12-21 사용자 결정, 따라가기 1.5% + 절반 손절, 100만원)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = datetime(2026, 12, 16, 9, 1, 5)
        self.skill = FakeSkill(self.tmp.name)
        self.bars = [candle("2026-12-15T15:30", 10000, 10000), candle("2026-12-16T09:02", 10200, 10210)]
        self.skill.bars_1m = lambda sym: list(reversed(self.bars))
        self.skill.prices = {"229200": D(10190), "233740": D(20000)}
        self.notes = Notes()
        self.eng = self.make()

    def make(self):
        eng = E.KrTrader(kt(gap_follow=True, entry_mode="none", live_orders=True, live_budget_krw=1_000_000), self.skill, self.notes,
                         Path(self.tmp.name), clock=lambda: self.now)
        self.broker = eng.broker = getattr(self, "broker", None) or FakeBroker()
        return eng

    def tearDown(self):
        self.tmp.cleanup()

    def test_live_budget_and_limit_and_real_pnl(self):
        self.assertEqual((self.eng.live, self.eng.st["cash"]), (True, 1_000_000))  # 모의 500만 장부와 따로
        self.eng.tick()
        [(sym, qty, limit, date, n)] = self.broker.enters
        self.assertEqual((sym, limit, date, n), ("233740", 20100, "2026-12-16", 1))  # 현재가 +0.5% 호가 올림
        self.assertEqual(qty, 49)  # 100만 ÷ (20,100 × 1.00015)
        [p] = self.eng.st["positions"]
        self.assertTrue(p["live"])
        self.assertEqual((p["entry"], p["ref"]["level"]), (20010, 10100.0))
        self.assertEqual(self.eng.st["cash"], 1_000_000 - 20010 * 49 - 30)
        self.skill.prices = {"229200": D(10100), "233740": D(19800)}  # 갭 절반 되돌림 → 시장가 매도
        self.eng.tick()
        self.assertEqual(self.broker.flats, ["stop"])
        [c] = self.eng.st["closed"]
        self.assertEqual(c["pnl"], (19800 - 20010) * 49 - 1530)  # 토스 체결 금액·수수료 그대로
        self.assertEqual(self.eng.st["cash"], 1_000_000 + (19800 - 20010) * 49 - 1530)
        self.assertIn("[국장·실전]", self.notes.sent[-1].title)
        self.assertFalse(J.read(Path(self.tmp.name) / "krtrade" / "journal.jsonl")[-1]["paper"])

    def test_buying_power_caps_qty(self):
        self.broker.toss.bp = D(500_000)
        self.eng.tick()
        self.assertEqual(self.broker.enters[0][1], 24)

    def test_unfilled_entry_no_position(self):
        self.broker.fill_qty = 0
        self.eng.tick()
        self.assertEqual((self.eng.st["positions"], self.eng.st["live_entry"]), ([], None))
        self.assertIn("안 참", self.eng.st["gap"]["note"])

    def test_unknown_entry_retries_same_id_then_survives_restart(self):
        self.broker.errs = [RuntimeError("timeout")]
        self.eng.tick()
        self.assertEqual(self.eng.st["positions"], [])
        self.assertEqual(self.eng.st["live_entry"]["tries"], 1)
        self.eng = self.make()  # 재시작
        self.now = datetime(2026, 12, 16, 9, 1, 20)
        self.eng.tick()
        self.assertEqual(len(self.broker.enters), 1)  # 30초 간격
        self.now = datetime(2026, 12, 16, 9, 2)
        self.eng.tick()
        self.assertEqual(len(self.broker.enters), 2)
        self.assertEqual(self.broker.enters[0], self.broker.enters[1])  # 같은 주문 ID 재료 (날짜·번호·수량·가격)
        self.assertEqual(len(self.eng.st["positions"]), 1)

    def test_unknown_entry_after_8_min_adopts_real_holding(self):
        self.broker.errs = [RuntimeError("x")]
        self.eng.tick()
        self.broker.toss.held = 30
        self.now = datetime(2026, 12, 16, 9, 10)
        self.eng.tick()
        self.assertIsNone(self.eng.st["live_entry"])
        self.assertEqual(len(self.broker.enters), 1)
        [p] = self.eng.st["positions"]
        self.assertEqual((p["qty"], p["entry"], p["live"]), (30, 20100, True))  # 지정가 상한으로 어림
        self.assertIn("편입", self.notes.sent[-2].title)

    def test_unknown_entry_after_8_min_nothing_held(self):
        self.broker.errs = [RuntimeError("x")]
        self.eng.tick()
        self.now = datetime(2026, 12, 16, 9, 10)
        self.eng.tick()
        self.assertEqual((self.eng.st["live_entry"], self.eng.st["positions"]), (None, []))

    def test_rejected_entry_is_final(self):
        from laoer.toss import TossError
        self.broker.errs = [TossError(400, "insufficient", "잔고 부족")]
        self.eng.tick()
        self.assertIsNone(self.eng.st["live_entry"])
        self.assertIn("거절", self.eng.st["gap"]["note"])

    def test_sell_failure_keeps_position_and_retries(self):
        self.eng.tick()
        self.now = datetime(2026, 12, 16, 15, 18, 1)
        self.broker.errs = [RuntimeError("net")]
        self.eng.tick()
        [p] = self.eng.st["positions"]
        self.assertEqual(p["exit_order_id"], "X1")  # 이어받을 매도 주문
        self.eng.tick()
        self.assertEqual(self.broker.flats, ["flat", "flat"])
        self.assertEqual(self.eng.st["positions"], [])

    def test_partial_sell_failure_keeps_selling_after_price_recovers(self):
        self.eng.tick()
        self.skill.prices = {"229200": D(10100), "233740": D(19800)}
        self.broker.errs = [RuntimeError("청산 미완료")]
        self.eng.tick()
        self.skill.prices = {"229200": D(10300), "233740": D(20500)}  # 손절선 위로 돌아와도
        self.eng.tick()
        self.assertEqual(self.broker.flats, ["stop", "stop"])
        self.assertEqual(self.eng.st["closed"][0]["reason"], "stop")

    def test_mode_switch_resets_ledger_only_when_flat(self):
        self.eng.st.update(mode="paper", cash=4_000_000)
        self.eng.save()
        self.assertEqual(self.make().st["cash"], 1_000_000)


class LiveToss(dtb.FakeToss):
    """진짜 DtBroker 에 붙이는 가짜 토스. 지정가 매수는 시세(px)가 지정가 이하면 바로 체결, 같은 주문 ID 는 앞 주문을 돌려준다.
    errs[이름] 에 넣은 오류를 차례로 던진다 (place 는 접수한 뒤에 던짐 = 응답만 끊김, reject 는 접수 전 거절)."""

    def __init__(self, px):
        super().__init__()
        self.px, self.held, self.market_fill, self.errs = D(px), 0, D(px), {}

    def err(self, name):
        if self.errs.get(name):
            raise self.errs[name].pop(0)

    def buying_power(self, cur):
        return D(1_000_000)

    def place_order(self, **kw):
        oid = next((k for k, o in self.orders.items() if o["cid"] == kw["client_order_id"]), None)
        if oid is None:
            self.err("reject")
            oid = super().place_order(**kw)
            if kw["side"] == "BUY" and self.px <= kw["price"]:
                self.fill(oid, kw["qty"], self.px)
        self.err("place")
        return oid

    def get_order(self, oid):
        self.err("get")
        return super().get_order(oid)

    def cancel_order(self, oid):
        self.err("cancel")
        return super().cancel_order(oid)

    def closed_orders(self, *, symbol, start, end):
        self.err("closed")
        assert start == end == "2026-12-16"
        return [{"orderId": k, "side": o["side"], "orderType": o["type"], "price": str(o["price"]), "quantity": str(o["qty"]),
                 **({"clientOrderId": o["cid"]} if self.rows_have_cid else {})}
                for k, o in self.orders.items() if o["symbol"] == symbol and o["status"] not in ("PENDING", "PARTIAL_FILLED")]

    def total(self):
        return D(self.held + sum(o["filled"] * (1 if o["side"] == "BUY" else -1) for o in self.orders.values()))

    def holding(self, sym):
        self.err("holding")
        return SimpleNamespace(qty=self.total()) if self.total() else None

    def sellable_quantity(self, sym):
        self.err("sellable")
        return self.total()


class KrLiveFaultTest(unittest.TestCase):
    """실전 엔진 결함 1~3 (2026-12-22 감사): 시세 끊김 매도, 재시도 거절, 8분 뒤 살아 있는 매수."""

    def setUp(self):
        from laoer.daytrade.broker import DtBroker
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.clock = dtb.Clock(datetime(2026, 12, 16, 9, 1, 5))
        self.skill = FakeSkill(self.tmp.name)
        bars = [candle("2026-12-16T09:02", 10200, 10210), candle("2026-12-15T15:30", 10000, 10000)]
        self.skill.bars_1m = lambda sym: bars
        self.skill.prices = {"229200": D(10190), "233740": D(20000)}
        self.skill.price = self.price
        self.notes, self.toss = Notes(), LiveToss(20000)
        self.eng = E.KrTrader(kt(gap_follow=True, entry_mode="none", live_orders=True, live_budget_krw=1_000_000), self.skill, self.notes,
                              Path(self.tmp.name), clock=self.clock, sleep=self.clock.sleep)
        self.eng.broker = DtBroker(self.toss, self.clock, self.clock.sleep)

    def price(self, sym):
        p = self.skill.prices.get(sym)
        if isinstance(p, Exception):
            raise p
        return p

    def run_for(self, sec):
        end = self.clock.t + timedelta(seconds=sec)
        while self.clock.t < end:
            self.eng.tick()
            self.clock.sleep(5)

    def sells(self):
        return [c[2:4] for c in self.toss.placed("SELL")]

    # 1. 보유 ETF 시세 실패
    def etf_outage_stops_by_ref(self, bad):
        self.eng.tick()
        self.skill.prices = {"229200": D(10110), "233740": bad}
        self.run_for(30)
        self.assertEqual(self.sells(), [])  # 손절선(10,100) 위: 안 판다
        self.skill.prices["229200"] = D(10100)
        self.eng.tick()
        self.assertEqual(self.sells(), [("MARKET", 49)])
        self.assertEqual((self.eng.st["positions"], self.eng.st["closed"][0]["reason"]), ([], "stop"))

    def test_etf_price_error_still_stops_by_ref(self):
        self.etf_outage_stops_by_ref(DOWN)

    def test_etf_price_empty_still_stops_by_ref(self):
        self.etf_outage_stops_by_ref(None)

    def test_all_prices_out_still_flat_at_1518(self):
        self.eng.tick()
        self.skill.prices = {"229200": DOWN, "233740": DOWN}
        self.clock.t = datetime(2026, 12, 16, 15, 17, 50)
        self.eng.tick()
        self.assertEqual(self.sells(), [])
        self.clock.t = datetime(2026, 12, 16, 15, 18)
        self.eng.tick()
        self.assertEqual(self.sells(), [("MARKET", 49)])
        [c] = self.eng.st["closed"]
        self.assertEqual((c["reason"], c["sell_slip"]), ("flat", None))
        self.assertEqual(self.eng.st["positions"], [])

    def test_no_stop_holds_through_drop_and_outage_until_1518(self):  # gap_stop_back = 0 실전 (2026-12-30)
        self.eng.kt = kt(gap_follow=True, entry_mode="none", live_orders=True, live_budget_krw=1_000_000, gap_stop_back=0,
                         skill={"max_loss_per_trade_krw": 50_000})
        self.eng.tick()
        [p] = self.eng.st["positions"]
        self.assertEqual((p["live"], p["stop"], p["ref"], p["qty"]), (True, 0, None, 49))  # 손절이 없으니 1회 손실 한도로 줄이지 않는다
        self.skill.prices = {"229200": D(9000), "233740": D(15000)}
        self.run_for(30)
        self.skill.prices = {"229200": DOWN, "233740": DOWN}
        self.run_for(E.BLIND_SEC + 60)
        self.assertEqual(self.sells(), [])  # 볼 손절이 없으니 시세가 끊겨도 미리 팔지 않는다
        self.clock.t = datetime(2026, 12, 16, 15, 18)
        self.eng.tick()
        self.assertEqual(self.sells(), [("MARKET", 49)])
        [c] = self.eng.st["closed"]
        self.assertEqual((c["reason"], c["pnl_r"], self.eng.st["positions"]), ("flat", None, []))

    def test_no_stop_entry_settled_after_stop_setting_returns(self):  # 매수 확인 중에 gap_stop_back 이 0 → 0.5 로 바뀜
        base = dict(gap_follow=True, entry_mode="none", live_orders=True, live_budget_krw=1_000_000)
        self.eng.kt = kt(**base, gap_stop_back=0)
        self.toss.errs["place"] = [DOWN] * 3
        self.eng.tick()
        self.assertTrue(self.eng.st["live_entry"])
        self.eng.kt = kt(**base)
        self.toss.errs.clear()
        self.run_for(120)
        [p] = self.eng.st["positions"]
        self.assertEqual((p["stop"], p["ref"]), (0, None))
        self.clock.t = datetime(2026, 12, 16, 15, 18)
        self.eng.tick()
        self.assertEqual((self.sells(), self.eng.st["positions"]), ([("MARKET", 49)], []))

    def test_started_sell_finishes_during_price_outage(self):
        self.eng.tick()
        self.toss.errs["sellable"] = [DOWN]
        self.skill.prices["229200"] = D(10100)
        self.eng.tick()
        self.assertEqual(self.sells(), [])
        self.skill.prices = {"229200": DOWN, "233740": DOWN}
        self.eng.tick()
        self.assertEqual(self.sells(), [("MARKET", 49)])
        self.assertEqual(self.eng.st["closed"][0]["reason"], "stop")

    def sold_then_save_fails(self, later=None):
        self.eng.tick()
        save = self.eng.save

        def locked():
            p = self.eng.st["positions"]
            if p and p[0].get("exit_qty") and not p[0].get("exit_order_id"):  # 체결 반영 직후의 저장
                raise PermissionError(5, "locked")
            save()
        self.eng.save = locked
        self.skill.prices["229200"] = D(10100)
        with self.assertRaises(PermissionError):
            self.eng.tick()
        self.eng.save = save
        if later:
            self.clock.t = later
        self.run_for(300)
        self.assertEqual(self.sells(), [("MARKET", 49)])
        self.assertEqual([c["reason"] for c in self.eng.st["closed"]], ["stop"])
        self.assertEqual((len(self.eng.st["trades"]), self.eng.st["positions"], self.eng.st.get("orphans")), (1, [], None))

    def test_sold_then_save_fails_is_still_recorded(self):
        self.sold_then_save_fails()

    def test_sold_then_save_fails_is_recorded_after_close(self):
        self.sold_then_save_fails(datetime(2026, 12, 16, 15, 31))

    # 2. 응답이 끊긴 매수를 다시 보냈더니 거절
    def lost_then_rejected(self, **errs):
        self.toss.errs = {"place": [TossError(0, "network-error", "timeout"), TossError(400, "x", "매수가능 부족")], **errs}

    def retry_reject_adopts_real_fill(self):
        self.lost_then_rejected()
        self.run_for(60)
        [p] = self.eng.st["positions"]
        self.assertEqual((p["qty"], p["entry"], p["entry_order_id"]), (49, 20000, "oid-1"))  # 어림값이 아니라 실제 체결가
        self.assertIsNone(self.eng.st["live_entry"])
        self.skill.prices["229200"] = D(10100)
        self.eng.tick()
        self.assertEqual(self.sells(), [("MARKET", 49)])

    def test_retry_reject_finds_order_by_client_id(self):
        self.retry_reject_adopts_real_fill()

    def test_retry_reject_finds_order_without_client_id_in_rows(self):
        self.toss.rows_have_cid = False
        self.retry_reject_adopts_real_fill()

    def test_reject_not_final_until_lookup_works(self):
        self.lost_then_rejected(closed=[DOWN] * 3)
        self.run_for(60)
        self.assertIsNotNone(self.eng.st["live_entry"])  # 조회가 안 되는 동안 '안 샀다'로 닫지 않는다
        self.assertNotIn("note", self.eng.st["gap"])
        self.run_for(120)
        self.assertEqual(self.eng.st["positions"][0]["qty"], 49)
        self.assertEqual(len(self.toss.placed("BUY")), 1)

    def test_true_reject_closes_and_never_resends(self):
        self.toss.held = 7  # 원래 갖고 있던 주식: 봇 것으로 넣지 않는다
        self.toss.errs = {"reject": [TossError(400, "x", "잔고 부족")], "closed": [DOWN]}
        self.run_for(120)
        self.assertEqual((self.eng.st["live_entry"], self.eng.st["positions"], self.toss.placed()), (None, [], []))
        self.assertIn("매수 거절", self.eng.st["gap"]["note"])
        self.assertIn("7주", " ".join(self.notes.sent[-1].lines))

    # 3. 8분 동안 못 정한 매수가 아직 살아 있음
    def live_unknown(self, sec):
        """지정가 위라 안 차고, 조회·취소가 계속 실패 → 주문은 살아 있는데 봇은 모름."""
        self.toss.px = D(20200)
        self.toss.errs = {"get": [DOWN] * 9999, "cancel": [DOWN] * 9999}
        self.run_for(sec)
        self.assertEqual(self.toss.orders["oid-1"]["status"], "PENDING")
        self.assertIsNotNone(self.eng.st["live_entry"])  # 확인 못 하면 닫지 않는다

    def test_live_order_after_8_min_is_canceled_before_closing(self):
        self.live_unknown(700)
        self.toss.errs = {}
        self.run_for(60)
        self.assertEqual(self.toss.orders["oid-1"]["status"], "CANCELED")
        self.assertEqual((self.eng.st["live_entry"], self.eng.st["positions"]), (None, []))
        self.assertEqual(len(self.toss.placed("BUY")), 1)

    def test_unknown_order_id_after_8_min_is_found_in_open_orders(self):
        self.toss.px = D(20200)
        self.toss.errs = {"place": [TossError(0, "network-error", "timeout")] * 99}  # 접수됐는데 주문 번호를 끝내 못 받음
        self.run_for(600)
        self.assertEqual(self.toss.orders["oid-1"]["status"], "CANCELED")
        self.assertEqual((self.eng.st["live_entry"], self.eng.st["positions"]), (None, []))

    def test_late_partial_fill_after_8_min_is_adopted_and_sold(self):
        self.live_unknown(700)
        self.toss.errs = {}
        self.toss.fill("oid-1", 20, D(20050))  # 20주만 늦게 체결, 나머지는 살아 있음
        self.run_for(60)
        self.assertEqual(self.toss.orders["oid-1"]["status"], "CANCELED")
        [p] = self.eng.st["positions"]
        self.assertEqual((p["qty"], p["entry"]), (20, 20050))
        self.clock.t = datetime(2026, 12, 16, 15, 18)
        self.eng.tick()
        self.assertEqual(self.sells(), [("MARKET", 20)])

    def test_cancel_not_confirmed_is_not_closed(self):
        self.live_unknown(700)
        self.toss.errs = {}
        real, self.toss.cancel_order = self.toss.cancel_order, lambda oid: oid  # 취소를 받았다는데 상태는 그대로
        self.run_for(60)
        self.assertIsNotNone(self.eng.st["live_entry"])
        self.toss.cancel_order = real
        self.run_for(60)
        self.assertIsNone(self.eng.st["live_entry"])

    def test_unsettled_entry_is_not_overwritten_next_day(self):
        self.live_unknown(700)
        self.clock.t = datetime(2026, 12, 17, 9, 1, 5)
        bars = [candle("2026-12-17T09:01", 10200, 10200), candle("2026-12-16T15:30", 10000, 10000)]
        self.skill.bars_1m = lambda sym: bars
        self.eng.tick()
        self.assertEqual(self.eng.st["live_entry"]["date"], "2026-12-16")
        self.assertEqual(len(self.toss.placed("BUY")), 1)


class KrStaleOpenTest(unittest.TestCase):
    """토스가 첫 체결 전 분을 전날 종가·거래량 0 으로 채운 봉은 시가 범위에서 빠져야 한다."""

    def test_drop_only_zero_volume_before_first_trade(self):
        from laoer.krtrade.today_run import drop_stale_open
        o = 1000
        bars = [{"t": o - 60, "v": 0}, {"t": o, "v": 0, "h": 84000}, {"t": o + 60, "v": 0, "h": 84000},
                {"t": o + 120, "v": 5, "h": 72000}, {"t": o + 180, "v": 0, "h": 72000}]
        self.assertEqual([b["t"] for b in drop_stale_open(bars, o)], [o - 60, o + 120, o + 180])
        allzero = [{"t": o, "v": 0}, {"t": o + 60, "v": 0}]
        self.assertEqual(drop_stale_open(allzero, o), allzero)  # 합성·오프라인 자료는 그대로

    def test_session_slots_patched_first_slot_incomplete(self):
        from krcommon import bars as kbars, krx
        from laoer.krtrade import skill  # noqa: F401  (불러오면 패치됨)
        s = krx.Session(krx.parse_day("2026-03-09"))
        o = krx.ts_of(s.open_dt)
        day = [{"t": o + 60 * i, "o": 1, "h": 9 if i < 2 else 1, "l": 1, "c": 1, "v": 0 if i < 2 else 10} for i in range(10)]
        slots = kbars.session_slots(day, s)
        self.assertFalse(slots[0]["complete"])
        self.assertEqual(slots[0]["h"], 1)
        self.assertTrue(slots[1]["complete"])


class KrSeparationTest(unittest.TestCase):
    def test_no_toss_order_path_in_krtrade(self):
        for f in (ROOT / "laoer" / "krtrade").glob("*.py"):
            src = f.read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"from \.\.toss|laoer\.toss|TossClient|place_order|/api/v\d/orders", src), f.name)
        vendor_toss = (ROOT / "vendor" / "day-trader-skill-kr" / "krcommon" / "toss.py").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r'"POST"', vendor_toss)), 1)  # 토큰 발급 하나뿐 (시세는 GET)

    def test_adapter_env_and_inputs(self):
        with tempfile.TemporaryDirectory() as d:
            s = S.KrSkill(Path(d), kt(skill={"max_loss_per_trade_krw": 30000}), "id", "sec")
            os.environ["KRX_API_KEY"] = "k"  # 있어도 넘기지 않는다: KRX 대신 토스
            try:
                env = s.env()
            finally:
                del os.environ["KRX_API_KEY"]
            self.assertNotIn("KRX_API_KEY", env)
            self.assertEqual(env["USERPROFILE"], str(Path(d) / "home"))
            self.assertEqual((env["TOSS_CLIENT_ID"], env["DART_API_KEY"]), ("id", "d"))
            self.assertNotIn("KIS_APP_KEY", env)
            s.write_inputs(100, [], [])
            cfg = json.loads((Path(d) / "trader-kr" / "config.json").read_text(encoding="utf-8"))
            self.assertEqual((cfg["send_orders"], cfg["budget"], cfg["max_loss_per_trade_krw"]), (False, 5_000_000, 30000))

    def test_config_guards(self):
        self.assertFalse(_load_krtrade({"budget_krw": 1}).enabled)
        for bad in ({"budget_krw": 1, "live_orders": True}, {"budget_krw": 1, "skill": {"send_orders": True}},
                    {"budget_krw": 1, "skill": {"typo": 1}}, {"budget_krw": 0}):
            with self.assertRaises(ConfigError):
                _load_krtrade(bad)

    def test_order_ids_differ_by_market(self):
        from laoer.daytrade.broker import client_id
        self.assertFalse(client_id("2026-12-16", "TQQQ", 1, "entry").startswith(E.ORDER_PREFIX))
        self.assertTrue(E.order_id("2026-12-16", "005930", 1).startswith("KR-"))


if __name__ == "__main__":
    unittest.main()
