import unittest

from textutil import normalize_space, word_count


class TextutilTest(unittest.TestCase):
    def test_normalize_space(self):
        self.assertEqual(normalize_space("  a \n b  "), "a b")

    def test_word_count(self):
        self.assertEqual(word_count(""), 0)
        self.assertEqual(word_count("one two  three"), 3)
