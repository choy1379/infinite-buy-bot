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


if __name__ == "__main__":
    unittest.main()
