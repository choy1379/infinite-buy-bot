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

HEAD = """조건: 뉴욕 11:00 매수 → 14:00 매도, 아래 돈 안에서만.

## 매매 표

| 한국 날짜 | 뉴욕 날짜 | 수량 | 순손익 | 순손익 % | 보유 중 최저가 | 그때 손실 | 메모 |
|---|---|---|---|---|---|---|---|
"""


def row(day, gain, low):
    return f"| {day} | x | 7주 | {gain} | +1% | $9.99 | {low} | 메모 |\n"


class MaxFeeTest(unittest.TestCase):
    def read(self, body, log="", now=dt.datetime(2027, 1, 4, 17, tzinfo=dt.timezone.utc)):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.md"
            p.write_text(body, encoding="utf-8")
            (Path(d) / "a.log").write_text(log, encoding="utf-8")
            seen = {}
            enc = lambda pw, plain: seen.update(plain=plain) or {"data": "x"}
            raw = M.pack(p, now, "pw", enc, Path(d) / "a.log", ext=Path(d) / "no", note=Path(d) / "no").decode("utf-8")
            return raw, json.loads(raw), json.loads(seen["plain"]) if seen else None

    def test_parse_and_public(self):
        body = HEAD + row("2027-01-04", "+$1,111.11", "-$222.22 (-2.3%)") + row("2027-01-05", "-$333.33", "기록 없음") + row("2027-01-06", "$0.00", "+$5.00") \
            + row("2027-01-07", "기록 없음", "-$999.99") + row("2027-13-07", "+$444.44", "-$1") + "| 2027-01-08 | 칸 모자람 |\n\n뒤의 글\n"
        raw, pub, sec = self.read(body)
        self.assertEqual(set(pub), {"at", "error", "n", "win", "loss", "bad", "soxs", "today", "dip", "dipLive", "dipSoxx", "ext", "surgeLive", "krLive", "secret"})
        self.assertEqual((pub["n"], pub["win"], pub["loss"], pub["bad"], pub["error"]), (3, 1, 1, 3, None))
        self.assertEqual({k: sec[k] for k in ("pnl", "worst", "noWorst")}, dict(pnl=777.78, worst=-222.22, noWorst=1))
        for money in ("$", "1111", "1,111", "222.22", "333.33", "777.78"):
            self.assertNotIn(money, raw)

    @unittest.skipUnless((M.DESK / "drop_alert.py").exists(), "매매 프로그램이 이 PC 에만 있음")
    def test_soxs_and_pot(self):
        cells = "| 2027-01-0{} | 2027-01-0{} | +4.5% | 23:31 | 00:00 | 7주 | $9.00 | $9.99 | $0.10 | {} | +1.00% |{} 메모 |\n"
        body = "## SOXS 시험 매매\n\n| 한국 날짜 | SOXS 순손익 |\n|---|---|\n" + cells.format(5, 4, "-$11.11", "") + "\n" + HEAD
        _, pub, sec = self.read(body)
        self.assertEqual((pub["n"], pub["soxs"]), (0, dict(n=1, win=0, loss=1, bad=0)))
        self.assertEqual((sec["soxsPnl"], sec["pot"]), (-11.11, 1048.44))

    def test_today(self):
        L = lambda t, s: f"2027-01-04 {t}:00,123 INFO {s}\n"
        go = lambda *a: self.read(HEAD, "".join(L(*x) for x in a))
        day = ("22:25", "2027-01-04 시작")
        raw, pub, sec = go(day, ("23:29", "open SOXX 프리장 -4.567%"), ("00:50", "buy SOXX 프리장 -4.600%"), ("01:00", "SOXL 77주 매수 완료 | 산 가격 $88.88 · 총 $1 · 수수료 $1"))
        self.assertEqual((pub["today"]["slot"], pub["today"]["drop"], pub["today"]["soxl"], pub["today"]["soxs"]), ("buy", -4.6, "01:00", "23:31"))
        self.assertEqual(sec["today"], dict(deal=dict(sym="SOXL", state="held", qty=77, buy="$88.88", at="01:00")))
        for hidden in ("77", "88.88", "held", "state"):
            self.assertNotIn(hidden, raw)
        ok, bad = ("23:29", "open SOXX 프리장 -1.245%"), "{} 시세 실패: 조건을 판단하지 않음"
        self.assertEqual([go(day, *z)[1]["today"]["fail"] for z in ([ok, ("23:30", bad.format("open"))], [ok, ("00:50", bad.format("buy"))], [("23:30", bad.format("open"))])], [False, True, True])
        buy = ("23:31", "SOXS 77주 매수 완료 | 산 가격 $88.88 · 총 $1")
        sold = go(day, buy, ("23:40", "SOXS 손절: 산 값보다 5% 넘게 내려 지금 팝니다 | 글"), ("23:41", "SOXS 전량 매도 완료 | 판 가격 $1 · 산 가격 $2 · 77주 / 실현 손익 -$1,234.50 (-5.10%, 글)"))[2]["today"]["deal"]
        self.assertEqual((sold["state"], sold["gain"], sold["at"]), ("sold", -1234.5, "23:41"))
        nxt = ("22:25", "2027-01-05 시작")
        self.assertEqual(go(day, buy, nxt)[2]["today"], dict(deal=dict(sym="SOXS", state="held", qty=77, buy="$88.88", at="23:31", old=True)))     # 어제 산 것을 판 기록이 없음
        self.assertFalse(go(day, buy, nxt, ("22:26", "SOXS 지난 매매 정리: 글 | 글"))[2]["today"]["deal"])
        self.assertEqual(go(day, ("23:31", "SOXS ⚠️ 3주 못 팖, 5분마다 다시 시도 | 글"))[2]["today"]["deal"]["state"], "left")
        self.assertTrue(go(day, ("01:00", "실제 매수 실패"))[2]["today"]["deal"]["error"])
        self.assertNotIn("error", go(day, ("01:00", "실제 매수 실패"), ("01:01", "SOXL 안 샀음 | 글"))[2]["today"]["deal"])
        for now, past, late, old in ((dt.datetime(2027, 1, 4, 15, tzinfo=dt.timezone.utc), False, False, None), (dt.datetime(2027, 1, 5, 15, tzinfo=dt.timezone.utc), True, True, True)):
            _, pub, sec = self.read(HEAD, L(*day) + L(*buy), now)
            self.assertEqual((pub["today"]["past"], pub["today"]["late"], sec["today"]["deal"].get("old")), (past, late, old))
        self.assertEqual((go()[1]["today"], go(("22:25", "2027-07-05 건너뜀 (휴장일)"))[1]["today"]["skip"], go(("22:25", "2027-07-06 시작"))[1]["today"]["soxl"]), (None, True, "00:00"))

    def test_dip(self):
        now = dt.datetime(2027, 1, 4, 14, tzinfo=dt.timezone.utc)     # 뉴욕 09:00
        with tempfile.TemporaryDirectory() as d:
            lots = Path(d) / "lots"
            self.assertEqual(M.dip(Path(d), now)[1], dict(pnl=0, held=[]))
            lots.mkdir()
            order = lambda side, n, closed=True: dict(side=side, filled=n, closed=closed)
            done = lambda gain, left: dict(done=True, orders={}, result=dict(gain=gain, left=left), due="2027-01-08")
            for day, st in (("2026-12-28", done(11.11, 0)), ("2026-12-29", done(-22.22, 0)), ("2026-12-30", dict(done=True, orders={}, result=None)),
                            ("2026-12-31", dict(done=False, orders={"a": order("BUY", 9), "b": order("SELL", 2)}, result=None, due="2027-01-08"))):
                (lots / f"{day}.json").write_text(json.dumps(st), encoding="utf-8")
            pub, sec = M.dip(Path(d), now)
            self.assertEqual((pub, sec["pnl"]), (dict(n=2, win=1, loss=1), -11.11))
            self.assertEqual([(x["qty"], x["left"]) for x in sec["held"]], [(7, False)])
            late = M.dip(Path(d), dt.datetime(2027, 1, 11, 14, tzinfo=dt.timezone.utc))[1]["held"]     # 파는 날(01-08)이 지났는데 남음
            self.assertEqual([(x["qty"], x["left"]) for x in late], [(7, True)])
            self.assertEqual(M.dip(Path(d), now.replace(hour=20, minute=55)), (None, None))     # 뉴욕 15:55: 매매 프로그램이 쓰는 시간
            open_order = dict(done=False, orders={"a": order("BUY", 0, False)}, result=None)
            (lots / "2027-01-01.json").write_text(json.dumps(open_order), encoding="utf-8")
            self.assertEqual(M.dip(Path(d), now), (None, None))
            (lots / "2027-01-01.json").write_text("{", encoding="utf-8")
            self.assertEqual(M.dip(Path(d), now), (None, None))
        self.assertEqual(M.dip(Path("no-such-dir"), now), (None, None))

    def test_switch(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(M.switch(Path(d)), (False, None))
            (Path(d) / "LIVE").touch()
            log = "2027-01-04 05:55:00,591 INFO SOXX 139.45 -2.22%\n2027-01-04 05:55:01,000 INFO SOXL 급락 5일 · 신호 | SOXX -4.5% ($1.00)\n"
            (Path(d) / "dip.log").write_text(log, encoding="utf-8")
            self.assertEqual(M.switch(Path(d)), (True, dict(at="2027-01-04 05:55", pct=-2.22, fail=False)))
            (Path(d) / "dip.log").write_text(log + "2027-01-05 05:55:00,000 INFO SOXL 급락 5일 · 신호를 확인 못 함: 오늘은 안 삼 | x\n", encoding="utf-8")
            self.assertEqual(M.switch(Path(d))[1], dict(at="2027-01-05 05:55", pct=None, fail=True))
        self.assertEqual(M.switch(Path("no-such-dir")), (None, None))

    def test_after_hours(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(M.after_hours(Path(d)), dict(live=False, pre=None, aft=None))
            (Path(d) / "ext.log").write_text("2027-01-04 18:30:01,000 INFO pre SOXX 142.10 기준 139.00 +2.23%\n"
                "2027-01-05 06:05:01,000 INFO aft SOXX 138.00 기준 139.00 -0.72%\n"
                "2027-01-05 18:30:02,000 INFO 프리장 2% · 신호를 확인 못 함: 안 삼 | x\n", encoding="utf-8")
            r = M.after_hours(Path(d))
            self.assertEqual(r["pre"], dict(at="2027-01-05 18:30", pct=None, fail=True))
            self.assertEqual(r["aft"], dict(at="2027-01-05 06:05", pct=-0.72, fail=False))
        self.assertIsNone(M.after_hours(Path("no-such-dir")))

    def test_ext_deals(self):
        with tempfile.TemporaryDirectory() as d:
            def line(at, day, text):
                return f"{at}:00,000 INFO {day} {text} | 산 가격 $1.00\n"
            gain = lambda g: f"전량 매도 완료 | 판 가격 $1.00 · 10주 / 실현 손익 {g} (+1.00%, 토스가 알려준 수수료 포함)"
            log = (line("2027-01-04 18:30", "2027-01-04", "SOXL 10주 매수 완료") * 2      # 알림을 못 보내면 같은 줄이 또 적힘
                   + f"2027-01-04 23:25:00,000 INFO 2027-01-04 SOXL {gain('$5.50')}\n" * 2
                   + line("2027-01-05 06:05", "2027-01-04", "SOXL 7주 매수 완료")
                   + line("2027-01-05 09:55", "2027-01-04", "SOXL ⚠️ 3주 못 팖, 5분마다 다시 시도")
                   + line("2027-01-05 18:30", "2027-01-05", "SOXS 4주 매수 완료")
                   + f"2027-01-05 23:25:00,000 INFO 2027-01-05 SOXS {gain('-$2.25')}\n"
                   + line("2027-01-06 06:05", "2027-01-05", "SOXS 안 샀음")
                   + line("2027-01-06 18:30", "2027-01-06", "SOXL 2주 매수 완료")
                   + line("2027-01-07 06:05", "2027-01-06", "SOXL 안 샀음"))
            (Path(d) / "ext.log").write_text(log, encoding="utf-8")
            pub, sec = M.ext_deals(Path(d))
            self.assertEqual(pub, dict(pre=dict(n=2, win=1, loss=1), aft=dict(n=0, win=0, loss=0)))
            self.assertEqual((sec["pre"]["pnl"], sec["pre"]["last"]["sym"], [h["qty"] for h in sec["pre"]["held"]]), (3.25, "SOXS", [2]))
            self.assertEqual(sec["aft"]["held"], [dict(day="2027-01-04", sym="SOXL", qty=7, state="left")])
            self.assertNotRegex(json.dumps(pub), r"SOX|\$|qty")
        self.assertEqual(M.ext_deals(Path("no-such-dir")), (None, None))

    def test_notes_and_switches(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "n.json"
            f.write_text(json.dumps({"from": "1/1", "to": "2/1", "rows": [{"name": "가", "n": 3, "win": 2, "pnl": 9871, "bad": -9872}], "kr": {"first": "2027-01-05", "krw": 9873, "at": "1/1"}}), encoding="utf-8")
            pub, sec = M.notes(f)
            self.assertNotIn("987", json.dumps(pub))
            self.assertEqual((sec["cmp"], sec["krw"]["v"]), ([[9871, None, -9872]], 9873))
            f.write_text('{"mode": "live"}', encoding="utf-8")
            self.assertEqual((M.notes(f), M.kr_live(f), M.kr_live(Path(d) / "x")), (({}, {}), True, None))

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
