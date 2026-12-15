import unittest
from datetime import datetime, timedelta, timezone

from laoer.bot import Session
from laoer.daytrade.schedule import next_bar_close, window

UTC = timezone.utc
KST = timezone(timedelta(hours=9))


def S(date, sh, sm, eh, em):
    y, m, d = map(int, date.split("-"))
    return Session(date, datetime(y, m, d, sh, sm, tzinfo=UTC),
                   datetime(y, m, d, eh, em, tzinfo=UTC))


class ScheduleTest(unittest.TestCase):
    def test_regular_window(self):
        w = window(S("2026-12-15", 14, 30, 21, 0))
        self.assertEqual(w.scan_start, datetime(2026, 12, 15, 14, 50, tzinfo=UTC))
        self.assertEqual(w.entry_end, datetime(2026, 12, 15, 20, 30, tzinfo=UTC))
        self.assertEqual(w.flat_by, datetime(2026, 12, 15, 20, 55, tzinfo=UTC))
        self.assertEqual(w.entry_end.astimezone(KST).hour, 5)
        self.assertEqual(w.open.utcoffset(), timedelta(hours=-5))

    def test_early_close_window(self):
        w = window(S("2026-11-27", 14, 30, 18, 0))
        self.assertEqual(w.entry_end, datetime(2026, 11, 27, 17, 30, tzinfo=UTC))
        self.assertEqual(w.flat_by, datetime(2026, 11, 27, 17, 55, tzinfo=UTC))
        self.assertEqual(w.scan_start, datetime(2026, 11, 27, 14, 50, tzinfo=UTC))

    def test_dst_window(self):
        w = window(S("2026-10-30", 13, 30, 20, 0))  # EDT
        self.assertEqual(w.open.utcoffset(), timedelta(hours=-4))
        self.assertEqual(w.scan_start, datetime(2026, 10, 30, 13, 50, tzinfo=UTC))
        self.assertEqual(w.flat_by.astimezone(KST),
                         datetime(2026, 10, 31, 4, 55, tzinfo=KST))
        w2 = window(S("2026-11-02", 14, 30, 21, 0))  # EST after DST ends
        self.assertEqual(w2.scan_start.astimezone(KST),
                         datetime(2026, 11, 2, 23, 50, tzinfo=KST))
        self.assertEqual(w2.flat_by.astimezone(KST),
                         datetime(2026, 11, 3, 5, 55, tzinfo=KST))

    def test_next_bar_close_grid(self):
        w = window(S("2026-12-15", 14, 30, 21, 0))
        u = lambda h, m, s=0: datetime(2026, 12, 15, h, m, s, tzinfo=UTC)
        self.assertEqual(next_bar_close(u(14, 0), w), u(14, 35, 5))
        self.assertEqual(next_bar_close(u(14, 30), w), u(14, 35, 5))
        self.assertEqual(next_bar_close(u(14, 34, 59), w), u(14, 35, 5))
        self.assertEqual(next_bar_close(u(14, 35), w), u(14, 40, 5))
        self.assertEqual(next_bar_close(u(14, 37, 12), w), u(14, 40, 5))


if __name__ == "__main__":
    unittest.main()
