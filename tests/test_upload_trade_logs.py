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

    def test_order_id_passes_but_tokens_blocked(self):
        oid = "1aB2" * 7 + "cD3" + "_" + "eF4g" * 13 + "H5"  # 가짜 주문번호 (31_54 모양)
        self.assertEqual([len(x) for x in oid.split("_")], [31, 54])
        cases = {
            f"[INFO] 233740 진입 주문 접수: 지정가 4780 × 209주, 주문 {oid}, 제한 20초\n": False,
            f'{{"order_id": "{oid}", "entry_order_id": "{oid}", "symbol": "233740"}}\n': False,
            f"주문 {oid} Authorization: Bearer x\n": True,  # 주문번호가 있어도 다른 비밀은 잡음
            "token " + "Zx9" * 15 + "\n": True,  # 밑줄 없는 긴 값
            "ghp_" + "a1B2" * 9 + "\n": True,  # 다른 모양의 밑줄 값
            oid + "X\n": True,  # 모양이 조금이라도 다르면 그대로 잡음
            "https://discord.com/api/webhooks/1/abc\n": True,
        }
        with tempfile.TemporaryDirectory() as d:
            for i, (text, want) in enumerate(cases.items()):
                f = Path(d, str(i))
                f.write_text(text, encoding="utf-8")
                self.assertEqual(u.has_secret(f), want, i)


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
            (md / ".gitignore").write_text("*.log\n", encoding="utf-8")
            g("add", ".", cwd=md)
            g("commit", "-qm", "init", cwd=md)
            g("push", "-q", "origin", "HEAD:main", cwd=md)
            st = d / "bot/state"  # 비트코인 원본은 state/../../ 에서 찾음
            (d / "btc-scalp").mkdir()
            (d / "btc-scalp/scalp.log").write_text("btc\n", encoding="utf-8")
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
            tree = orig(["git", "-C", str(md), "ls-tree", "-r", "--name-only", "origin/main"], capture_output=True, text=True).stdout
            self.assertIn("trade-logs/btc/scalp/scalp.log.txt", tree)  # *.log 무시 규칙에 안 걸림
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
