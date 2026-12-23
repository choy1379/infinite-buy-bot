"""maxfee.py: 기록 읽기와, 공개 JSON 에 금액이 평문으로 안 나가는지. 숫자는 전부 지어낸 것.
tests/ 가 아니라 여기 두는 이유: tests/ 가 바뀌면 서버 자동 배포가 봇을 재시작한다."""
import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import maxfee as M  # noqa: E402

HEAD = """조건: 뉴욕 11:00 매수 → 14:00 매도, 한 번에 $4,321 이내.

## 매매 표

| 한국 날짜 | 뉴욕 날짜 | 수량 | 순손익 | 순손익 % | 보유 중 최저가 | 그때 손실 | 메모 |
|---|---|---|---|---|---|---|---|
"""


def row(day, gain, low):
    return f"| {day} | x | 7주 | {gain} | +1% | $9.99 | {low} | 메모 |\n"


class MaxFeeTest(unittest.TestCase):
    def read(self, body):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.md"
            p.write_text(body, encoding="utf-8")
            seen = {}
            enc = lambda pw, plain: seen.update(plain=plain) or {"data": "x"}
            raw = M.pack(p, dt.datetime(2027, 1, 1, tzinfo=dt.timezone.utc), "pw", enc).decode("utf-8")
            return raw, json.loads(raw), json.loads(seen["plain"]) if seen else None

    def test_parse_and_public(self):
        body = HEAD + row("2027-01-04", "+$1,111.11", "-$222.22 (-2.3%)") + row("2027-01-05", "-$333.33", "기록 없음") + row("2027-01-06", "$0.00", "+$5.00") \
            + row("2027-01-07", "기록 없음", "-$999.99") + row("2027-13-07", "+$444.44", "-$1") + "| 2027-01-08 | 칸 모자람 |\n\n뒤의 글\n"
        raw, pub, sec = self.read(body)
        self.assertEqual(set(pub), {"at", "error", "n", "win", "loss", "bad", "secret"})
        self.assertEqual((pub["n"], pub["win"], pub["loss"], pub["bad"], pub["error"]), (3, 1, 1, 3, None))
        self.assertEqual(sec, dict(pnl=777.78, worst=-222.22, noWorst=1, budget="$4,321"))
        for money in ("$", "1111", "1,111", "222.22", "333.33", "777.78", "4,321", "4321"):
            self.assertNotIn(money, raw)

    def test_empty(self):
        _, pub, sec = self.read(HEAD)
        self.assertEqual((pub["n"], sec["pnl"], sec["worst"]), (0, None, None))

    def test_broken(self):
        _, pub, sec = self.read("표 없음\n")
        self.assertEqual((pub["n"], pub["win"], sec), (None, None, None))
        self.assertIn("표", pub["error"])
        self.assertIn("없음", M.parse(Path("no-such-file.md"))[0]["error"])


if __name__ == "__main__":
    unittest.main()
