"""사기 직전 AI 토론 (의견만): 기록·답 없음·같은 종목 한 번만·claude 호출 인자."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from laoer import aigate
from laoer.daytrade import journal


def answer(decision):
    return {"bull": "돌파", "bear": "거래량 약함", "risk": "손절 확률", "conclusion": "이유", "decision": decision}


class Notes:
    def __init__(self):
        self.sent = []

    def send(self, m):
        self.sent.append(m)


class GateTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir, self.notes, self.calls = Path(t.name), Notes(), 0

    def gate(self, result):
        def ask(market, prompt, timeout, wait):
            self.calls += 1
            if isinstance(result, Exception):
                raise result
            return result
        return aigate.Gate("kr", self.dir, self.notes, ask=ask)

    def review(self, g, symbol="005930"):
        t = g.review("2026-12-18", symbol, {})
        if t:
            t.join(10)

    def test_opinion_recorded_once(self):
        g = self.gate(answer("skip"))
        self.review(g)
        self.review(g)
        self.review(self.gate(answer("skip")))  # 재시작 뒤에도 다시 묻지 않음
        self.assertEqual(self.calls, 1)
        [row] = aigate.public(self.dir)
        self.assertEqual((row["go"], row["bear"]), (False, "거래량 약함"))

    def test_failure_records_nothing_and_notifies_once_a_day(self):
        g = self.gate(RuntimeError("75초 안에 답 없음"))
        self.review(g)
        self.review(g, "000660")
        self.assertEqual(len(self.notes.sent), 1)
        self.assertEqual(aigate.public(self.dir), [])

    def test_command_has_no_tools_no_mcp(self):
        cmd = aigate.command("claude", "us")
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")
        for flag in ("--safe-mode", "--strict-mcp-config", "--no-session-persistence"):
            self.assertIn(flag, cmd)
        self.assertNotIn("--bare", cmd)

    def run_cli(self, doc, code=0):
        seen = {}

        class Proc:
            returncode, pid = code, 0

            def poll(self):
                return code

        def popen(cmd, **kw):
            seen.update(kw)
            kw["stdout"].write(json.dumps(doc).encode())
            return Proc()

        with mock.patch.object(aigate, "find_cli", return_value="claude"), \
                mock.patch.object(aigate.subprocess, "Popen", popen), \
                mock.patch.dict(aigate.os.environ, {"ANTHROPIC_API_KEY": "x"}):
            try:
                return aigate.run_cli("kr", "{}", 5, lambda: None)
            finally:
                self.assertNotIn("ANTHROPIC_API_KEY", seen["env"])

    def test_cli_answer_parsed(self):
        self.assertEqual(self.run_cli({"structured_output": answer("go")})["decision"], "go")

    def test_watch_error_does_not_drop_the_veto(self):
        class Proc:
            returncode, pid, n = 0, 0, 0

            def poll(self):
                self.n += 1
                return None if self.n == 1 else 0

        def popen(cmd, **kw):
            kw["stdout"].write(json.dumps({"structured_output": answer("skip")}).encode())
            return Proc()

        def wait():
            raise OSError("시세 실패")

        with mock.patch.object(aigate, "find_cli", return_value="claude"), \
                mock.patch.object(aigate.subprocess, "Popen", popen), self.assertLogs("laoer.aigate", "ERROR"):
            self.assertEqual(aigate.run_cli("kr", "{}", 5, wait)["decision"], "skip")

    def test_cli_login_error_raises(self):
        with self.assertRaisesRegex(RuntimeError, "OAuth"):
            self.run_cli({"is_error": True, "result": "Failed to authenticate: OAuth session expired"}, code=1)

    def test_cli_bad_shape_raises(self):
        with self.assertRaises(RuntimeError):
            self.run_cli({"structured_output": {"decision": "buy"}})


class StatsTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)

    def add(self, kind, sym, r, why="", **kw):
        journal.append(self.dir / "journal.jsonl", {"kind": kind, "paper": True, "date": "d", "symbol": sym, "pnl_r": r,
                                                    "reject_reason": why, **kw})

    def test_history_marks_small_samples(self):
        for i in range(30):
            self.add("whatif", f"A{i}", "-0.5", "타임머신 손절 쪽: x")
        self.add("whatif", "B", "1", "늦은 신호: 20분")
        self.add("whatif", "B", "-9", "늦은 신호: 25분")  # 같은 날 같은 종목 둘째 줄은 안 셈
        self.add("trade", "C", "2", timemachine_odds="Leans toward target: 55%")
        h = aigate.history(journal.read(self.dir / "journal.jsonl"))
        self.assertEqual(h, ["건너뜀 '타임머신 손절 쪽' 후보를 샀다면: 30건, 승률 0%, 평균 -0.50R",
                             "건너뜀 '늦은 신호' 후보를 샀다면: 1건, 승률 100%, 평균 +1.00R (표본 부족)",
                             "실제 매수 (타임머신 'Leans toward target'): 1건, 승률 100%, 평균 +2.00R (표본 부족)"])

    def test_review_sends_history_of_its_own_market_and_records_it(self):
        self.add("trade", "C", "2")
        seen = []

        def ask(market, prompt, timeout, wait):
            seen.append(json.loads(prompt))
            return answer("go")

        aigate.Gate("kr", self.dir, Notes(), ask=ask).review("d", "X", {}).join(10)
        aigate.Gate("us", self.dir / "other", Notes(), ask=ask).review("d", "X", {}).join(10)
        self.assertIn("history", seen[0])
        self.assertNotIn("history", seen[1])
        self.assertEqual(journal.read(self.dir / "ai-gate.jsonl")[0]["basis"], seen[0]["history"])
        self.assertNotIn("basis", aigate.public(self.dir)[0])

    def test_live_and_paper_stats_do_not_mix(self):
        self.add("trade", "P", "2")
        journal.append(self.dir / "journal.jsonl", {"kind": "trade", "paper": False, "date": "d", "symbol": "L", "pnl_r": "-1"})
        for sym in ("P", "L"):
            journal.append(self.dir / "ai-gate.jsonl", {"date": "d", "symbol": sym, "go": True}, fields=None)
        rows = journal.read(self.dir / "journal.jsonl")
        self.assertIn("평균 -1.00R", aigate.history(rows, paper=False)[0])
        self.assertIn("평균 +2.00R", aigate.history(rows)[0])
        self.assertEqual(aigate.score(self.dir, paper=False)["go"], {"n": 1, "avgR": -1.0})
        self.assertEqual(aigate.score(self.dir)["go"], {"n": 1, "avgR": 2.0})

    def test_stats_failure_still_debates(self):
        with mock.patch.object(aigate, "history", side_effect=ValueError("깨짐")), self.assertLogs("laoer.aigate", "ERROR"):
            g = aigate.Gate("kr", self.dir, Notes(), ask=lambda *a: answer("skip"))
            g.review("d", "X", {}).join(10)
        self.assertFalse(aigate.public(self.dir)[0]["go"])

    def test_score_uses_actual_trades_only(self):
        self.assertIsNone(aigate.score(self.dir))
        for sym, go in (("T", True), ("W", True), ("V", False), ("N", True)):
            journal.append(self.dir / "ai-gate.jsonl", {"date": "d", "symbol": sym, "go": go}, fields=None)
        self.add("trade", "T", "1.5")
        self.add("whatif", "W", "-1", "현재가 없음")  # go 였지만 뒤 점검에서 못 산 것
        self.add("trade", "V", "-1")
        s = aigate.score(self.dir)
        self.assertEqual((s["n"], s["hits"]), (2, 2))
        self.assertEqual(s["go"], {"n": 1, "avgR": 1.5})
        self.assertEqual(s["skip"], {"n": 1, "avgR": -1.0})


if __name__ == "__main__":
    unittest.main()
