import os
import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path
from unittest import mock

from laoer.config import ConfigError, load_config

BASE = '[toss]\nclient_id="a"\nclient_secret="b"\n[strategy]\nsymbol="TECL"\ncapital_usd=1000\n'


def load(extra="", **kw):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "config.toml"
        p.write_text(BASE + extra, encoding="utf-8")
        return load_config(p, **kw)


class DtConfigTest(unittest.TestCase):
    def test_no_section_is_none(self):
        self.assertIsNone(load().daytrade)

    def test_defaults_match_spec(self):
        dt = load("[daytrade]\n").daytrade
        self.assertFalse(dt.enabled)
        self.assertTrue(dt.dry_run)
        self.assertEqual(dt.budget_usd, D("4440"))
        self.assertEqual(dt.stop, "or-mid")
        self.assertEqual(dt.target, "2R")
        self.assertEqual(dt.min_volume_x, 0)
        self.assertEqual(dt.stop_equity_pct, 80)
        self.assertEqual(dt.pause_days, 5)
        self.assertEqual(dt.entry_slip_pct, D("0.2"))
        self.assertEqual(dt.entry_timeout_sec, 120)
        self.assertEqual(dt.watch_sec, 5)
        lim = dt.limits()
        self.assertEqual(lim.max_loss_per_trade, D("50"))
        self.assertEqual(lim.max_daily_loss, D("150"))
        self.assertEqual(lim.max_trades_per_day, 3)
        self.assertEqual(lim.max_order_usd, D("4000"))
        self.assertEqual(lim.max_position_pct, 75)
        self.assertEqual(lim.cash_buffer_pct, 10)
        self.assertTrue(dt.ai.enabled)
        self.assertEqual(dt.ai.model, "claude-opus-5-5")

    def test_bad_values_rejected(self):
        for bad in ('stop = "or-high"', 'target = "5R"', "min_volume_x = 3", 'budget_usd = "abc"'):
            with self.subTest(bad), self.assertRaises(ConfigError):
                load("[daytrade]\n" + bad + "\n")

    def test_good_menu_values(self):
        dt = load('[daytrade]\nstop="atr:1"\ntarget="3R"\nmin_volume_x=1.5\n').daytrade
        self.assertEqual((dt.stop, dt.target, dt.min_volume_x), ("atr:1", "3R", 1.5))

    def test_ai_key_env_fallback(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "envkey"}):
            self.assertEqual(load("[daytrade]\n").daytrade.ai.api_key, "envkey")
            self.assertEqual(load('[daytrade.ai]\napi_key="k"\n').daytrade.ai.api_key, "k")
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(load("[daytrade]\n").daytrade.ai.api_key, "")

    def test_example_toml_parses(self):
        dt = load_config(Path(__file__).resolve().parent.parent / "config.example.toml", require_toss=False).daytrade
        self.assertIsNotNone(dt)
        self.assertIs(dt.enabled, False)
        self.assertIs(dt.dry_run, True)


if __name__ == "__main__":
    unittest.main()
