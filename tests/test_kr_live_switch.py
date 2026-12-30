import unittest
from datetime import datetime

from tools.kr_live import blocked, flip

TEXT = '[daytrade]\r\nlive_orders = false\r\n\r\n[krtrade]\r\n# live_orders = true 면 실전\r\ngap_follow = true\r\nlive_orders = false  # 메모\r\nlive_budget_krw = 2000000\r\n\r\n[krtrade.skill]\r\nx = 1\r\n'


class KrLiveSwitchTest(unittest.TestCase):
    def test_flip_changes_only_krtrade(self):
        on = flip(TEXT, True)
        self.assertEqual(on, TEXT.replace("live_orders = false  # 메모", "live_orders = true  # 메모"))
        self.assertEqual(flip(on, False), TEXT)
        for bad in ("[krtrade]\nx = 1\n", "[krtrade]\nx = 1\n[krtrade.skill]\nlive_orders = false\n", "[daytrade]\nlive_orders = false\n"):
            with self.assertRaises(SystemExit):
                flip(bad, True)

    def test_blocked(self):
        day = lambda h, m: datetime(2027, 1, 4, h, m)  # noqa: E731
        self.assertIsNone(blocked({"positions": []}, day(15, 30)))
        self.assertIsNone(blocked({}, datetime(2027, 1, 2, 9, 0)))  # 토요일
        for st, now in (({"positions": [{}]}, day(16, 0)), ({"live_entry": {"n": 1}}, day(16, 0)), ({}, day(9, 1)), ({}, day(15, 18))):
            self.assertTrue(blocked(st, now))


if __name__ == "__main__":
    unittest.main()