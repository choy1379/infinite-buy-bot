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
            with self.subTest(bad):
                cfg = load("[daytrade]\n" + bad + "\n")
                self.assertIsNone(cfg.daytrade)
                self.assertTrue(cfg.daytrade_error.startswith("[daytrade]"))

    def test_good_menu_values(self):
        dt = load('[daytrade]\nstop="atr:1"\ntarget="3R"\nmin_volume_x=1.5\n').daytrade
        self.assertEqual((dt.stop, dt.target, dt.min_volume_x), ("atr:1", "3R", 1.5))

    def test_min_volume_1_0_allowed(self):
        self.assertEqual(load('[daytrade]\nmin_volume_x=1.0\n').daytrade.min_volume_x, 1.0)

    def test_volume_basis(self):
        dt = load("[daytrade]\n").daytrade
        self.assertEqual((dt.volume_basis, dt.rvol_days), ("open", 20))  # 기본값 = 현재 방식
        dt = load('[daytrade]\nvolume_basis="rvol"\nrvol_days=10\n').daytrade
        self.assertEqual((dt.volume_basis, dt.rvol_days), ("rvol", 10))
        for bad in ('volume_basis = "x"', "rvol_days = 3", "rvol_days = 99"):
            self.assertIsNone(load("[daytrade]\n" + bad + "\n").daytrade)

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

    def test_bad_daytrade_does_not_break_tecl_load(self):
        for bad in ('[daytrade]\nstop = "or-high"\n', '[daytrade]\nai = 1\n', '[daytrade]\nmax_trades_per_day = "x"\n',
                    '[daytrade]\nbudget_usd = "abc"\n'):
            with self.subTest(bad):
                cfg = load(bad)
                self.assertIsNone(cfg.daytrade)
                self.assertIn("daytrade", cfg.daytrade_error)
                self.assertEqual(cfg.symbol, "TECL")

    def test_daytrade_not_table(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "config.toml"
            p.write_text("daytrade = 3\n" + BASE, encoding="utf-8")
            cfg = load_config(p)
        self.assertIsNone(cfg.daytrade)
        self.assertIn("[daytrade]", cfg.daytrade_error)

    def test_ai_not_table_is_config_error(self):
        cfg = load("[daytrade]\nai = \"x\"\n")
        self.assertIn("[daytrade] ai", cfg.daytrade_error)

    def test_good_daytrade_has_no_error(self):
        self.assertIsNone(load("[daytrade]\n").daytrade_error)

    def test_secrets_not_in_repr(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            cfg = load('[daytrade.ai]\napi_key="sk-secret-x"\n')
        self.assertNotIn("sk-secret-x", repr(cfg))
        self.assertNotIn("client_secret='b'", repr(cfg.toss))

    def test_paper_fee_pct(self):
        self.assertEqual(load("[daytrade]\n").daytrade.paper_fee_pct, D("0.1"))
        self.assertEqual(load("[daytrade]\npaper_fee_pct = 0.25\n").daytrade.paper_fee_pct, D("0.25"))
        self.assertIsNotNone(load("[daytrade]\npaper_fee_pct = -1\n").daytrade_error)

    def test_daytrade_command_reports_error_run_does_not(self):
        import contextlib, io
        from laoer import __main__ as cli
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "config.toml"
            p.write_text(BASE + f'[run]\nstate_dir="{(Path(d) / "st").as_posix()}"\n[daytrade]\nstop = "or-high"\n',
                         encoding="utf-8")
            err = io.StringIO()
            self.enterContext(mock.patch.object(cli, "setup_logging"))
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                rc = cli.main(["-c", str(p), "daytrade"])
            self.assertEqual(rc, 2)
            self.assertIn("or-high", err.getvalue())
            with mock.patch.object(cli, "build_bot") as bb, mock.patch.object(cli, "start_live"):
                self.assertEqual(cli.main(["-c", str(p), "run"]), 0)
            bb.return_value.run_forever.assert_called_once()


if __name__ == "__main__":
    unittest.main()


class RetestConfigTest(unittest.TestCase):
    def test_retest_options(self):
        dt = load("[daytrade]\n").daytrade
        self.assertEqual((dt.entry_mode, dt.retest_target, dt.retest_min_volume_x, dt.retest_until),
                         ("first", "0.5R", 1.5, "12:00"))  # 기본값 = 스킬 그대로(첫 돌파)
        dt = load('[daytrade]\nentry_mode="retest"\nretest_target="1R"\nretest_min_volume_x=1.0\nretest_until="10:30"\n').daytrade
        self.assertEqual((dt.entry_mode, dt.retest_target, dt.retest_min_volume_x, dt.retest_until), ("retest", "1R", 1.0, "10:30"))
        for bad in ('entry_mode="x"', 'retest_target="3R"', "retest_min_volume_x=1.2", 'retest_until="16:00"', 'retest_until="9:5"'):
            self.assertIsNone(load("[daytrade]\n" + bad + "\n").daytrade)

    def test_gap_follow(self):
        dt = load("[daytrade]\n").daytrade
        self.assertEqual((dt.gap_follow, dt.gap_risk_limits), (False, False))
        dt = load('[daytrade]\nentry_mode="lasthour"\ngap_follow=true\ngap_risk_limits=true\n').daytrade
        self.assertEqual((dt.entry_mode, dt.gap_follow, dt.gap_risk_limits), ("lasthour", True, True))
        cfg = load('[daytrade]\ngap_follow="false"\n')
        self.assertIsNone(cfg.daytrade)
        self.assertIn("gap_follow", cfg.daytrade_error)

    def test_lasthour_mode(self):
        self.assertEqual(load('[daytrade]\nentry_mode="lasthour"\n').daytrade.entry_mode, "lasthour")
