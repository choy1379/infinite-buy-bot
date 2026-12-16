import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

from laoer.daytrade.ai import Change
from laoer.daytrade.ledger import Ledger
from laoer.daytrade import tuning

PARAMS = {"stop": "or-mid", "target": "2R", "min_volume_x": 0.0}


def table(d):
    """replay: target 값 → (R, n)."""
    def replay(p):
        return d.get(p["target"], (0.0, 0)) if p["stop"] == "or-mid" else (0.0, 0)
    return replay


def trade(r, volx=None):
    return {"kind": "trade", "pnl_r": str(r), "entry_evidence": {"volX": volx}}


class ProposeTest(unittest.TestCase):
    def test_one_best_change_proposed_never_applied(self):
        params = dict(PARAMS)
        notes = tuning.propose_week(params, table({"2R": (0.10, 40), "3R": (0.30, 40), "2.5R": (0.20, 40)}), [])
        self.assertEqual(params, PARAMS)  # 아무것도 바꾸지 않음
        props = [n for n in notes if n.startswith("제안")]
        self.assertEqual(props, ["제안: target 2R → 3R: 재현 기대값 +0.10R → +0.30R, 표본 40세션"])
        self.assertIn("승인 전에는 바꾸지 않습니다", notes[-1])

    def test_small_sample_or_small_gain_no_proposal(self):
        notes = tuning.propose_week(PARAMS, table({"2R": (0.10, 40), "3R": (0.50, 10), "2.5R": (0.11, 40)}), [])
        self.assertTrue(any(n.startswith("제안 없음") for n in notes))
        self.assertTrue(any("표본 부족" in n and "3R" in n for n in notes))

    def test_volume_from_journal(self):
        rows = [trade(-1, "1.0")] * 20 + [trade(1, "2.0")] * 30
        notes = tuning.propose_week(PARAMS, table({"2R": (0.0, 40)}), rows)
        self.assertTrue(notes[0].startswith("journal 거래 표본 50"))
        prop = [n for n in notes if n.startswith("제안:")]
        self.assertEqual(len(prop), 1)
        self.assertIn("min_volume_x 0 → 1.5", prop[0])
        self.assertIn("표본 30", prop[0])

    def test_whatif_rows_add_samples_and_skip_check(self):
        params = dict(PARAMS)
        wi = lambda r, volx, why, i: {"kind": "whatif", "date": "2026-12-15", "symbol": f"S{i}", "pnl_r": str(r),
                                      "entry_evidence": {"volX": volx}, "reject_reason": why}
        rows = [trade(-1, "1.0")] * 10 + [wi(1, "2.0", "risk BLOCK: x", i) for i in range(30)] \
            + [wi(-1, "1.0", "AI: 갭", 100 + i) for i in range(10)]
        rows.append({**rows[-1], "pnl_r": "5"})  # 같은 날 같은 종목 다음 봉은 표본에 안 셈
        notes = tuning.propose_week(params, table({"2R": (0.0, 40)}), rows)
        self.assertEqual(params, PARAMS)
        self.assertTrue(notes[0].startswith("journal 거래 표본 10"))  # 실제 거래 수엔 안 섞임
        self.assertIn("건너뛴 후보를 샀다면 (그날 실제 5분봉 재현, 참고): risk BLOCK 30건 평균 +1.00R · AI 10건 평균 -1.00R", notes)
        self.assertTrue(any(n.startswith("점검: 'risk BLOCK'") for n in notes))
        prop = [n for n in notes if n.startswith("제안:")]  # 거래량 비교에 샀다면 표본이 더해짐
        self.assertEqual(len(prop), 1)
        self.assertIn("journal(거래+샀다면) 평균", prop[0])

    def test_replay_failure_noted(self):
        def boom(p):
            raise RuntimeError("x")
        notes = tuning.propose_week(PARAMS, boom, [])
        self.assertTrue(any("재현 실패" in n for n in notes))


class RevertTest(unittest.TestCase):
    def test_revert_restores_prev(self):
        with tempfile.TemporaryDirectory() as d:
            lg = Ledger(Path(d) / "d.json", D("4440"), False)
            self.assertIn("없", tuning.revert(lg))
            lg.params = {"target": "3R"}
            lg.params_prev = {"stop": "or-low"}
            tuning.revert(lg)
            self.assertEqual(lg.params, {"stop": "or-low"})
            self.assertIsNone(lg.params_prev)

    def test_valid_min_volume_decimal_string(self):
        self.assertTrue(tuning.valid(Change("min_volume_x", "1.50", "x")))
