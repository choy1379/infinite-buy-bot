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
        rows = [trade(-1, "1.0")] * 30 + [trade(1, "1.7")] * 30 + [trade(1, "2.5")] * 30
        notes = tuning.propose_week(PARAMS, table({"2R": (0.0, 40)}), rows)
        self.assertTrue(notes[0].startswith("journal 거래 표본 90"))
        prop = [n for n in notes if n.startswith("제안:")]
        self.assertEqual(len(prop), 1)
        self.assertIn("min_volume_x 0 → 1.5", prop[0])
        self.assertIn("표본 60", prop[0])

    def test_whatif_rows_add_samples_and_skip_check(self):
        params = dict(PARAMS)
        wi = lambda r, volx, why, i: {"kind": "whatif", "date": "2026-12-15", "symbol": f"S{i}", "pnl_r": str(r),
                                      "entry_evidence": {"volX": volx}, "reject_reason": why}
        rows = [trade(-1, "1.0")] * 10 + [wi(1, "2.0", "risk BLOCK: x", i) for i in range(30)] \
            + [wi(-1, "1.0", "AI: 갭", 100 + i) for i in range(10)] \
            + [wi(1, "1.6", "거래량 미달: 1.60배 < 2배", 200 + i) for i in range(30)] \
            + [wi(-1, "1.2", "거래량 미달: 1.20배 < 1.5배", 300 + i) for i in range(10)]
        rows.append({**rows[-1], "pnl_r": "5"})  # 같은 날 같은 종목 다음 봉은 표본에 안 셈
        notes = tuning.propose_week(params, table({"2R": (0.0, 40)}), rows)
        self.assertEqual(params, PARAMS)
        self.assertTrue(notes[0].startswith("journal 거래 표본 10"))  # 실제 거래 수엔 안 섞임
        self.assertIn("건너뛴 후보를 샀다면 (그날 실제 5분봉 재현, 참고): 거래량 미달 40건 평균 +0.50R · risk BLOCK 30건 평균 +1.00R · AI 10건 평균 -1.00R", notes)
        self.assertFalse(any("risk BLOCK' 조건" in n for n in notes))  # 위험 규칙은 성적이 좋아도 완화 제안 안 함
        prop = [n for n in notes if n.startswith("제안:")]  # 거래량 비교에 샀다면 표본이 더해짐
        self.assertEqual(len(prop), 1)
        self.assertIn("journal(거래+샀다면) 평균", prop[0])

    def test_skip_proposal_allowlist_and_samples(self):
        wi = lambda why, n: [{"kind": "whatif", "date": "2026-12-15", "symbol": f"{why}{i}", "pnl_r": "1", "reject_reason": why} for i in range(n)]
        rows = wi("타임머신 손절 쪽: x", 30) + wi("늦은 신호: 신호 뒤 20분", 29) + wi("위험 점검 다시 BLOCK: 손실: x", 40) \
            + wi("가격이 올라 손실 한도 초과: x", 40) + wi("DART 주요 공시: x", 40) + wi("AI 보류: x", 40)
        out = tuning.skip_proposals(rows, "kr")
        self.assertEqual(len(out), 1)
        self.assertIn("타임머신 손절 쪽", out[0])
        self.assertEqual(tuning.skip_proposals(rows, "us"), [])

    def test_replay_failure_noted(self):
        def boom(p):
            raise RuntimeError("x")
        notes = tuning.propose_week(PARAMS, boom, [])
        self.assertTrue(any("재현 실패" in n for n in notes))


class VolumeTableTest(unittest.TestCase):
    def test_buckets_and_verdicts(self):
        rows = [trade(-1, "1.0")] * 30 + [trade(1, "1.6")] * 30 + [trade(2, "2.5")] * 15 \
            + [{"kind": "candidate"}, trade(1, "abc"), trade(1, "NaN"), trade(None, "2")]
        vt = tuning.volume_table(rows, 1.5)
        b = {x["label"]: x for x in vt["buckets"]}
        self.assertEqual(list(b), ["<0.5배", "0.5–1배", "1–1.5배", "1.5–2배", "≥2배"])
        self.assertEqual((b["1–1.5배"]["n"], b["1–1.5배"]["totalR"], b["0.5–1배"]["n"]), (30, -30.0, 0))
        self.assertEqual((b["1.5–2배"]["n"], b["1.5–2배"]["win"]), (30, 1.0))
        self.assertAlmostEqual(b["≥2배"]["avgR"], 2.0)
        th = {c["x"]: c for c in vt["thresholds"]}
        self.assertEqual(th[1.5]["verdict"], "현재")
        self.assertEqual((th[0.0]["verdict"], th[2.0]["verdict"]), ("데이터 부족", "데이터 부족"))  # ≥2배 구간 15건 < 30
        self.assertEqual(th[2.0]["thin"], ["≥2배"])
        rows += [trade(2, "2.5")] * 15
        th = {c["x"]: c for c in tuning.volume_table(rows, 1.5)["thresholds"]}
        self.assertEqual(th[0.0]["verdict"], "개선 부족")  # 모든 구간 30건 이상, 평균 R 이 낮아짐
        self.assertEqual(th[2.0]["verdict"], "제안 후보")
        th = {c["x"]: c for c in tuning.volume_table(rows[30:], 2.0)["thresholds"]}
        self.assertEqual(th[1.5]["verdict"], "개선 부족")  # <1.5배 구간이 비어도 1.5 vs 2 비교엔 안 걸림

    def test_display_only_candidates(self):
        rows = [trade(2, "0.7")] * 30 + [trade(2, "1.2")] * 30 + [trade(-1, "1.7")] * 30 + [trade(-1, "2.5")] * 30
        th = {c["x"]: c for c in tuning.volume_table(rows, 1.5)["thresholds"]}
        self.assertEqual((th[0.5]["n"], th[1.0]["n"]), (120, 90))
        self.assertEqual((th[0.5]["verdict"], th[0.0]["verdict"]), ("참고", "제안 후보"))
        notes = tuning.propose_week({**PARAMS, "min_volume_x": 1.5}, table({"2R": (0.0, 40)}), rows)
        self.assertFalse(any("→ 0.5:" in n for n in notes))
        th = {c["x"]: c for c in tuning.volume_table(rows[30:], 1.5)["thresholds"]}
        self.assertEqual(th[0.5]["thin"], ["0.5–1배"])  # <0.5 구간은 0.5 vs 1.5 비교에 안 걸림

    def test_one_is_a_menu_value(self):
        self.assertEqual(tuning._norm("min_volume_x", "1.0"), 1.0)
        rows = [trade(-1, "0.7")] * 30 + [trade(2, "1.2")] * 30 + [trade(1, "1.7")] * 30 + [trade(1, "2.5")] * 30
        th = {c["x"]: c for c in tuning.volume_table(rows, 1.5)["thresholds"]}
        self.assertEqual(th[1.0]["verdict"], "제안 후보")  # 1.0 은 이제 제안 대상
        th = {c["x"]: c for c in tuning.volume_table(rows[:90], 1.0)["thresholds"]}
        self.assertEqual(th[1.0]["verdict"], "현재")

    def test_proposal_needs_both_samples(self):
        rows = [trade(-1, "1.0")] * 10 + [trade(1, "2.0")] * 15  # 현재(0) 25건 → 데이터 부족
        notes = tuning.propose_week(PARAMS, table({"2R": (0.0, 40)}), rows)
        self.assertTrue(any("<1.5배 10건" in n and "데이터 부족" in n and "바꾸지 않음" in n for n in notes))
        self.assertFalse(any(n.startswith("제안:") for n in notes))
        self.assertTrue(any(n.startswith("거래량 배수 구간") and "합계" in n for n in notes))


class RevertTest(unittest.TestCase):
    def test_record_change_and_revert_message(self):
        with tempfile.TemporaryDirectory() as d:
            lg = Ledger(Path(d) / "d.json", D("4440"), False)
            self.assertIn("없", tuning.revert(lg))
            self.assertIsNone(tuning.record_change(lg, dict(PARAMS), "2026-12-16"))  # 첫 실행은 기록만
            self.assertIsNone(lg.params_prev)
            self.assertIsNone(tuning.record_change(lg, {**PARAMS, "min_volume_x": 0}, "2026-12-16"))  # 0 == 0.0
            new = {**PARAMS, "min_volume_x": 1.5}
            self.assertEqual(tuning.record_change(lg, new, "2026-12-17"), "min_volume_x 0 → 1.5")
            lg2 = Ledger(Path(d) / "d.json", D("4440"), False)  # 저장됨
            self.assertEqual((lg2.params, lg2.params_prev, lg2.params_prev_week), (new, PARAMS, "2026-12-17"))
            msg = tuning.revert(lg2)
            self.assertIn("min_volume_x = 0 ", msg)
            self.assertEqual(lg2.params, new)  # config.toml 이 원본이라 장부 규칙은 안 바꿈



class ValidTest(unittest.TestCase):
    def test_valid_min_volume_decimal_string(self):
        self.assertTrue(tuning.valid(Change("min_volume_x", "1.50", "x")))
