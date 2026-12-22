import json
import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

from laoer.daytrade.ledger import Ledger, available_cash


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "daytrade.json"

    def ledger(self, paper=False):
        return Ledger(self.path, D("4440"), paper)

    def test_equity_budget_plus_realized(self):
        lg = self.ledger()
        lg.record_exit({"symbol": "NVDA"}, D("-12.5"))
        self.assertEqual(lg.equity(), D("4427.5"))
        self.assertEqual(len(lg.trades), 1)

    def test_drop_below_80pct_pauses(self):
        lg = self.ledger()
        notes = lg.record_exit({"date": "2026-12-15"}, D("-889"))
        self.assertEqual(lg.mode, "paused")
        self.assertEqual(len(notes), 1)
        self.assertIn("3,551.00", notes[0])
        self.assertIn("3,552.00", notes[0])
        self.assertFalse(lg.can_enter())

    def test_resume_after_5_trading_days_half(self):
        lg = self.ledger()
        lg.record_exit({"date": "2026-12-15"}, D("-889"))
        self.assertEqual(lg.on_new_session("2026-12-18", lambda s: 4), [])
        self.assertEqual(lg.mode, "paused")
        notes = lg.on_new_session("2026-12-22", lambda s: 5)
        self.assertEqual(lg.mode, "half")
        self.assertEqual(len(notes), 1)
        self.assertIn("$25", notes[0])
        self.assertEqual(lg.loss_limit(D("50")), D("25"))
        self.assertTrue(lg.can_enter())

    def test_resume_message_full_cash(self):
        lg = Ledger(self.path, D("4440"), False, full_cash=True)
        lg.record_exit({"date": "2026-12-15"}, D("-889"))
        [note] = lg.on_new_session("2026-12-22", lambda s: 5)
        self.assertIn("장부 현금 전부", note)
        self.assertNotIn("절반", note)

    def test_recover_to_active(self):
        lg = self.ledger()
        lg.record_exit({}, D("-889"))
        lg.on_new_session("2026-12-22", lambda s: 5)
        self.assertEqual(lg.record_exit({}, D("0.5")), [])
        self.assertEqual(lg.mode, "half")
        notes = lg.record_exit({}, D("0.5"))
        self.assertEqual(lg.equity(), D("3552.0"))
        self.assertEqual(lg.mode, "active")
        self.assertEqual(len(notes), 1)
        self.assertEqual(lg.loss_limit(D("50")), D("50"))

    def test_half_mode_further_drop_repauses(self):
        lg = self.ledger()
        lg.record_exit({"date": "2026-12-15"}, D("-940"))  # equity 3500
        lg.on_new_session("2026-12-22", lambda s: 5)
        self.assertEqual(lg.half_start_equity, D("3500"))
        self.assertEqual(lg.record_exit({"date": "2026-12-23"}, D("-20")), [])  # 3480 > 3278
        self.assertEqual(lg.mode, "half")
        notes = lg.record_exit({"date": "2026-12-24"}, D("-210"))  # 3270 < 3278
        self.assertEqual(lg.mode, "paused")
        self.assertEqual(lg.paused_until, "2026-12-24")
        self.assertEqual(len(notes), 1)
        self.assertIn("3,270.00", notes[0])
        lg.on_new_session("2026-12-31", lambda s: 5)
        self.assertEqual(lg.half_start_equity, D("3270"))
        self.assertEqual(self.ledger().half_start_equity, D("3270"))

    def test_state_survives_reload(self):
        lg = self.ledger()
        lg.record_exit({"date": "2026-12-15"}, D("-889"))
        lg.params = {"stop": "or-low"}
        lg.save()
        lg2 = self.ledger()
        self.assertEqual(lg2.mode, "paused")
        self.assertEqual(lg2.realized, D("-889"))
        self.assertEqual(lg2.params, {"stop": "or-low"})

    def test_cash_subtracts_tecl_reserve_minus_open_orders(self):
        self.assertEqual(available_cash(D(4440), D(6000), D(2060), D(2060), False), D(4440))
        self.assertEqual(available_cash(D(4440), D(3000), D(2060), D(0), False), D(940))
        self.assertEqual(available_cash(D(4440), D(1000), D(2060), D(0), False), D(0))

    def test_paper_cash_is_equity(self):
        self.assertEqual(available_cash(D(4440), D(0), D(2060), D(0), True), D(4440))

    def test_paper_and_live_separate(self):
        live, paper = self.ledger(False), self.ledger(True)
        live.record_exit({}, D("-10"))
        paper.record_exit({}, D("20"))
        live2, paper2 = self.ledger(False), self.ledger(True)
        self.assertEqual(live2.realized, D("-10"))
        self.assertEqual(paper2.realized, D("20"))
        self.assertEqual(set(json.loads(self.path.read_text(encoding="utf-8"))), {"live", "paper"})


if __name__ == "__main__":
    unittest.main()
