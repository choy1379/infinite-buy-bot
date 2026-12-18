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

    def test_fill_measurement_fields_private_prices(self):
        t = {"date": "2026-12-16", "symbol": "NVDA", "entry": "100.20", "exit": "103", "stop": "98.70", "reason": "target",
             "basis": BASIS, "fill": {"order_at": "10:05:03", "fill_at": "10:05:04", "limit": "100.20", "next_open": "100.10",
                                      "measured": True}}
        r = J.trade_row(t, ny_time=hm)
        self.assertEqual((r["signal_bar"], r["order_time"], r["fill_time"], r["fill_measured"]), ("10:05", "10:05:03", "10:05:04", True))
        self.assertEqual((r["signal_close"], r["order_limit"], r["next_open"], r["planned_risk"]), ("100.00", "100.20", "100.10", "1.50"))
        self.assertEqual((r["slip_signal_bps"], r["slip_next_open_bps"]), ("20.00", "9.99"))  # 기준 이름으로 나눔
        self.assertEqual((r["r_impact_signal"], r["r_impact_next_open"]), ("0.13", "0.07"))   # (체결-기준)/계획 위험
        self.assertEqual(r["slippage"], "0.20")  # 기존 필드 의미 그대로
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "j.jsonl"
            J.append(p, r)
            pub = J.public(J.read(p))[0]
        for k in J.PRIVATE:
            self.assertNotIn(k, pub)
        self.assertEqual((pub["slip_signal_bps"], pub["r_impact_next_open"], pub["order_time"]), ("20.00", "0.07", "10:05:03"))
        blob = json.dumps(pub)
        for leak in ("100.00", "100.20", "100.10", "1.50"):
            self.assertNotIn(f'"{leak}"', blob)
        old = J.trade_row({"date": "2026-12-16", "symbol": "A", "entry": "10", "exit": "11", "stop": "9", "reason": "target"}, ny_time=hm)
        self.assertIsNone(old["slip_next_open_bps"])  # 옛 거래·기록 없음: 빈 값
        paper = J.trade_row({**t, "fill": {**t["fill"], "measured": False}}, ny_time=hm)
        self.assertFalse(paper["fill_measured"])  # 모의 0.20% 는 측정값이 아님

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
                         ["risk BLOCK", "AI", "토스 돌파 아님"])
        self.assertTrue(pub[0]["timemachine_odds"].startswith("Leans toward the target"))
        self.assertEqual([r.get("risk_why") for r in pub], [None, ["price"], None, None])  # 위험 점검 분류 단어만
        self.assertEqual(J.risk_why("risk BLOCK: cash: needs $900 but only $50 cash; that would be margin; reward:risk: 1.2 under 1.5"),
                         ["cash", "reward"])
        self.assertEqual(J.risk_why("risk BLOCK: mystery 12 shares $500"), ["other"])
        self.assertEqual(J.risk_why("risk 실패: boom"), [])
        # 국장: 국장 목록만 (미장 단어는 국장 기록에서 안 잡힘, 금액은 안 나감)
        self.assertEqual(J.risk_why("위험 점검 다시 BLOCK: 하루 손실: 오늘 이미 10,000원; 시간: 14:50 뒤에는 새로 진입하지 않습니다"), ["하루 손실", "시간"])
        self.assertEqual(J.risk_why("BLOCK: cash: needs $900"), ["other"])
        self.assertEqual(J.risk_why("risk BLOCK: 손실: 1"), ["other"])
        self.assertEqual(J.risk_why("주문 없음: 수량이 0입니다"), [])
        self.assertEqual(J.public_text("주문 없음: 비용 뺀 손익비 0.26 (목표 7,470, 진입 7,330, 손절 6,870) 가 최소 1 보다 낮아 trader-kr-risk 가 막습니다. 주문 없음."), "주문 없음 · 손익비 부족 0.26 < 1")
        self.assertEqual(J.public_text("수량 0: reward:risk 0.80 (target $10, entry $9, stop $8) is under your minimum 1.5, so trader-risk"), "수량 0 · 손익비 부족 0.80 < 1.5")
        self.assertEqual(J.public_text("주문 없음: 005930 1주가 5,000,000원 로 주문 한도를 넘습니다."), "주문 없음 · 1주 가격이 한도 초과")
        self.assertEqual(J.public_text("주문 없음: 알 수 없는 오류 12,345원"), "주문 없음")
        blob = json.dumps(pub, ensure_ascii=False)
        for leak in ("100.2", "12-share", "12주", "4,440"):
            self.assertNotIn(leak, blob)
        csv = J.to_csv(pub)
        self.assertTrue(csv.startswith("kind,paper,date,symbol,setup,entry_time,entry_evidence"))
        self.assertEqual(len(csv.strip().splitlines()), 5)

    def test_append_after_half_written_line_and_concurrent(self):
        """죽으면서 반쯤 쓴 마지막 줄이 있어도 새 줄은 온전히 남고, 기존 바이트는 그대로. 동시 append 도 줄이 섞이지 않음."""
        import threading
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "j.jsonl"
            J.append(path, {"kind": "skip", "symbol": "A"})
            head = path.read_bytes() + b'{"kind": "skip", "sym'
            path.write_bytes(head)  # 정전으로 반쪽만 남은 줄
            J.append(path, {"kind": "skip", "symbol": "B"})
            self.assertTrue(path.read_bytes().startswith(head))
            self.assertEqual([r["symbol"] for r in J.read(path)], ["A", "B"])
            with open(path, "ab") as f:  # 한글 3바이트 글자 중간에서 잘림
                f.write('{"kind": "skip", "reject_reason": "주문'.encode("utf-8")[:-1])
            J.append(path, {"kind": "skip", "symbol": "C"})
            self.assertEqual([r["symbol"] for r in J.read(path)], ["A", "B", "C"])

            def many(i):
                for n in range(20):
                    J.append(path, {"kind": "skip", "symbol": f"T{i}-{n}" + "x" * 3000})
            ts = [threading.Thread(target=many, args=(i,)) for i in range(6)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            rows = J.read(path)
            self.assertEqual(len(rows), 3 + 6 * 20)
            self.assertEqual(path.read_bytes().count(b"\n"), len(rows) + 2)  # +2 = 반쪽 줄 두 개 뒤에 넣은 줄바꿈

    def test_stats(self):
        s = J.stats([{"kind": "trade", "pnl_r": "2"}, {"kind": "trade", "pnl_r": "-1"}, {"kind": "candidate"}])
        self.assertEqual((s["n"], s["win"], s["avg_r"]), (2, 0.5, 0.5))

    def test_recaps_by_day_with_anomalies_and_no_amounts(self):
        rows = [
            {"kind": "trade", "paper": True, "date": "2026-12-16", "symbol": "NVDA", "entry_time": "10:05", "exit_reason": "flat",
             "pnl_r": "-0.20", "mae_r": "-0.90", "mfe_r": "1.50", "slippage": "0.40", "rule_violation": "", "fill_price": "181.20"},
            {"kind": "trade", "paper": True, "date": "2026-12-16", "symbol": "AMD", "entry_time": "10:30", "exit_reason": "target",
             "pnl_r": "2.00", "mae_r": "-0.10", "mfe_r": "2.00", "slippage": "0.05", "rule_violation": "손절 미끄러짐 (-1.40R)"},
            {"kind": "candidate", "paper": True, "date": "2026-12-16", "symbol": "TSLA", "reject_reason": "risk BLOCK: loss $63.20; 12 shares"},
            {"kind": "candidate", "paper": True, "date": "2026-12-16", "symbol": "META", "reject_reason": "risk BLOCK: x"},
            {"kind": "candidate", "paper": True, "date": "2026-12-16", "symbol": "AAPL", "reject_reason": "토스 돌파 아님: 401.2"},
            {"kind": "trade", "paper": False, "date": "2026-12-16", "symbol": "LIVE", "pnl_r": "1"},  # 실거래 줄은 모의 복기에 안 섞임
            {"kind": "trade", "paper": True, "date": "2026-12-15", "symbol": "MU", "entry_time": "11:00", "exit_reason": "stop", "pnl_r": "-1.00",
             "mae_r": "-1.00", "mfe_r": "0.20"},
        ]
        out = J.recaps(J.public(rows), paper=True)
        self.assertEqual([d["date"] for d in out], ["2026-12-16", "2026-12-15"])
        d = out[0]
        self.assertEqual((d["trades"], d["wins"], d["losses"], d["totalR"], d["skipped"]), (2, 1, 1, "1.80", 3))
        self.assertEqual(d["list"][0], {"symbol": "NVDA", "entry": "10:05", "exit": "마감 정리", "r": "-0.20"})
        self.assertEqual(d["topReasons"], [{"reason": "risk BLOCK", "n": 2}, {"reason": "토스 돌파 아님", "n": 1}])
        joined = " | ".join(d["notes"])
        for frag in ("NVDA 10:05: 체결이 신호 종가보다 +0.40%", "손절 근처까지 밀림 (MAE -0.90R)", "최대 +1.50R 까지 갔다가 -0.20R",
                     "AMD 10:30: 규칙 위반 (손절 미끄러짐"):
            self.assertIn(frag, joined)
        self.assertEqual(out[1]["notes"], [])  # 손절로 끝난 거래의 MAE 는 이상 아님
        text = json.dumps(out, ensure_ascii=False)
        for secret in ("181.2", "63.2", "12 shares", "LIVE"):
            self.assertNotIn(secret, text)


class StopContextTest(unittest.TestCase):
    def test_bar_ctx(self):
        bars = {i: {"c": 100.0, "v": 10} for i in range(12)}
        bars[8] = {"c": 98.5, "v": 25}
        self.assertEqual(J.bar_ctx(bars, "09:50", "10:15", 570), ("-1.50", "2.50"))
        self.assertEqual(J.bar_ctx(bars, "10:11", "10:14", 570)[0], None)
        self.assertEqual(J.bar_ctx({}, "09:50", "10:15", 570), (None, None))

    def test_add_context_merges_into_stop_row_and_csv(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "j.jsonl"
            base = {"kind": "trade", "date": "2026-12-17", "entry_time": "09:50", "exit_time": "10:15"}
            J.append(p, {**base, "symbol": "TJX", "exit_reason": "stop"})
            J.append(p, {**base, "symbol": "AMD", "exit_reason": "target"})
            got = {"ctx_index": "QQQ", "ctx_index_pct": "-0.42", "ctx_exit_vol_x": "2.10", "ctx_news": "없음"}
            self.assertEqual(len(J.add_context(p, "2026-12-17", lambda r: got)), 1)
            self.assertEqual(J.add_context(p, "2026-12-17", lambda r: got), [])
            pub = J.public(J.read(p))
            self.assertEqual([r["symbol"] for r in pub], ["TJX", "AMD"])
            self.assertEqual({k: pub[0][k] for k in J.CTX}, got)
            self.assertNotIn("ctx_news", pub[1])
            lines = J.to_csv(pub).splitlines()
            self.assertTrue("reject_reason,ctx_index,ctx_index_pct,ctx_exit_vol_x,ctx_news,signal_bar,order_time" in lines[0])
            self.assertIn(",QQQ,-0.42,2.10,없음", lines[1])

    def test_fetch_failure_leaves_blanks(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "j.jsonl"
            J.append(p, {"kind": "trade", "date": "d", "symbol": "X", "exit_reason": "stop"})
            def boom(r):
                raise OSError("down")
            row, = J.add_context(p, "d", boom)
            self.assertEqual([row[k] for k in J.CTX], [None] * 4)
