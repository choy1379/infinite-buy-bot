import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from laoer import __main__ as cli


def args(**k):
    return SimpleNamespace(**{"status": False, "revert": False, "once": False, **k})


def cfg(tmp, dt):
    return SimpleNamespace(daytrade=dt, run=SimpleNamespace(state_dir=Path(tmp)),
                           toss=SimpleNamespace(client_id="a", client_secret="b", base_url="http://x", account_seq=None))


def run(c, a):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = cli.cmd_daytrade(c, a)
    return rc, out.getvalue()


class DaytradeCmdTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.eng = mock.Mock()
        self.eng.status.return_value.text.return_value = "STATUS"
        self.eng.tick.return_value = 5.0
        p = mock.patch("laoer.daytrade.engine.DayTrader.create", return_value=self.eng)
        p.start()
        self.addCleanup(p.stop)
        for n in ("TossClient", "build_notifier"):
            q = mock.patch.object(cli, n)
            q.start()
            self.addCleanup(q.stop)

    def test_disabled_or_missing(self):
        for dt in (None, SimpleNamespace(enabled=False)):
            rc, out = run(cfg(self.tmp, dt), args(once=True))
            self.assertEqual(rc, 2)
            self.assertIn("꺼져", out)
        self.eng.tick.assert_not_called()

    def test_status_works_when_disabled(self):
        rc, out = run(cfg(self.tmp, SimpleNamespace(enabled=False)), args(status=True))
        self.assertEqual((rc, out.strip()), (0, "STATUS"))

    def test_once(self):
        rc, _ = run(cfg(self.tmp, SimpleNamespace(enabled=True)), args(once=True))
        self.assertEqual(rc, 0)
        self.eng.reconcile.assert_called_once()
        self.eng.tick.assert_called_once()
        self.eng.run_forever.assert_not_called()

    def test_forever_and_live_pid_refusal(self):
        c = cfg(self.tmp, SimpleNamespace(enabled=True))
        self.assertEqual(run(c, args())[0], 0)
        self.eng.run_forever.assert_called_once()
        (Path(self.tmp) / "daytrade.pid").write_text("999999")
        with mock.patch.object(cli, "pid_alive", return_value=True):
            with mock.patch.object(cli, "pid_cmdline", return_value="python -m laoer daytrade"):
                self.assertEqual(run(c, args())[0], 1)
                self.assertEqual(run(c, args(revert=True))[0], 1)
        self.assertEqual(self.eng.run_forever.call_count, 1)

    def test_revert(self):
        with mock.patch("laoer.daytrade.tuning.revert", return_value="REV") as r:
            rc, out = run(cfg(self.tmp, SimpleNamespace(enabled=True)), args(revert=True))
        self.assertEqual((rc, out.strip()), (0, "REV"))
        r.assert_called_once_with(self.eng.ledger)

    def test_own_and_parent_pid_ignored(self):
        f = Path(self.tmp) / "daytrade.pid"
        for pid in (os.getpid(), os.getppid()):
            f.write_text(str(pid))
            self.assertIsNone(cli.live_daytrade_pid(f))

    def test_pid_file_written_and_removed(self):
        f = Path(self.tmp) / "daytrade.pid"
        seen = []
        self.eng.run_forever.side_effect = lambda: seen.append(f.read_text())
        run(cfg(self.tmp, SimpleNamespace(enabled=True)), args())
        self.assertEqual(seen, [str(os.getpid())])
        self.assertFalse(f.exists())

    def test_pid_file_kept_if_replaced(self):
        f = Path(self.tmp) / "daytrade.pid"
        self.eng.run_forever.side_effect = lambda: f.write_text("12345")
        run(cfg(self.tmp, SimpleNamespace(enabled=True)), args())
        self.assertEqual(f.read_text(), "12345")

    def test_reused_pid_of_other_process_ignored(self):
        f = Path(self.tmp) / "daytrade.pid"
        f.write_text("424242")
        with mock.patch.object(cli, "pid_alive", return_value=True):
            with mock.patch.object(cli, "pid_cmdline", return_value="notepad.exe"):
                self.assertIsNone(cli.live_daytrade_pid(f))
            with mock.patch.object(cli, "pid_cmdline", return_value="python -m laoer daytrade"):
                self.assertEqual(cli.live_daytrade_pid(f), 424242)
            with mock.patch.object(cli, "pid_cmdline", return_value=None):
                self.assertEqual(cli.live_daytrade_pid(f), 424242)

    def test_status_without_section(self):
        rc, out = run(cfg(self.tmp, None), args(status=True))
        self.assertEqual(rc, 2)
        self.assertIn("설정이 없습니다", out)

    def test_pid_alive(self):
        self.assertTrue(cli.pid_alive(os.getpid()))
        self.assertFalse(cli.pid_alive(0))


if __name__ == "__main__":
    unittest.main()
