import unittest

from textutil import slugify


class HiddenSlugify(unittest.TestCase):
    def test_r1_lower_hyphen(self):
        self.assertEqual(slugify("Hello,   World!"), "hello-world")
        self.assertEqual(slugify("--Already--Slugged--"), "already-slugged")

    def test_r2_ascii_fold(self):
        self.assertEqual(slugify("Crème Brûlée"), "creme-brulee")
        self.assertEqual(slugify("日本"), "")

    def test_r3_max_len_no_trailing_hyphen(self):
        self.assertEqual(slugify("abc def ghi", max_len=4), "abc")
        self.assertEqual(slugify("abcdefgh", max_len=5), "abcde")
        self.assertEqual(len(slugify("word " * 30)), 59)
