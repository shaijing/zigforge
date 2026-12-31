import unittest

from digit_sum import digit_sum


class DigitSumTests(unittest.TestCase):
    def test_values(self):
        for n in (0, 10, 101, 123456789, 2**64 - 1):
            with self.subTest(n=n):
                self.assertEqual(digit_sum(n), sum(map(int, str(n))))

    def test_invalid_input(self):
        for n in (-1, 2**64):
            with self.assertRaises(OverflowError):
                digit_sum(n)
        with self.assertRaises(TypeError):
            digit_sum("123")
