"""holdings.py: 종목별 수익률 계산과, 주수·종가가 암호문에만 들어가는지, 실제 보유(반반 장부)가 안 섞이는지. 숫자는 지어낸 것."""
import datetime as dt
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[2])]
import holdings as H  # noqa: E402
from laoer.dashboard import decrypt, encrypt  # noqa: E402


class HoldingsTest(unittest.TestCase):
    def test_return_and_public(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "paper_league").mkdir()
            db = sqlite3.connect(Path(d) / "paper_league" / "paper_league.db")
            db.executescript("""CREATE TABLE meta(key, value); CREATE TABLE equity(date, player, equity, detail);
                CREATE TABLE orders(id INTEGER PRIMARY KEY, player, sleeve, fill_date, symbol, side, filled_qty, neutral);
                INSERT INTO meta VALUES('last_day', '2027-01-08');""")
            buy = lambda sleeve, day, sym, side, n, px: db.execute("INSERT INTO orders(player, sleeve, fill_date, symbol, side, filled_qty, neutral) VALUES('p',?,?,?,?,?,?)", (sleeve, day, sym, side, n, px))
            buy("a", "2027-01-04", "AAA", "buy", 10, 100.0)
            buy("a", "2027-01-05", "AAA", "buy", 10, 200.0)      # 평균 150
            buy("a", "2027-01-06", "AAA", "sell", 5, 999.0)      # 팔아도 평균은 그대로
            buy("b", "2027-01-06", "AAA", "buy", 5, 170.0)       # 다른 칸: (15*150 + 5*170) / 20 = 155
            buy("a", "2027-01-04", "BBB", "buy", 3, 50.0)        # 분할로 주수가 6 이 됨 -> 자료 없음
            buy("a", "2027-01-11", "AAA", "buy", 99, 1.0)        # 장부 마지막 날 뒤 -> 안 셈
            db.execute("INSERT INTO equity VALUES('2027-01-08', 'p', 10000.0, ?)",
                       (json.dumps(dict(pos={"AAA": 20, "BBB": 6, "CCC": 0, "DDD": 7}, weight={"AAA": 0.341, "BBB": 0.03, "CCC": 0})),))
            db.commit()
            db.close()
            (Path(d) / "combo_live").mkdir()     # 실제 보유 장부: 옆에 있어도 안 읽어야 함
            live = sqlite3.connect(Path(d) / "combo_live" / "live.db")
            live.executescript("CREATE TABLE orders(player, sleeve, symbol, filled_qty); INSERT INTO orders VALUES('REALMARK', 'a', 'REALMARK', 9876);")
            live.close()
            (Path(d) / "state").mkdir()          # TECL 봇 상태도 마찬가지
            (Path(d) / "state" / "state.json").write_text('{"symbol": "REALMARK", "qty": 9876}', encoding="utf-8")
            doc = json.loads(H.pack(Path(d), dt.datetime(2027, 1, 9, tzinfo=dt.timezone.utc), "pw", encrypt))
        secret = decrypt("pw", doc.pop("secret")).decode("utf-8")
        raw = json.dumps(doc)
        self.assertEqual(set(doc), {"at", "date", "players"})
        self.assertEqual(json.loads(secret), {"p": {"AAA": dict(qty=20, price=170.5), "BBB": dict(qty=6, price=50.0), "DDD": dict(qty=7, price=None)}})
        self.assertNotIn("REALMARK", raw + secret)
        self.assertEqual(json.loads(raw)["players"], {"p": [dict(symbol="AAA", ret=0.1), dict(symbol="BBB", ret=None), dict(symbol="DDD", ret=None)]})
        for hidden in ("10000", "170", "155", "qty", "price", "$"):
            self.assertNotIn(hidden, raw)


if __name__ == "__main__":
    unittest.main()
