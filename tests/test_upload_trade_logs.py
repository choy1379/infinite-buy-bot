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


    def test_logs_gzipped_old_kept_and_problems_alerted(self):
        import gzip
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            g = lambda *a, cwd=d: subprocess.run(["git", *a], cwd=cwd, capture_output=True, check=True)
            g("init", "-q", "--bare", "-b", "main", "origin.git")
            g("clone", "-q", str(d / "origin.git"), "md")
            md = d / "md"
            g("config", "user.email", "t@t", cwd=md)
            g("config", "user.name", "t", cwd=md)
            old = md / "trade-logs/us/logs/daytrade.log.2026-12-19"
            old.parent.mkdir(parents=True)
            old.write_text("old\n", encoding="utf-8")
            g("add", ".", cwd=md)
            g("commit", "-qm", "init", cwd=md)
            g("push", "-q", "origin", "HEAD:main", cwd=md)
            st = d / "state"
            (st / "daytrade").mkdir(parents=True)
            (st / "daytrade/journal.jsonl").write_text('{"a":1}\n', encoding="utf-8")
            (st / "daytrade.log.2026-12-19").write_text("old changed\n", encoding="utf-8")
            (st / "daytrade.log.2026-12-20").write_text("new\n", encoding="utf-8")
            (st / "krtrade.log.2026-12-20").write_text("password=x\n", encoding="utf-8")
            u.STATE, u.PROBLEMS[:] = st, []
            sent = []
            orig = u.subprocess.run
            u.subprocess.run = lambda cmd, **k: sent.append(cmd) or orig(["git", "--version"], capture_output=True) if "notify" in cmd else orig(cmd, **k)
            try:
                old_argv, sys.argv = sys.argv, ["x", str(md)]
                self.assertEqual(u.run(), 0)
            finally:
                sys.argv, u.subprocess.run = old_argv, orig
            logs = md / "trade-logs/us/logs"
            self.assertEqual(old.read_text(encoding="utf-8"), "old\n")  # 이미 올린 파일은 그대로
            self.assertFalse((logs / "daytrade.log.2026-12-19.gz").exists())
            self.assertEqual(gzip.decompress((logs / "daytrade.log.2026-12-20.gz").read_bytes()), (st / "daytrade.log.2026-12-20").read_bytes())
            self.assertTrue((md / "trade-logs/us/journal.jsonl").exists())  # jsonl 은 압축 안 함
            self.assertFalse((md / "trade-logs/kr/logs/krtrade.log.2026-12-20.gz").exists())
            self.assertEqual(len(sent), 1)
            self.assertIn("krtrade.log.2026-12-20", sent[0][-1])
            self.assertNotIn("password", sent[0][-1])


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
