import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import upload_trade_logs as u  # noqa: E402


class UploadTradeLogs(unittest.TestCase):
    def test_has_secret(self):
        with tempfile.TemporaryDirectory() as d:
            ok, bad = Path(d, "ok"), Path(d, "bad")
            ok.write_text('{"symbol":"SOXL","pnl":"12.3"}\n', encoding="utf-8")
            bad.write_text("Authorization: Bearer abc\n", encoding="utf-8")
            self.assertFalse(u.has_secret(ok))
            self.assertTrue(u.has_secret(bad))


class DailyLog(unittest.TestCase):
    def test_daytrade_log_is_timed(self):
        import logging
        from logging.handlers import TimedRotatingFileHandler
        from laoer import __main__ as cli
        root = logging.getLogger()
        before = list(root.handlers)
        with tempfile.TemporaryDirectory() as d:
            try:
                cli.setup_logging(Path(d), False, "daytrade.log")
                new = [h for h in root.handlers if h not in before]
                self.assertTrue(any(isinstance(h, TimedRotatingFileHandler) and h.backupCount == 90 for h in new))
            finally:
                for h in [h for h in root.handlers if h not in before]:
                    h.close()
                    root.removeHandler(h)


if __name__ == "__main__":
    unittest.main()
