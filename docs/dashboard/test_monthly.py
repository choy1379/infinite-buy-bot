"""py -3 -B docs/dashboard/test_monthly.py   (네트워크 없음, 임시 폴더에만 씀. tests/ 가 아닌 이유는 monthly.py 와 같음: 봇이 재시작되지 않게)

금액은 전부 지어낸 표식(777…)이라, 공개분에 777 이 보이면 새어 나간 것이다."""
import contextlib
import datetime as dt
import json
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

import monthly as M
from laoer.dashboard import decrypt, encrypt

D = dt.date
DAYS = lambda a, b, off=(): [x for i in range((b - a).days + 1) if (x := a + dt.timedelta(i)).weekday() < 5 and x not in off]
OPEN = {M.US: DAYS(D(2026, 12, 1), D(2027, 2, 26), [D(2026, 12, 25), D(2027, 1, 1)]), M.KR: DAYS(D(2026, 12, 1), D(2027, 2, 26), [D(2026, 12, 25), D(2026, 12, 31), D(2027, 1, 1)])}
JAN1, FEB1 = (dt.datetime(2027, m, 1, 8, 20, tzinfo=M.KST) for m in (1, 2))
LABS_US, LABS_KR = ("gaptqqq", "gaporb", "retest", "lasthour", "regime"), ("krlev", "krgap1", "krsurge")


def ustrade(closed, pnl, fees, mode="gap", date=None):
    return dict(date=date or closed, symbol="SOXL", closed=f"{closed}T20:58:00+00:00", pnl=str(pnl), fees=str(fees), basis=dict(entryMode=mode))


class Box(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.bot, self.lg, self.said, self.docs = Path(t.name) / "bot", Path(t.name) / "lg", [], []
        self.put("config.toml", "[daytrade]\nbudget_usd = 7200\n[krtrade]\nbudget_krw = 5000000\n")
        for x in ("", *LABS_US):
            self.us(x, [])
        for x in ("", *LABS_KR):
            self.kr(x, [], [])
        (self.lg / "paper_league").mkdir(parents=True)
        self.league(D(2027, 2, 26))

    def put(self, name, text):
        p = self.bot / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def us(self, lab, trades, skip=(), hold=0, late=()):
        d = f"state-paper/{lab}" if lab else "state"
        self.put(f"{d}/daytrade.json", json.dumps(dict(paper=dict(trades=trades), live=dict(trades=[ustrade("2026-12-28", 777000, 1)]))))
        self.put(f"{d}/daytrade_engine.json", json.dumps(dict(paper=dict(positions=[{}] * hold))))
        self.put(f"{d}/daytrade.log", "\n".join([f"{x + dt.timedelta(1)} 06:00:11,604 INFO laoer.notify: [모의 알림] [단타] 오늘 결과 {x:%m/%d} · 0건 · +$0.00 · 장부 $7,200.00 | 복기 없음 / 모의 실행" for x in OPEN[M.US] if x not in skip]
                                                + [f"{x + dt.timedelta(1)} 00:00:59,666 INFO laoer.daytrade.engine: 갭 따라가기: 1799초 늦게 깨어 오늘은 건너뜀" for x in late]))

    def kr(self, lab, trades, book, skip=(), late=()):
        d = f"state-paper/{lab}" if lab else "state"
        self.put(f"{d}/krtrade/engine.json", json.dumps(dict(trades=trades, positions=[])))
        self.put(f"{d}/krtrade/journal.jsonl", "\n".join(map(json.dumps, book)))
        say = "INFO laoer.notify: [알림] [국장·모의] 오늘 갭 매매 안 함 |" if not lab else "INFO laoer.krtrade.engine: 갭 메모:"
        self.put(f"{d}/krtrade.log", "\n".join(f"{x} 09:01:00,841 {say} " + ("늦음 (09:10 넘어 켜짐)" if x in late else "갭 -0.25% < ±1.5%, 안 삼") for x in OPEN[M.KR] if x not in skip))

    def league(self, last, start=D(2026, 12, 21)):
        p = self.lg / "paper_league" / "paper_league.db"
        p.unlink(missing_ok=True)
        with contextlib.closing(sqlite3.connect(p)) as db, db:
            db.executescript("CREATE TABLE meta(key, value); CREATE TABLE equity(date, player, equity); CREATE TABLE orders(player, fill_date, symbol, side, filled_qty, fee, withheld)")
            db.executemany("INSERT INTO meta VALUES(?,?)", [("start_day", str(start)), ("start_cash", "7200"), ("last_day", str(last))])
            for w in M.PLAYERS:
                for i, x in enumerate(x for x in OPEN[M.US] if start <= x <= last):
                    db.execute("INSERT INTO equity VALUES(?,?,?)", (str(x), w, 7200 + (72 if i % 2 else 0)))
                db.executemany("INSERT INTO orders VALUES(?,?,?,?,?,?,?)", [(w, "2026-12-22", "SOXX", "buy", 5, 7.0, 0), (w, "2026-12-29", "SOXX", "sell", 5, 2.0, 1.0), (w, "2026-12-29", "SGOV", "sell", 5, 1.0, 0), (w, "2027-01-05", "QQQ", "sell", None, None, None)])

    def run_(self, now, strict=True, **k):
        fail = k.pop("publish", None)
        def pub(bot, store, trial, bad, at):
            if fail:
                raise OSError("끊김")
            self.docs.append(json.loads(M.pack(store, trial, bad, at, "pw", encrypt)))
        M.run(self.bot, self.lg, now, strict, lambda: OPEN, pub, lambda b, text: self.said.append(text))

    def rows(self, month, doc=None):
        full = json.loads(decrypt("pw", (doc or self.docs[-1])["secret"]))
        return {r["id"]: r for r in next(m for m in full["months"] if m["month"] == month)["rows"]}


class Report(Box):
    def test_books(self):
        self.us("", [ustrade("2026-12-22", 777, 1), ustrade("2026-12-28", 72, 5), ustrade("2026-12-29", -144, 5), ustrade("2026-12-30", 777, 1, "orb")])
        self.us("lasthour", [ustrade("2027-01-04", 36, 4, "lasthour", date="2026-12-31"), ustrade("2027-01-01", 72, 4, date="2026-12-31") | dict(closed="2027-01-01T02:00:00+00:00")], hold=1, skip=[D(2026, 12, 24)])
        self.us("gaporb", [], late=[D(2026, 12, 29)])
        real, mock = dict(date="2026-12-21", symbol="233740", qty=209, entry=4755, exit=4740, pnl=-777, reason="flat"), dict(date="2026-12-28", symbol="233740", qty=100, entry=5000, exit=5100, pnl=9700, reason="flat")
        line = lambda t, paper, setup="gap": dict(kind="trade", paper=paper, setup=setup, date=t["date"], symbol=t["symbol"], fill_price=str(t["entry"]))
        orb = dict(date="2026-12-23", symbol="010060", qty=6, entry=193900, exit=190700, pnl=-21833, reason="stop")
        self.kr("", [real, orb, mock], [line(real, False), line(orb, True, "orb"), line(mock, True)], skip=[D(2026, 12, 21), D(2026, 12, 22), D(2026, 12, 28)])
        self.kr("krlev", [], [], late=[D(2026, 12, 24)])
        self.put("paper-lab/krsurge.toml", "[krtrade]\nentry_mode = 'surge'\n")                                  # 예산은 config.toml 것
        cut = lambda pnl, how: f"2026-12-28 15:18:04,002 INFO laoer.krtrade.engine: 000001 청산 기록: 사유 flat, 10,000 → 9,000 × 1주, 손익 {pnl}원 (수수료·세금 100원, {how})"
        self.put("state-paper/krsurge/krtrade.log", "\n".join([cut(-1100, "모의")] * 31 + [cut(777, "실전"), "2026-12-28 15:40:01,569 INFO laoer.notify: [모의 알림] [국장·모의] 2026-12-28 장 마감 요약 | 감시 22종목"]))
        self.run_(JAN1)
        r = self.rows("2026-12")
        x = r["us"]["month"]
        self.assertEqual((x["n"], x["pnl"], x["fee"], x["pct"], x["miss"]), (2, -72, 10, -.01, 0))         # 시작 전·실전·다른 규칙 거래는 뺌
        self.assertAlmostEqual(x["mdd"], 144 / 7272, 5)
        self.assertEqual((r["lasthour"]["month"]["n"], r["lasthour"]["month"]["pnl"], r["lasthour"]["month"]["miss"], r["lasthour"]["hold"]), (1, 72, 1, 1))      # 뉴욕 날짜로 판 날, 안 판 것은 1월로
        self.assertEqual(r["gaporb"]["month"]["miss"], 1)
        self.assertEqual((r["kr-before"]["month"]["n"], r["kr-before"]["month"]["miss"]), (0, 2))               # 12-21 실제 거래는 모의가 아님
        x = r["kr"]["month"]
        self.assertEqual((x["n"], x["pnl"], x["fee"], x["pct"], x["miss"]), (1, 9700, 300, .00194, 0))          # 휴장일(12-25, 12-31)은 빠진 날이 아님
        self.assertEqual(r["krlev"]["month"]["miss"], 1)
        x = r["krsurge"]["month"]
        self.assertEqual((x["n"], x["pnl"], x["fee"], x["pct"], x["miss"]), (31, -34100, 3100, -.00682, 3))       # 30건이 넘어도 다 셈
        self.assertEqual(r["krsurge"]["verdict"], "끌 것")
        x = r["player1_trend_vol"]["month"]
        self.assertEqual((x["n"], x["fee"], x["miss"]), (1, 11, 0))
        self.assertEqual({r[k]["verdict"] for k in r if k != "krsurge"}, {"계속 보기"})
        self.run_(FEB1)
        r = self.rows("2027-01")
        self.assertEqual((r["lasthour"]["month"]["pnl"], r["lasthour"]["total"]["pnl"], r["lasthour"]["total"]["miss"]), (36, 108, 1))
        self.assertIsNone(r["kr-before"]["month"])
        self.assertEqual(r["kr-before"]["total"]["miss"], 2)

    def test_once_and_kept(self):
        self.run_(dt.datetime(2026, 12, 31, 23, tzinfo=M.KST))
        self.assertEqual((self.docs, self.said), ([], []))
        self.run_(JAN1)
        kept = json.loads((self.bot / "state/monthly.json").read_text("utf-8"))["months"]["2026-12"]
        self.us("", [ustrade("2026-12-28", 720, 0)])
        self.run_(JAN1)
        self.run_(FEB1)
        store = json.loads((self.bot / "state/monthly.json").read_text("utf-8"))["months"]
        self.assertEqual((list(store), store["2026-12"]), (["2026-12", "2027-01"], kept))      # 쌓은 달은 안 바뀜
        self.assertEqual(self.said, ["2026년 12월 결산 나왔어요", "2027년 1월 결산 나왔어요"])
        self.assertEqual([m["month"] for m in self.docs[-1]["months"]], ["2026-12", "2027-01"])

    def test_late_pc_and_failures(self):
        self.league(D(2026, 12, 30))
        with self.assertRaises(M.NotReady):
            self.run_(JAN1)
        self.assertFalse((self.bot / "state/monthly.json").exists())
        with self.assertRaises(OSError):
            self.run_(JAN1, strict=False, publish="실패")
        self.assertEqual(self.said, [])
        self.run_(JAN1, strict=False)                                                     # 쌓은 뒤 못 올렸으면 다음에 올리고 그때 알림
        self.assertEqual((self.rows("2026-12")["bm2_qqq"]["month"]["miss"], len(self.said)), (1, 1))
        self.league(D(2027, 2, 26))
        t = dict(date="2027-01-05", symbol="233740", fill_price="5000", kind="trade", paper=True, setup="gap")
        later = dict(date="2027-01-25", symbol="233740", qty=1, entry=5000, exit=9000, pnl=3990)      # 같은 값에 산 뒷날의 다른 거래: 가져오면 안 됨
        self.kr("", [later], [t], skip=[D(2027, 1, 5)])
        shutil.rmtree(self.bot / "state-paper/regime")
        self.run_(FEB1)                                                                    # 없앤 봇이나 금액이 밀려난 거래는 결산을 막지 않고 '기록 없음'
        jan = self.rows("2027-01")
        self.assertEqual((jan["regime"]["month"]["miss"], jan["kr"]["month"]["n"], jan["kr"]["month"]["miss"]), (20, 0, 1))

    def test_verdict(self):
        v = lambda n, pct, mdd: M.verdict(dict(n=n, pct=pct, pnl=pct, mdd=mdd))
        self.assertEqual([v(29, -.5, .5), v(29, .5, 0), v(30, -.1, .2), v(30, .1, .05), v(30, .1, .2)], ["계속 보기", "계속 보기", "끌 것", "실전 후보", "계속 보기"])

    def test_trial_is_apart(self):
        got = []
        M.trial(self.bot, self.lg, dt.datetime(2026, 12, 29, 9, tzinfo=M.KST), lambda: OPEN, lambda b, store, trial, bad, at: got.append(json.loads(M.pack(store, trial, bad, at, "pw", encrypt))))
        self.assertEqual((got[0]["trial"]["end"], got[0]["months"], self.said), ("2026-12-28", [], []))
        self.assertFalse((self.bot / "state/monthly.json").exists())
        self.run_(JAN1)
        self.assertIsNone(self.docs[-1]["trial"])
        self.assertEqual(self.docs[-1]["months"][0]["end"], "2026-12-31")

    def test_public_has_no_money(self):
        """공개분: 정해 둔 칸만, 금액·거래 목록·실제 반반(%도)은 암호문에만."""
        self.us("", [ustrade("2026-12-28", 777, 77.7)])
        old, M.combo_gap = M.combo_gap, lambda *a: dict(month=dict(start="2026-12-23", end="2026-12-31", real=.0777, mock=.01, usd=777), total=None)
        self.addCleanup(setattr, M, "combo_gap", old)
        self.run_(JAN1)
        d = self.docs[-1]
        full, box = json.loads(decrypt("pw", d["secret"])), d.pop("secret")
        self.assertEqual((full["months"][0]["combo"]["month"]["real"], full["months"][0]["rows"][0]["month"]["pnl"]), (.0777, 777))
        self.assertNotIn("777", json.dumps(d))
        self.assertEqual(set(d), {"at", "rule", "fail", "months", "trial"})
        self.assertEqual(set(d["months"][0]), {"month", "end", "at", "rows"})
        for r in d["months"][0]["rows"]:
            self.assertEqual(set(r), {"id", "group", "name", "hold", "verdict", "month", "total"})
            self.assertEqual(set(r["month"]) | set(r["total"]), {"n", "miss", "pct", "mdd", "cost"})
        M.combo_gap = lambda *a: None
        (self.bot / "state/monthly.json").unlink()
        self.run_(JAN1)
        self.assertEqual(len(self.docs[-1]["secret"]["ct"]), len(box["ct"]))      # 길이로도 실제 기록이 있는지 모름

    @unittest.skipUnless((M.LEAGUE / "combo_live" / "book.py").exists(), "실전 장부 코드는 서버 PC 에만 있음")
    def test_combo(self):
        """가짜 실전 장부: 100달러에 10주 사서 110 이 됨 + 입금 500 은 손익이 아님. 원본 장부는 안 바뀜."""
        sys.path.append(str(M.LEAGUE))
        from combo_live import book
        (self.lg / "combo_live").mkdir()
        live = self.lg / "combo_live" / "live.db"
        with contextlib.closing(book.connect(live)) as db, db:
            self.assertIsNone(M.combo_gap(self.lg, D(2026, 12, 1), D(2026, 12, 31)))
            book.meta(db, "start_day", "2026-12-22")
            for day, c in (("2026-12-22", 100), ("2026-12-31", 110), ("2027-01-29", 121)):
                db.execute("INSERT INTO px VALUES(?,?,?,?)", (day, "QQQ", c, c))
            at = dt.datetime(2026, 12, 23, tzinfo=dt.timezone.utc)
            book.add(db, at, "2026-12-23", "fill", symbol="QQQ", side="buy", qty=10, price=100, fee=0, split={"1": 10})
            book.add(db, at, "2027-01-05", "cash", amount=500, memo="입금", split={"1": 500})
        before = live.read_bytes()
        a, b = M.combo_gap(self.lg, D(2026, 12, 1), D(2026, 12, 31)), M.combo_gap(self.lg, D(2027, 1, 1), D(2027, 1, 31))
        self.assertAlmostEqual(a["month"]["real"], 100 / 7200)
        self.assertEqual(a["month"], a["total"])
        self.assertAlmostEqual(b["month"]["real"], 110 / 7300)
        self.assertAlmostEqual(b["total"]["real"], 210 / 7200)
        self.assertEqual((b["month"]["start"], b["month"]["end"], live.read_bytes()), ("2026-12-31", "2027-01-29", before))


if __name__ == "__main__":
    unittest.main()
