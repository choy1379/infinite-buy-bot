"""사기 직전 AI 토론: 보류·진입·답 없음·같은 종목 한 번만·claude 호출 인자."""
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

    def test_skip_vetoes_and_sticks(self):
        g = self.gate(answer("skip"))
        self.assertEqual(g.review("2026-12-18", "005930", {}), "AI 보류: 이유")
        self.assertEqual(g.review("2026-12-18", "005930", {}), "AI 보류: 이유")
        self.assertEqual(self.calls, 1)
        self.assertEqual(journal.public([{"reject_reason": "AI 보류: 이유"}])[0]["reject_reason"], "AI 보류")
        self.assertEqual(aigate.public(self.dir)[0]["bear"], "거래량 약함")

    def test_go_allows(self):
        self.assertIsNone(self.gate(answer("go")).review("2026-12-18", "005930", {}))

    def test_failure_allows_and_notifies_once_a_day(self):
        g = self.gate(RuntimeError("75초 안에 답 없음"))
        self.assertIsNone(g.review("2026-12-18", "005930", {}))
        self.assertIsNone(g.review("2026-12-18", "000660", {}))
        self.assertEqual(len(self.notes.sent), 1)
        self.assertEqual(aigate.public(self.dir), [])

    def test_no_time_left_does_not_call(self):
        self.assertIsNone(self.gate(answer("skip")).review("2026-12-18", "005930", {}, timeout=5))
        self.assertEqual(self.calls, 0)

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

        aigate.Gate("kr", self.dir, Notes(), ask=ask).review("d", "X", {})
        aigate.Gate("us", self.dir / "other", Notes(), ask=ask).review("d", "X", {})
        self.assertIn("history", seen[0])
        self.assertNotIn("history", seen[1])
        self.assertEqual(journal.read(self.dir / "ai-gate.jsonl")[0]["basis"], seen[0]["history"])
        self.assertNotIn("basis", aigate.public(self.dir)[0])

    def test_stats_failure_still_debates(self):
        with mock.patch.object(aigate, "history", side_effect=ValueError("깨짐")), self.assertLogs("laoer.aigate", "ERROR"):
            g = aigate.Gate("kr", self.dir, Notes(), ask=lambda *a: answer("skip"))
            self.assertEqual(g.review("d", "X", {}), "AI 보류: 이유")

    def test_score_joins_trade_or_veto_whatif(self):
        self.assertIsNone(aigate.score(self.dir))
        for sym, go in (("T", True), ("W", True), ("V", False), ("N", True)):
            journal.append(self.dir / "ai-gate.jsonl", {"date": "d", "symbol": sym, "go": go}, fields=None)
        self.add("trade", "T", "1.5")
        self.add("whatif", "W", "-1", "현재가 없음")  # go 였지만 뒤 점검에서 못 산 것
        self.add("whatif", "V", "2", "늦은 신호")
        self.add("whatif", "V", "-1", "AI 보류: x")
        s = aigate.score(self.dir)
        self.assertEqual((s["n"], s["hits"]), (2, 2))
        self.assertEqual(s["go"], {"n": 1, "avgR": 1.5})
        self.assertEqual(s["skip"], {"n": 1, "avgR": -1.0})


if __name__ == "__main__":
    unittest.main()
