"""krlab.py: 모의 상태 읽기와, 공개 JSON 에 체결가·평단가·수량·원이 안 나가는지. 숫자는 전부 지어낸 것."""
import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import krlab as K  # noqa: E402


class KrLabTest(unittest.TestCase):
    def pack(self, state):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "paper-lab").mkdir()
            for n in K.RULES:
                (root / "paper-lab" / f"{n}.toml").write_text("[krtrade]\nbudget_krw = 500000\n", encoding="utf-8")
                if state is not None:
                    (root / "state-paper" / n / "krtrade").mkdir(parents=True)
                    (root / "state-paper" / n / "krtrade" / "engine.json").write_text(json.dumps(state), encoding="utf-8")
            seen = {}
            raw = K.pack(root, dt.datetime(2027, 1, 1, tzinfo=dt.timezone.utc), "pw", lambda pw, plain: seen.update(plain=plain) or {"mac": "x"}).decode("utf-8")
            return raw, json.loads(raw), json.loads(seen["plain"])

    def test_public_has_no_prices(self):
        state = dict(trades=[dict(date="2027-01-04", symbol="233740", qty=4321, entry=8765, exit=9999, pnl=12345, reason="flat")],
                     positions=[dict(date="2027-01-05", symbol="233740", qty=2468, entry=7654)],
                     gap=dict(date="2027-01-05", open=13579.0, prevClose=13000.0, gapPct="4.45"))
        raw, pub, sec = self.pack(state)
        x = pub["rules"][0]
        self.assertEqual((x["n"], x["wins"], x["losses"], x["pct"]), (1, 1, 0, 2.47))
        self.assertEqual([d["open"] for d in x["deals"]], [True, False])
        self.assertEqual(sec["krlev"]["deals"], [dict(fill=7654, avg=7654, qty=2468), dict(fill=8765, avg=8765, qty=4321)])
        for hidden in ("4321", "8765", "9999", "12345", "2468", "7654", "13579"):
            self.assertNotIn(hidden, raw)

    def test_reason_hides_amounts(self):
        self.assertEqual(K.reason("갭 +0.55% < ±1.5%, 안 삼"), "갭 +0.55% < ±1.5%, 안 삼")
        for note in ("진입 전에 이미 손절선(11,865) 밖, 안 삼", "1회 손실 한도 100,000원으로는 1주도 못 삼", "모르는 말 12,345원"):
            self.assertNotRegex(K.reason(note), r"\d,\d|원")

    def test_missing_state_is_not_zero(self):
        _, pub, sec = self.pack(None)
        self.assertEqual((pub["rules"][0].get("n"), sec), (None, {}))
        self.assertTrue(pub["rules"][0]["error"])


if __name__ == "__main__":
    unittest.main()
