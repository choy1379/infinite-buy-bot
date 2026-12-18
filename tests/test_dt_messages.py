import unittest
from decimal import Decimal as D

from laoer.daytrade import messages as M


class PlainWordsTest(unittest.TestCase):
    def test_rule_words_dollars(self):
        self.assertEqual(M.rule_words("or-mid", "0.5R", D(50), 1.5),
                         "손절 개장 15분 범위 중간 · 익절은 손절까지 거리의 0.5배 (지면 최대 약 -$50.00, 이기면 약 +$25.00) · 거래량 1.5배 이상")
        self.assertEqual(M.rule_words("x", "price"), "손절 x · 익절 price")

    def test_entry_title_win_lose_dollars(self):
        m = M.entry_msg("NVDA", 10, D("100"), D("98"), D("101"), D("20"), None, False)
        self.assertIn("(지면 -$20.00 · 이기면 +$10.00)", m.title)


if __name__ == "__main__":
    unittest.main()
