import json
import tempfile
import unittest
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path

from laoer.daytrade import journal as J

BASIS = {"bar": "10:05", "close": "100.00", "orHigh": "99.00", "orLow": "98.00", "pctOver": "1.01",
         "tossClose": "100.00", "tossOrHigh": "99.50", "stopRule": "or-mid", "target": "2R", "minVolX": "0",
         "volX": "1.8", "odds": "Leans toward the target: target first 55.0 % vs stop first 40.0 %."}


def hm(t):
    return datetime.fromisoformat(t).strftime("%H:%M") if t else None


class JournalTest(unittest.TestCase):
    def test_trade_row_r_values_and_violations(self):
        t = {"date": "2026-12-16", "symbol": "NVDA", "qty": 10, "entry": "100.20", "exit": "97.90", "stop": "98.70",
             "reason": "stop", "opened": "2026-12-16T10:06:00", "closed": "2026-12-16T15:59:00", "basis": BASIS,
             "lo": "97.80", "hi": "101.10"}
        r = J.trade_row(t, ny_time=hm, flat_by=datetime(2026, 12, 16, 15, 55), max_loss=D("15"), pnl=D("-23"))
        self.assertEqual((r["kind"], r["entry_time"], r["exit_time"], r["approved"]), ("trade", "10:06", "15:59", True))
        self.assertEqual((r["pnl_r"], r["mae_r"], r["mfe_r"]), ("-1.53", "-1.60", "0.60"))
        self.assertEqual(r["slippage"], "0.20")  # 체결가 vs 신호 봉 종가 %
        self.assertEqual(r["target_r"], 2.0)
        self.assertEqual(r["entry_evidence"], {"bar": "10:05", "pctOver": "1.01", "tossPctOver": "0.50",
                                               "volX": "1.8", "minVolX": "0"})
        self.assertIn("손절 미끄러짐", r["rule_violation"])
        self.assertIn("마감 정리 시각을 넘겨", r["rule_violation"])
        self.assertIn("1회 손실 한도 초과", r["rule_violation"])

    def test_adopted_trade_without_basis(self):
        t = {"date": "2026-12-16", "symbol": "AMD", "entry": "150", "exit": "151", "stop": "149", "reason": "target"}
        r = J.trade_row(t, ny_time=hm)
        self.assertIsNone(r["entry_evidence"])
        self.assertEqual(r["pnl_r"], "1.00")
        self.assertIn("근거 없음", r["rule_violation"])

    def test_append_only_and_public(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "daytrade" / "journal.jsonl"
            J.append(p, J.trade_row({"date": "2026-12-16", "symbol": "NVDA", "entry": "100.2", "exit": "103",
                                     "stop": "98.7", "reason": "target", "basis": BASIS}, ny_time=hm))
            first = p.read_text(encoding="utf-8")
            J.append(p, J.candidate_row(date="2026-12-16", symbol="AMD", entry_time="10:10", basis=None,
                                        reason="risk BLOCK: price: no price for AMD to size a 12-share order",
                                        params={"stop": "or-mid", "target": "2R"}))
            J.append(p, J.candidate_row(date="2026-12-16", symbol="TSLA", entry_time="10:15", basis=None,
                                        reason="AI: 12주를 사면 장부 4,440 대비 위험", params={}))
            J.append(p, J.candidate_row(date="2026-12-16", symbol="META", entry_time="10:20", basis=None,
                                        reason="토스 돌파 아님: 5분 종가 600.1 ≤ 레인지 고가 600.5", params={}))
            text = p.read_text(encoding="utf-8")
            self.assertTrue(text.startswith(first))  # 기존 줄은 그대로
            with open(p, "a", encoding="utf-8") as f:
                f.write('{"kind": "tra')  # 죽으면서 반쯤 쓴 줄
            rows = J.read(p)
        self.assertEqual([r["symbol"] for r in rows], ["NVDA", "AMD", "TSLA", "META"])
        self.assertEqual(rows[0]["fill_price"], "100.20")
        pub = J.public(rows)
        self.assertNotIn("fill_price", pub[0])
        self.assertEqual([r["reject_reason"] for r in pub[1:]],
                         ["risk BLOCK", "AI", "토스 돌파 아님: 5분 종가 600.1 ≤ 레인지 고가 600.5"])
        self.assertTrue(pub[0]["timemachine_odds"].startswith("Leans toward the target"))
        blob = json.dumps(pub, ensure_ascii=False)
        for leak in ("100.2", "12-share", "12주", "4,440"):
            self.assertNotIn(leak, blob)
        csv = J.to_csv(pub)
        self.assertTrue(csv.startswith("kind,date,symbol,setup,entry_time,entry_evidence"))
        self.assertEqual(len(csv.strip().splitlines()), 5)

    def test_stats(self):
        s = J.stats([{"kind": "trade", "pnl_r": "2"}, {"kind": "trade", "pnl_r": "-1"}, {"kind": "candidate"}])
        self.assertEqual((s["n"], s["win"], s["avg_r"]), (2, 0.5, 0.5))
