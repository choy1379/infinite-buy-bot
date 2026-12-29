"""krlab.py: 모의 상태 읽기와, 공개 JSON 에 체결가·평단가·수량·원이 안 나가는지. 숫자는 전부 지어낸 것."""
import datetime as dt
import json
import time
import os
import sys
import tempfile
import unittest
from unittest import mock
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import krlab as K  # noqa: E402

K.BTC = Path("no-such-folder")      # 이 PC 에서 진짜로 도는 봇 기록을 읽지 않게
K.BTCM = Path("no-such-folder")
K.BTCF = Path("no-such-folder")
K.BTCL = Path("no-such-folder")
K.BTCR = Path(tempfile.mkdtemp())      # 반대 모의의 시세 저장도 임시 폴더에
def flat_tape(ask):      # 네트워크를 타지 않게: 값이 그대로인 1초 시세
    k, v = ask.split("=")
    a = int(v) // 1000 if k == "startTime" else int(v)
    return [dict(a=i, T=i * 1000, p="50000", q="1", m=False) for i in range(a, a + 700)]


K.agg = flat_tape


class KrLabTest(unittest.TestCase):
    def pack(self, state, log=""):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "paper-lab").mkdir()
            (root / "config.toml").write_text("[krtrade]\nbudget_krw = 500000\n", encoding="utf-8")
            for n in K.RULES:
                if state is not None:
                    d = root / "state" if n == "kr" else root / "state-paper" / n
                    (d / "krtrade").mkdir(parents=True)
                    (d / "krtrade" / "engine.json").write_text(json.dumps(state), encoding="utf-8")
                    (d / "krtrade.log").write_text(log, encoding="utf-8")
            seen = {}
            raw = K.pack(root, dt.datetime(2027, 1, 1, tzinfo=dt.timezone.utc), "pw", lambda pw, plain: seen.update(plain=plain) or {"mac": "x"}).decode("utf-8")
            return raw, json.loads(raw), json.loads(seen["plain"])

    def test_public_has_no_prices(self):
        cut = lambda day, pnl, how: f"{day} 15:18:04,002 INFO laoer.krtrade.engine: 233740 청산 기록: 사유 flat, 8,765 → 9,999 × 4321주, 손익 {pnl}원 (수수료·세금 777원, {how})\n"
        log = cut("2026-12-21", -55555, "실전") + cut("2026-12-22", -44444, "모의") + cut("2027-01-04", "+12345", "모의") \
            + "2027-01-01 09:12:04,203 WARNING laoer.daytrade.papertoss: 토스 호출 한도(429)\n2027-01-01 09:12:04,204 WARNING laoer.krtrade.engine: 환산 손절가(6,543원): [429 x]\n2027-01-01 09:13:04,204 ERROR laoer.krtrade.engine: tick 오류\n"
        log += "2027-01-04 09:01:07,000 INFO laoer.notify: [알림] [국장·모의] 갭 따라가기 233740 예시 매수 | 시가 13,579 (전날 13,000, 갭 +4.45%) / 4321주 @ 8,765원, 손절\n" \
            + "2027-01-06 09:01:08,000 INFO laoer.notify: [모의 알림] [국장·모의] 000003 새이름 매수 | 4321주 @ 8,765원 (신호 09:01 1.0)\n"
        state = dict(trades=[dict(date="2026-12-22", symbol="233740", qty=1, entry=8765, exit=1, pnl=-44444), dict(date="2027-01-04", symbol="233740", qty=4321, entry=8765, exit=9999, pnl=12345)],
                     positions=[dict(date="2027-01-05", symbol="233740", qty=2468, entry=7654, entry_time="09:31")],
                     gap=dict(date="2027-01-05", open=13579.0, prevClose=13000.0, gapPct="4.45"))
        raw, pub, sec = self.pack(state, log)
        self.assertEqual([r["n"] for r in pub["rules"]], [1, 2, 2, 2])       # 갭 봇은 12-23 부터, 실전 줄은 어디서도 안 셈
        x = pub["rules"][0]
        self.assertEqual((x["warn"], x["hold"], x["deals"][0]["name"]), (dict(n=2, limit=1, error=1, last="09:13"), 1, "예시"))
        self.assertEqual((x["n"], x["wins"], x["losses"], x["pct"]), (1, 1, 0, 2.47))
        self.assertEqual([d["open"] for d in x["deals"]], [True, False])
        self.assertEqual(sec["kr"]["deals"], [dict(fill=7654, avg=7654, qty=2468, pnl=None, sell=None, at="2027-01-05 09:31"), dict(fill=8765, avg=8765, qty=4321, pnl=12345, sell=9999, at="2027-01-04 09:01")])
        self.assertEqual([d["pct"] for d in x["deals"]], [None, 0.03])
        self.assertEqual(sec["kr"]["base"], 500000)
        for hidden in ("4321", "8765", "9999", "12345", "2468", "7654", "13579", "6,543", "44444", "55555", "500000", "09:01", "09:31"):
            self.assertNotIn(hidden, raw)

    def test_us(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config.toml").write_text("[daytrade]\nbudget_usd = 1000\n", encoding="utf-8")
            t = lambda sym, mode, pnl: dict(date="2027-01-04", symbol=sym, qty=43, entry="27.14", exit="27.40", pnl=pnl, opened="2027-01-04T20:00:34+00:00", closed="2027-01-05T14:30:25+00:00", basis=dict(entryMode=mode))
            for n in ("us", "lasthour"):
                d = root / "state" if n == "us" else root / "state-paper" / n
                d.mkdir(parents=True)
                (d / "daytrade.json").write_text(json.dumps(dict(paper=dict(trades=[t("OLDMARK", "orb", "-99"), t("USMARK", "gap", "6.99")]))), encoding="utf-8")
                (d / "daytrade_engine.json").write_text(json.dumps(dict(paper=dict(positions=[dict(symbol="HOLDMARK", qty=10, exit_qty=4, entry="31.31", opened="2027-01-05T15:00:00+00:00", basis=dict(entryMode="gap"))], day=dict(date="2027-01-05", close="2027-01-05T13:00:00-05:00", gap=dict(note="no_open"))))), encoding="utf-8")
                (d / "daytrade.log").write_text("2027-01-05 23:50:00,1 WARNING laoer.x: $55.55\n2027-01-06 02:10:00,1 ERROR laoer.x: y\n2027-01-05 03:00:00,1 ERROR laoer.x: 전날 장\n2027-01-05 14:20:00,1 ERROR laoer.x: 장 열기 전\n2027-01-06 03:20:00,1 ERROR laoer.x: 일찍 닫은 뒤\n", encoding="utf-8")
            (root / "state" / "daytrade.pid").write_text(str(os.getpid()), encoding="utf-8")
            (root / "state-paper" / "lasthour" / "daytrade.pid").write_text("999999999", encoding="utf-8")
            (root / "state-paper" / "retest").mkdir()
            (root / "state-paper" / "retest" / "daytrade_engine.json").write_text('{"paper": {"day": {"date": "2027-01-05"}}}', encoding="utf-8")
            seen = {}
            raw = K.pack(root, dt.datetime(2027, 1, 5, 18, tzinfo=dt.timezone.utc), "pw", lambda pw, plain: seen.update(plain=plain) or {}).decode("utf-8")
        us, sec = {x["name"]: x for x in json.loads(raw)["us"]}, json.loads(seen["plain"])
        self.assertEqual((us["us"]["n"], us["us"]["pct"], us["lasthour"]["n"], us["lasthour"]["losses"]), (1, 0.7, 2, 1))       # 갭 봇은 갭 거래만
        self.assertEqual(us["us"]["warn"], dict(n=2, limit=0, error=1, last="02:10"))       # 뉴욕 하루 = 한국 이틀에 걸침
        self.assertEqual((us["us"]["deals"][1]["date"], us["us"]["deals"][1]["day"], us["us"]["day"]["reason"]), ("2027-01-05", "2027-01-04", "시가를 못 받아 안 삼"))
        self.assertEqual([(x["symbol"], x["qty"], x["at"]) for x in sec["us"]["deals"]], [("HOLDMARK", 6, "2027-01-06 00:00"), ("USMARK", 43, "2027-01-05 05:00")])
        self.assertTrue(us["regime"]["error"])
        self.assertIn("일찍 닫는 날", us["lasthour"]["day"]["reason"])
        self.assertEqual((sec["us"]["base"], "base" in raw), (1000, False))
        self.assertEqual((us["retest"]["error"], us["retest"]["n"]), (None, 0))       # 아직 판 적 없는 새 봇
        self.assertEqual(len(seen["plain"]), K.BLOCK)
        self.assertEqual([us[n]["alive"] for n in ("us", "lasthour", "retest")], [True, False, False])
        with tempfile.TemporaryDirectory() as tmp:      # 번호를 물려받은 다른 프로그램: pid 파일이 그 프로세스보다 먼저 써짐
            p = Path(tmp) / "daytrade.pid"
            p.write_text(str(os.getpid()), encoding="utf-8")
            os.utime(p, (1, 1))
            self.assertEqual(K.bot_alive(Path(tmp)), os.name != "nt")
            p.write_text(str(os.getpid()), encoding="utf-8")
            beat, now = Path(tmp) / "daytrade.beat", time.time()
            beat.touch()
            self.assertTrue(K.bot_alive(Path(tmp)))
            os.utime(p, (now - 3600, now - 3600))
            with mock.patch.object(K, "started", return_value=0):
                os.utime(beat, (now - 1500, now - 1500))      # 이번에 켠 뒤 남긴 신호가 25분 전
                self.assertFalse(K.bot_alive(Path(tmp)))
                os.utime(beat, (now - 7200, now - 7200))      # 지난번에 켠 봇이 남긴 것 (옛 코드로 다시 켬)
                self.assertTrue(K.bot_alive(Path(tmp)))
        for hidden in ("MARK", "27.14", "27.4", "31.31", "6.99", "43", "55.55", "05:00"):
            self.assertNotIn(hidden, raw)

    def test_btc(self):
        t = lambda at, side, before, cost: dict(side=side, open=int(dt.datetime.fromisoformat(at).timestamp()), close=int(dt.datetime.fromisoformat(at).timestamp()) + 60, qty=0.019, entry=66666.6, exit=66777.7, why="손절",
                                                before_cost=before, cost=cost, after_cost=round(before - cost, 4))
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(K, "BTC", Path(tmp)):
            now = dt.datetime(2027, 1, 5, 1, tzinfo=dt.timezone.utc)
            (K.BTC / "state.json").write_text(json.dumps(dict(pos=dict(s=-1, q=0.019, t=1799110500), day="2027-01-05", halt=False)), encoding="utf-8")
            self.assertEqual((K.btc(now)[0]["n"], K.btc(now)[0]["deals"], K.btc(now)[0]["hold"]), (0, [], "숏"))       # 첫 거래 전
            (K.BTC / "trades.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in (t("2027-01-05T08:58:00+09:00", "롱", -1.11, 1.4), t("2027-01-05T09:10:00+09:00", "숏", 4.44, 1.4))), encoding="utf-8")
            seen = {}
            K.compute([json.loads(x) for x in (K.BTC / "trades.jsonl").read_text(encoding="utf-8").splitlines()], now.timestamp())
            raw = K.pack(Path(tmp) / "none", now, "pw", lambda pw, plain: seen.update(plain=plain) or {}).decode("utf-8")
            pub, sec = json.loads(raw)["btc"], json.loads(seen["plain"])["btcscalp"]
            self.assertEqual((pub["n"], pub["wins"], pub["pct"], pub["today"]), (2, 1, 0.05, dict(date="2027-01-05", n=1, pct=0.3, before=0.44, halt=False)))       # 09:00 앞 거래는 어제
            self.assertEqual((pub["days"], [d["side"] for d in pub["deals"]], pub["off"]), ([dict(date="2027-01-04", n=1, pct=-0.25)], ["숏", "롱"], False))
            rpub, rsec = json.loads(raw)["btcr"], json.loads(seen["plain"])["btcrev"]
            self.assertEqual((rpub["n"], rpub["waiting"], [d["side"] for d in rpub["deals"]], rpub["deals"][0]["filled"]), (2, 0, ["롱", "숏"], True))      # 원본이 팔고 나온 두 번만. 들고 있는 것은 아직 신호가 아님
            self.assertEqual((len(rsec["deals"]), rsec["gross"]), (2, 0))
            self.assertLess(len(seen["plain"]), K.BLOCK + 1)
            self.assertEqual((sec["pnl"], sec["today"], sec["before"], sec["cost"], sec["deals"][0]["at"], sec["deals"][0]["out"]), (0.53, 3.04, 4.44, 1.4, "2027-01-05 09:10:00", "2027-01-05 09:11:00"))
            for hidden in ("66666", "66777", "0.019", "3.04", "4.44", "09:10", "09:11", "1000"):
                self.assertNotIn(hidden, raw)
            (K.BTC / "OFF").touch()
            self.assertTrue(K.btc(now)[0]["off"])
        self.assertTrue(K.btc(now)[0]["error"])

    def test_btcr(self):
        def tape(move):      # 1초에 한 건. t=1000 에 들어가고 3초 뒤부터 값이 move
            def agg(ask):
                k, v = ask.split("=")
                a = int(v) // 1000 if k == "startTime" else int(v)
                return [dict(a=i, T=i * 1000, p=str(move if i >= 1003 else 50000), q="1", m=False) for i in range(a, a + 700)]
            return agg
        sig = dict(side="롱", close=1000)      # 원본이 롱을 팔고 나온 초
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(K, "BTCR", Path(tmp) / "r"), unittest.mock.patch.object(K, "agg", tape(49700)):
            self.assertEqual(K.rev_read([sig], 2000)[1:], ([], 1, 0))      # 계산 전
            st, rows, left, skipped = K.compute([sig], 1500)
            r = rows[0]      # 롱을 판 순간 숏: 값이 내려 숏이 자기 익절(+0.4%)에 나옴
            self.assertEqual((r["side"], r["why"], r["open"], r["close"], r["entry"], r["exit"], r["filled"], left), ("숏", "익절", 1000, 1004, round(50000 * 0.9998, 2), round(49700 * 1.0002, 2), True, 0))
            with unittest.mock.patch.object(K, "agg", None):      # 끝난 것은 다시 안 받음
                self.assertEqual(K.compute([sig], 9999)[1], rows)
                self.assertEqual(K.rev_read([sig], 9999)[1:], (rows, 0, 0))
                self.assertEqual(K.rev_read([sig, dict(sig, close=1030)], 9999)[3], 1)      # 정리 뒤 쉬는 1분의 신호는 건너뜀
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(K, "BTCR", Path(tmp) / "r"), unittest.mock.patch.object(K, "agg", tape(50000)):
            st, rows, left, skipped = K.compute([sig, dict(sig, close=1100), dict(sig, close=1200)], 1500)      # 값이 그대로면 10분에 정리, 그사이 신호는 건너뜀
            self.assertEqual(([(x["why"], x["secs"]) for x in rows], skipped, st["pos"]), ([("시간", 601)], 2, None))
        def short(ask):      # 아직 시세가 몇 초뿐: 들고 있는 중
            k, v = ask.split("=")
            return [] if k == "fromId" else [dict(a=i, T=i * 1000, p="50000", q="1", m=False) for i in range(1000, 1004)]
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(K, "BTCR", Path(tmp) / "r"), unittest.mock.patch.object(K, "agg", short):
            K.WALKS.clear()
            st, rows, left, _ = K.compute([sig], 1004)
            self.assertEqual((st["pos"]["s"], rows, left), (-1, [], 0))
            self.assertEqual(K.rev_read([sig], 1100)[0]["pos"]["s"], -1)
            self.assertEqual(K.rev_read([sig], 9999)[2], 1)      # 오래 '보유 중'이면 계산 전으로
        K.WALKS.clear()

    def test_btcl(self):
        import learn as L
        start, step = 1798160400, 2000
        row = lambda i: dict(open=start + i * step, close=start + i * step + 600, s=1, px=50000.0, hour=1, usd=2.0, buy=.75, move=.21, m5=.1, h1=.1, before=-1.5, after=-3.25,
                             outs=[[start + i * step + 600, 50000.0 * (1.01 if e else .99), "시간"] for e in range(len(L.EXITS))])
        save = lambda f, rows: f.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows), encoding="utf-8")
        now = dt.datetime.fromtimestamp(start + 60 * step, dt.timezone.utc)
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(K, "BTCL", Path(tmp)), unittest.mock.patch.object(K, "BTC", Path(tmp)):
            d, rows = Path(tmp), [row(i) for i in range(41)]
            pick = lambda *names: dict(upto=20, names=list(names), exit=list(L.EXITS[1]), fit=9, score=77.77, base=-88.88)
            self.assertTrue(K.btcl(now)[0]["error"])                        # 기록 없음
            save(d / "rows.jsonl", rows[:22]), save(d / "picks.jsonl", [pick("롱만")]), save(d / "trades.jsonl", [dict(open=r["open"]) for r in rows[:23]])
            (d / "since.txt").write_text(str(rows[21]["open"]))
            seen = {}
            raw = K.pack(d / "none", now, "pw", lambda pw, plain: seen.update(plain=plain) or {}).decode("utf-8")
            pub, sec = json.loads(raw)["btcl"], json.loads(seen["plain"])["btclearn"]
            self.assertEqual((pub["n"], pub["old"], pub["first"], pub["last"], pub["waiting"], pub["stuck"], pub["rule"]), (22, 21, 21, 40, 1, 1, "롱만 / 익절 0.4% · 손절 0.2% · 최대 5분"))
            self.assertEqual([[s["n"] for s in pub["sets"][k]] for k in ("all", "live")], [[22, 22], [1, 1]])
            self.assertEqual((pub["sets"]["all"][0], sec["sets"]["all"][0], sec["sets"]["live"][0]), (dict(n=22, before=-3.3, after=-7.15), dict(before=-33.0, after=-71.5), dict(before=-1.5, after=-3.25)))
            self.assertGreater(sec["sets"]["live"][1]["after"], 0)          # 고른 파는 기준(+1%)으로 나온 것
            for hidden in ("50000", "-33.0", "-71.5", "77.77", "88.88", str(start), str(rows[21]["open"]), "1000"):
                self.assertNotIn(hidden, raw)
            (d / "since.txt").write_text(str(rows[40]["open"] + 1))
            save(d / "rows.jsonl", rows)                                    # 41건째를 적었는데 조건은 아직 1번만 고름
            pub = K.btcl(now)[0]
            self.assertEqual((pub["error"], pub["n"], [s["n"] for s in pub["sets"]["live"]]), (None, 40, [0, 0]))

    def test_btcm(self):
        row = lambda day, trade, eq: dict(written=f"{day}T09:01:05", late=False, day=day, price=49199.68, up=[True, False, True], target=0.6667, trade_btc=trade,
                                          fill=49209.52 if trade else 0.0, fee=0.33 if trade else 0.0, btc=0.01354, cash=333.21, equity=eq, equity_bad=eq - 0.2)
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(K, "BTCM", Path(tmp)):
            self.assertTrue(K.btcm()[0]["error"])                        # 파일 없음
            (K.BTCM / "ledger.jsonl").write_text("", encoding="utf-8")
            self.assertTrue(K.btcm()[0]["error"])                        # 빈 파일
            (K.BTCM / "ledger.jsonl").write_text("".join(json.dumps(x) + "\n" for x in (row("2026-12-25", 0.0, 1000.5), row("2027-01-05", 0.01354, 999.5), row("2027-01-06", 0.0, 1012.34))), encoding="utf-8")
            seen = {}
            raw = K.pack(Path(tmp) / "none", dt.datetime(2027, 1, 6, 1, tzinfo=dt.timezone.utc), "pw", lambda pw, plain: seen.update(plain=plain) or {}).decode("utf-8")
            pub, sec = json.loads(raw)["btcm"], json.loads(seen["plain"])["btcm"]
            self.assertEqual((pub["day"], pub["n"], pub["up"], pub["target"], pub["pct"], pub["seen"]), ("2027-01-06", 2, 2, 67, 1.23, "2027-01-06T09:01:05+09:00"))
            self.assertEqual((pub["deals"], sec["equity"], sec["deals"]), ([dict(date="2027-01-05", side="매수", target=67)], 1012.34, [dict(qty=0.01354, fill=49209.52, fee=0.33)]))
            for hidden in ("49199", "49209", "0.01354", "333.21", "1012.34", "0.33", "1000"):
                self.assertNotIn(hidden, raw)

    def test_flow(self):
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(K, "BTCF", Path(tmp)):
            self.assertTrue(K.flow()[0]["error"])
            base = dict(eq=999.34, halt=False, slip_rate=0.0002, pos=dict(s=-1, q=0.019, px=66666.6, f=66653.3, t=1798160400))
            (K.BTCF / "state.json").write_text(json.dumps(dict(base=base, price=66000.0, seen=1798164000)), encoding="utf-8")
            pub, sec = K.flow()
            self.assertEqual((pub["n"], pub["pct"], pub["before"], pub["hold"], sec["before"]), (0, 0, 0, "숏", 12.67))       # 첫 거래 전, 들고 있는 것은 잠금 분에만
            out = 66000 * 1.0002      # 숏은 살 때 밀림
            self.assertAlmostEqual(sec["after"], 999.34 - (0.019 * (out - 66653.3)) - 0.019 * out * 0.0005 - 1000, places=2)
            (K.BTCF / "trades.jsonl").write_text(json.dumps(dict(open=1798150000, close=1798160400, side="롱", qty=0.018, entry=55555.5, exit=55666.6, before_cost=2.22, after_cost=0.88), ensure_ascii=False) + "\n", encoding="utf-8")
            seen = {}
            raw = K.pack(Path(tmp) / "none", dt.datetime(2027, 1, 5, tzinfo=dt.timezone.utc), "pw", lambda pw, plain: seen.update(plain=plain) or {}).decode("utf-8")
            pub = json.loads(raw)["flow"]
            self.assertEqual((pub["n"], pub["wins"], pub["pct"], pub["before"]), (1, 1, 0.09, 0.22))
            self.assertEqual(json.loads(seen["plain"])["btcflow"]["pos"]["fill"], 66653.3)
            deal = json.loads(seen["plain"])["btcflow"]["deals"][0]
            self.assertEqual((deal["at"], deal["out"]), ("2026-12-25 07:06", "2026-12-25 10:00"))
            for hidden in ("66653", "66666", "55555", "55666", "0.019", "0.018", "999.34", "12.67", "1000", "1798150000", "1798160400", "07:06", "10:00"):
                self.assertNotIn(hidden, raw)

    def test_btclive(self):
        import base64, hashlib, hmac, threading, urllib.error, urllib.request
        import btclive as L
        from laoer.dashboard import decrypt
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            open_at = 1798160400
            (d / "state.json").write_text(json.dumps(dict(eq=998.26, t=open_at + 9, day="2027-01-05", n=1, gross=-0.35, fee=0.99, slip=0.4, pos=dict(s=-1, q=0.019, px=66680.0, f=66666.6, t=open_at))), encoding="utf-8")
            (d / "flow").mkdir()
            (d / "flow" / "state.json").write_text(json.dumps(dict(seen=open_at, price=55000.0, base=dict(eq=999.5, pos=dict(s=1, q=0.018, px=55555.5, f=55566.6, t=open_at)))), encoding="utf-8")
            feed = L.Feed("pw", d, d, d / "flow")
            (d / "state-paper" / "krsurge" / "krtrade").mkdir(parents=True)
            (d / "state-paper" / "krsurge" / "krtrade" / "engine.json").write_text("{}", encoding="utf-8")
            surge = d / "surge.json"
            surge.write_text(json.dumps(dict(cash=7654321, positions=[], surge=dict(date="2027-01-05", watch=dict(on={"000001": 0}), seen={"000002": "빠진화학", "000001": "예시전자"}))), encoding="utf-8")
            httpd = L.serve(feed, 0, d, watch=L.Watch("pw", feed.salt, surge, every=0, quote=lambda codes: {"000001": 10500}))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            url = f"http://127.0.0.1:{httpd.server_address[1]}"
            try:
                read = lambda path="/": urllib.request.urlopen(url + path, timeout=30).read()
                raw = read()
                got = json.loads(decrypt("pw", json.loads(raw)["secret"]))
                self.assertEqual((got["scalp"]["pos"]["side"], got["scalp"]["pos"]["price"], got["scalp"]["trades"], got["daily"]), ("숏", 66666.6, [], None))       # 진입 직후, 일봉 기록 없음
                self.assertEqual((got["flow"]["pos"]["side"], got["flow"]["before"], got["flow"]["trades"]), ("롱", 0, []))
                self.assertEqual((got["rev"]["pos"], got["rev"]["waiting"]), (None, 0))      # 원본이 아직 안 팔았으면 신호 없음
                for hidden in (b"55555", b"55566", b"66666", b"0.019", b"998.26", str(open_at).encode()):
                    self.assertNotIn(hidden, raw)
                (d / "trades.jsonl").write_text(json.dumps(dict(open=open_at, close=open_at + 60, side="숏", entry=66666.6, exit=66600.0, qty=0.019, why="익절", before_cost=1.8, after_cost=0.5)) + "\n", encoding="utf-8")
                (d / "ledger.jsonl").write_text(json.dumps(dict(day="2027-01-05", cash=333.2, btc=0.0135, trade_btc=0.0135, fill=49209.5)) + "\n", encoding="utf-8")
                box = json.loads(read("/btc?t=1"))["secret"]
                got = json.loads(decrypt("pw", box))
                self.assertEqual((got["scalp"]["trades"][0]["pnl"], got["daily"]["fills"]), (0.5, [dict(day="2027-01-05", side="매수", price=49209.5, qty=0.0135)]))
                self.assertEqual(json.loads(read())["secret"]["mac"], box["mac"])       # 안 바뀌면 그대로
                for path in ("/live", "/btc/live?t=1"):
                    age = json.loads(read(path))["age"]
                    self.assertEqual((list(age), age["krsurge"] < 60), (["krsurge"], True))
                raw = read("/btc/watch")
                for hidden in ("예시전자", "빠진화학", "000001", "7654321"):
                    self.assertNotIn(hidden.encode(), raw)
                got = json.loads(decrypt("pw", json.loads(raw)["secret"]))
                self.assertEqual((sorted(got), got["on"], got["off"], got["rows"]), (["at", "day", "off", "on", "rows"], ["예시전자"], ["빠진화학"], [dict(name="예시전자", price=10500, high=None, why=None, ordered=False)]))
                (d / "journal.jsonl").write_text("".join(json.dumps(dict(date="2027-01-05", symbol="000001", entry_time=t, reject_reason=r)) + "\n" for t, r in (("09:40", "CHASE: x"), (None, "API_429: y"))), encoding="utf-8")
                surge.write_text(json.dumps(dict(surge=dict(date="2027-01-05", tried=["000001"], watch=dict(on={"000001": 0}), seen={"000001": "예시전자"}))), encoding="utf-8")
                row = json.loads(decrypt("pw", json.loads(read("/watch"))["secret"]))["rows"][0]
                self.assertEqual((row["ordered"], row["why"]), (True, ["09:40", "CHASE"]))
                surge.write_text("{", encoding="utf-8")
                self.assertIsNone(json.loads(decrypt("pw", json.loads(read("/watch"))["secret"])))
                self.assertRaises(urllib.error.HTTPError, read, "/config.toml")
            finally:
                httpd.shutdown(); httpd.server_close()

    def test_range_high(self):
        import btclive as L
        start = 1798588800      # 2026-12-30 09:00 KST
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "1m").mkdir()
            f = Path(d) / "1m" / "000001.json"
            bars = [[start, 1, 999, 1, 1, 1], [start + 60, 1, 10, 1, 1, 1], [start + 900, 1, 20, 1, 1, 1], [start + 960, 1, 500, 1, 1, 1]]
            f.write_text(json.dumps({"to": start + 600, "bars": bars[:2]}), encoding="utf-8")
            self.assertIsNone(L.range_high(Path(d), "000001", "2026-12-30"))
            f.write_text(json.dumps({"to": start + 960, "bars": bars}), encoding="utf-8")
            os.utime(f, (1, 1))
            self.assertEqual(L.range_high(Path(d), "000001", "2026-12-30"), 20)
            f.unlink()
            f.write_text("{", encoding="utf-8")
            self.assertEqual(L.range_high(Path(d), "000001", "2026-12-30"), 20)     # 다시 안 연다

    def test_reason_hides_amounts(self):
        self.assertEqual(K.reason("갭 +0.55% < ±1.5%, 안 삼"), "갭 +0.55% < ±1.5%, 안 삼")
        for note in ("진입 전에 이미 손절선(11,865) 밖, 안 삼", "1회 손실 한도 100,000원으로는 1주도 못 삼", "모르는 말 12,345원"):
            self.assertNotRegex(K.reason(note), r"\d,\d|원")

    def test_today_first_even_if_log_is_out_of_order(self):
        cut = lambda day: f"{day} 15:18:04,002 INFO laoer.krtrade.engine: 000001 청산 기록: 사유 flat, 1,000 → 1,100 × 1주, 손익 +98원 (수수료·세금 2원, 모의)\n"
        _, pub, _ = self.pack(dict(trades=[], positions=[]), cut("2027-01-20") + "".join(cut(f"2027-01-{d}") for d in range(11, 17)))
        self.assertEqual((pub["rules"][3]["n"], pub["rules"][3]["deals"][0]["date"]), (7, "2027-01-20"))

    def test_live_mode_is_not_shown(self):
        _, pub, sec = self.pack(dict(mode="live", trades=[], positions=[]))
        self.assertEqual((pub["rules"][0].get("n"), sec), (None, {}))

    def test_missing_state_is_not_zero(self):
        _, pub, sec = self.pack(None)
        self.assertEqual((pub["rules"][0].get("n"), sec), (None, {}))
        self.assertTrue(pub["rules"][0]["error"])


if __name__ == "__main__":
    unittest.main()
