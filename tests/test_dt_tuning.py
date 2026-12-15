import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

from laoer.daytrade.ai import Change
from laoer.daytrade.ledger import Ledger
from laoer.daytrade import tuning

DEFAULTS = {"stop": "or-mid", "target": "2R", "min_volume_x": 0.0}


class FakeAI:
    def __init__(self, changes, available=True):
        self.changes, self.available = changes, available

    def propose(self, week):
        if isinstance(self.changes, Exception):
            raise self.changes
        return self.changes


def table(d):
    """replay: target 값 → (R, n)."""
    def replay(p):
        return d.get(p["target"], (0.0, 0))
    return replay


class TuningTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.lg = Ledger(Path(self.tmp.name) / "d.json", D("4440"), False)

    def test_rejects_risk_limit_change(self):
        self.assertFalse(tuning.valid(Change("max_loss_per_trade", "100", "x")))

    def test_rejects_off_menu_value(self):
        self.assertFalse(tuning.valid(Change("target", "5R", "x")))
        self.assertTrue(tuning.valid(Change("target", "2.5R", "x")))
        self.assertTrue(tuning.valid(Change("min_volume_x", "1.5", "x")))
        self.assertTrue(tuning.valid(Change("min_volume_x", 2, "x")))
        self.assertFalse(tuning.valid(Change("min_volume_x", "3", "x")))

    def test_small_sample_not_applied(self):
        ai = FakeAI([Change("target", "2.5R", "x")])
        notes = tuning.apply_week(self.lg, ai, table({"2R": (0.1, 40), "2.5R": (0.5, 12)}), {}, DEFAULTS)
        self.assertEqual(self.lg.params, {})
        self.assertIsNone(self.lg.params_prev)
        self.assertIn("미적용: 표본 12 < 30", notes[0])

    def test_better_replay_applied_and_prev_saved(self):
        self.lg.params = {"stop": "or-low"}
        ai = FakeAI([Change("target", "2.5R", "x")])
        notes = tuning.apply_week(self.lg, ai, table({"2R": (0.08, 41), "2.5R": (0.12, 41)}), {}, DEFAULTS)
        self.assertEqual(self.lg.params, {"stop": "or-low", "target": "2.5R"})
        self.assertEqual(self.lg.params_prev, {"stop": "or-low"})
        self.assertIn("target 2R → 2.5R", notes[0])
        self.assertIn("+0.08R → +0.12R, 표본 41", notes[0])

    def test_insufficient_gain_rejected_and_two_changes_apply(self):
        r = table({"2R": (0.10, 50), "2.5R": (0.11, 50), "3R": (0.20, 50)})
        notes = tuning.apply_week(self.lg, FakeAI([Change("target", "2.5R", "x")]), r, {}, DEFAULTS)
        self.assertEqual(self.lg.params, {})
        self.assertIn("미적용", notes[0])
        # 한 주에 두 변경: 두 번째는 첫 번째 적용 뒤 기준으로 평가, prev 는 한 번만 저장
        def replay(p):
            return (0.1 + (0.05 if p["target"] == "3R" else 0) + (0.05 if p["min_volume_x"] == 1.5 else 0), 40)
        ai = FakeAI([Change("target", "3R", "x"), Change("min_volume_x", "1.5", "x"),
                     Change("target", "9R", "x")])
        notes = tuning.apply_week(self.lg, ai, replay, {}, DEFAULTS)
        self.assertEqual(self.lg.params, {"target": "3R", "min_volume_x": 1.5})
        self.assertEqual(self.lg.params_prev, {})
        self.assertEqual(len(notes), 3)
        self.assertIn("메뉴 밖", notes[2])

    def test_ai_off_skips_without_replay(self):
        def boom(p):
            raise AssertionError
        notes = tuning.apply_week(self.lg, FakeAI([], available=False), boom, {}, DEFAULTS)
        self.assertEqual(notes, ["[단타] 주간 조정 건너뜀: AI 꺼짐"])

    def test_revert_restores_prev(self):
        self.assertIn("없", tuning.revert(self.lg))
        self.lg.params = {"target": "3R"}
        self.lg.params_prev = {"stop": "or-low"}
        tuning.revert(self.lg)
        self.assertEqual(self.lg.params, {"stop": "or-low"})
        self.assertIsNone(self.lg.params_prev)

    def test_replay_exception_continues_and_saves(self):
        def replay(p):
            if p["target"] == "3R":
                raise ValueError("x")
            return (0.1 + (0.05 if p["min_volume_x"] == 1.5 else 0), 40)
        ai = FakeAI([Change("target", "3R", "x"), Change("min_volume_x", "1.5", "x")])
        notes = tuning.apply_week(self.lg, ai, replay, {}, DEFAULTS, "2026-W51")
        self.assertIn("재현 실패 (ValueError)", notes[0])
        self.assertEqual(self.lg.params, {"min_volume_x": 1.5})
        self.assertEqual(Ledger(self.lg.path, D("4440"), False).params, {"min_volume_x": 1.5})

    def test_propose_exception_note(self):
        notes = tuning.apply_week(self.lg, FakeAI(RuntimeError("x")), table({}), {}, DEFAULTS, "w")
        self.assertEqual(len(notes), 1)
        self.assertIn("RuntimeError", notes[0])

    def test_params_prev_once_per_week_across_calls(self):
        r = table({"2R": (0.1, 40), "2.5R": (0.2, 40), "3R": (0.3, 40)})
        tuning.apply_week(self.lg, FakeAI([Change("target", "2.5R", "x")]), r, {}, DEFAULTS, "2026-W51")
        self.assertEqual(self.lg.params_prev, {})
        tuning.apply_week(self.lg, FakeAI([Change("target", "3R", "x")]), r, {}, DEFAULTS, "2026-W51")
        self.assertEqual(self.lg.params_prev, {})
        self.assertEqual(self.lg.params, {"target": "3R"})
        def r2(p):
            return (0.3 + (0.1 if p["min_volume_x"] == 2.0 else 0), 40)
        tuning.apply_week(self.lg, FakeAI([Change("min_volume_x", "2", "x")]), r2, {}, DEFAULTS, "2026-W52")
        self.assertEqual(self.lg.params_prev, {"target": "3R"})  # 새 주: 새로 저장
        re = Ledger(self.lg.path, D("4440"), False)
        self.assertEqual((re.params_prev, re.params_prev_week), ({"target": "3R"}, "2026-W52"))

    def test_valid_min_volume_decimal_string(self):
        self.assertTrue(tuning.valid(Change("min_volume_x", "1.50", "x")))
