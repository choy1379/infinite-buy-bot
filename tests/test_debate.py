"""장 마감 뒤 AI 복기 토론: 키 없음·월 한도·정상 한 번·journal 을 안 건드림."""
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace as N

from laoer import debate

NOW = datetime(2026, 12, 17, 16, 0, tzinfo=debate.KST)


class Client:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        if self.fail:
            raise TimeoutError("sk-secret")
        return N(content=[N(type="text", text=f"발언 {len(self.calls)}")], stop_reason="end_turn",
                 usage=N(input_tokens=1000, output_tokens=100))


class DebateTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.j = Path(t.name) / "state" / "krtrade" / "journal.jsonl"
        self.j.parent.mkdir(parents=True)
        rows = [{"kind": "candidate", "paper": True, "date": "2026-12-17", "symbol": "005930", "reject_reason": "늦은 신호: 12345원"},
                {"kind": "candidate", "paper": True, "date": "2026-12-17", "symbol": "000660", "reject_reason": "보유 종목 (이미 보유)"},
                {"kind": "trade", "paper": True, "date": "2026-12-17", "symbol": "035420", "pnl_r": "1.2", "fill_price": "987654"}]
        self.j.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        self.before = self.j.read_bytes()

    def run_(self, client=None, date="2026-12-17"):
        return debate.run("kr", date, self.j, True, client=client, now=NOW)

    def test_no_key_skips(self):
        r = self.run_()
        self.assertEqual((r["status"], r["reason"]), ("skipped", "API 키 없음"))
        self.assertEqual(debate.public(self.j.parent, True)[0]["status"], "skipped")

    def test_done_once_public_input_only(self):
        c = Client()
        r = self.run_(c)
        self.assertEqual(r["status"], "done")
        self.assertEqual(len(c.calls), 7)
        sent = json.dumps(c.calls, ensure_ascii=False)
        for private in ("987654", "12345", "000660"):
            self.assertNotIn(private, sent)
        spent = json.loads((self.j.parent / "debate-usage.json").read_text())["2026-12"]
        self.assertAlmostEqual(spent, 7 * (1000 * 2 + 100 * 10) / 1e6)
        self.assertIsNone(self.run_(c))
        self.assertEqual(len(c.calls), 7)
        self.assertEqual(self.j.read_bytes(), self.before)
        pub = debate.public(self.j.parent, True)
        self.assertEqual(pub[0]["conclusion"], "발언 7")
        self.assertEqual(debate.public(self.j.parent, False), [])

    def test_cap_skips_without_calling(self):
        (self.j.parent / "debate-usage.json").write_text(json.dumps({"2026-12": debate.CAP_USD - 0.01}))
        c = Client()
        r = self.run_(c)
        self.assertEqual(r["status"], "skipped")
        self.assertIn("월 한도", r["reason"])
        self.assertEqual(c.calls, [])

    def test_broken_usage_file_does_not_call(self):
        (self.j.parent / "debate-usage.json").write_text("{")
        c = Client()
        self.assertEqual(self.run_(c)["status"], "failed")
        self.assertEqual(c.calls, [])

    def test_api_failure_is_charged_and_hides_message(self):
        c = Client(fail=True)
        r = self.run_(c)
        self.assertEqual((r["status"], r["reason"]), ("failed", "TimeoutError"))
        self.assertGreater(r["cost_usd"], 0)
        self.assertNotIn("sk-secret", (self.j.parent / "debate.jsonl").read_text(encoding="utf-8"))

    def test_public_ignores_broken_lines(self):
        (self.j.parent / "debate.jsonl").write_text('null\n{"date": [1], "paper": true}\n5\n', encoding="utf-8")
        self.assertEqual(debate.public(self.j.parent, True), [])

    def test_no_rows_writes_nothing(self):
        self.assertIsNone(self.run_(Client(), date="2026-12-18"))
        self.assertFalse((self.j.parent / "debate.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
