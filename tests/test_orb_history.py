"""모의 gaporb 의 돌파 신호가 백테스트 스크립트(market-data analysis-regime-mix-2026-12-22.py 의 sig_orb)와 날짜별로 같은가.
스크립트의 sig_orb 함수 원문을 그대로 꺼내 실행해 비교한다. 데이터가 있는 PC 에서만 (CI 는 건너뜀)."""
import ast
import gzip
import json
import pickle
import unittest
from pathlib import Path

from laoer.daytrade.skill import gap_signal, orb_signal, parse_daily

DATA = Path("C:/mode/market-data")
SCRIPT, BARS = DATA / "scripts" / "analysis-regime-mix-2026-12-22.py", DATA / "dt-1m-soxl" / "arr.pkl"


@unittest.skipUnless(SCRIPT.exists() and BARS.exists(), "백테스트 데이터 없음")
class OrbHistoryTest(unittest.TestCase):
    def test_same_signal_as_script_every_day(self):
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "sig_orb")
        with BARS.open("rb") as f:
            D = pickle.load(f)
        XS, ns = D["SOXX"], {}
        hits = 0
        for macd in (1, -1):  # 두 MACD 방향 모두
            g = {"XS": XS, "MACD": [macd] * len(XS), "FLAT": 388}
            exec(compile(ast.Module([fn], []), str(SCRIPT), "exec"), g, ns)
            sig_orb = ns["sig_orb"]
            sig_orb.__globals__.update(g)
            for k, day in enumerate(D["days"]):
                want = sig_orb(k, 60, 270, "MACD")
                bars = [(t, float(b[1]), float(b[2]), float(b[3])) for t, b in enumerate(XS[k])]
                got = orb_signal(bars, macd)
                got = None if got is None or not got["side"] else (got["t"], got["side"], got["level"], got["ref"])
                if want is not None:
                    hits += 1
                    want = (want[0], want[1], float(want[2]), float(XS[k, want[0], 3]))
                self.assertEqual(got, want, f"{day} MACD {macd}")
        self.assertGreater(hits, 1000)

    def test_off_day_split_matches_except_prev_close_source(self):
        """봇은 실전 갭 규칙(전날 일봉 종가)으로, 백테스트는 1분봉 15:59 종가로 갭을 잰다 — 갈리는 날은 2% 경계의 몇 날뿐이고 올해는 없다."""
        with BARS.open("rb") as f:
            D = pickle.load(f)
        days, XS = list(D["days"]), D["SOXX"]
        daily = parse_daily(json.loads(gzip.decompress((DATA / "swing-etf-1d" / "SOXX.json.gz").read_bytes())))
        differ = []
        for k, day in enumerate(days):
            if day < "2016-03-01":
                continue
            live = gap_signal(daily, day, float(XS[k, 0, 0]))
            gap = XS[k, 0, 0] / XS[k - 1, 389, 3] - 1
            gap_day = abs(gap) >= 0.02 and (1 if gap > 0 else -1) == live["macd"]
            if gap_day != bool(live["side"]):
                differ.append(day)
        self.assertLessEqual(len(differ), 6, differ)
        self.assertEqual([d for d in differ if d >= "2026-01-01"], [])
