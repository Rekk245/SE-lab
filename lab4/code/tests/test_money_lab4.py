"""Table-driven tests for the public RMB-to-cents parser."""

import decimal
import unittest

from shared_ledger import domain


class MoneyLab4Test(unittest.TestCase):
    def test_whole_yuan(self):
        self.assertEqual(domain.money("12"), 1200)

    def test_one_decimal_digit(self):
        self.assertEqual(domain.money("12.3"), 1230)

    def test_two_decimal_digits(self):
        self.assertEqual(domain.money("12.03"), 1203)

    def test_minimum(self):
        self.assertEqual(domain.money("0.01"), 1)

    def test_maximum(self):
        self.assertEqual(domain.money("99999999.99"), domain.MAX_CENT)

    def test_surrounding_whitespace(self):
        self.assertEqual(domain.money(" \t12.03\n"), 1203)

    def test_leading_zero_padding(self):
        self.assertEqual(domain.money("0000000000000000001.23"), 123)

    def test_unaffected_by_decimal_context(self):
        with decimal.localcontext(prec=3, rounding=decimal.ROUND_DOWN):
            self.assertEqual(domain.money("12.34"), 1234)

    def test_invalid_notation(self):
        for text in (
            "", " \t", "-1", "+1", "1e2", "1,000", "1.", ".5",
            "1.001", "１.２", "NaN", "1 2", None, 12,
        ):
            with self.subTest(text=text), self.assertRaises(domain.ValidationError):
                domain.money(text)

    def test_invalid_numeric_range(self):
        for text in ("0", "0.00", "100000000", "999999999999999999999999"):
            with self.subTest(text=text), self.assertRaises(domain.ValidationError):
                domain.money(text)
