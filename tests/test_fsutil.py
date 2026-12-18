import tempfile
import unittest
from pathlib import Path
from unittest import mock

from laoer import fsutil


class ReplaceFileTest(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp())
        self.tmp, self.dst = d / "a.tmp", d / "a.json"
        self.tmp.write_text("new")

    def test_retries_then_succeeds(self):
        real, calls = fsutil.os.replace, []

        def flaky(a, b):
            calls.append(1)
            if len(calls) < 3:
                raise PermissionError(5)
            real(a, b)

        with mock.patch.object(fsutil.os, "replace", flaky), mock.patch.object(fsutil.time, "sleep"):
            fsutil.replace_file(self.tmp, self.dst)
        self.assertEqual((len(calls), self.dst.read_text()), (3, "new"))

    def test_gives_up_and_raises(self):
        with mock.patch.object(fsutil.os, "replace", side_effect=PermissionError(5)) as m, mock.patch.object(fsutil.time, "sleep"):
            with self.assertRaises(PermissionError):
                fsutil.replace_file(self.tmp, self.dst)
        self.assertEqual(m.call_count, fsutil.RETRIES)


if __name__ == "__main__":
    unittest.main()
