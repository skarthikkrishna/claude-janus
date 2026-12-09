import unittest

from paging import PageError, page_slice


class HiddenPaging(unittest.TestCase):
    def test_r1_one_based(self):
        items = list(range(10))
        self.assertEqual(page_slice(items, 1, 3), ([0, 1, 2], True))
        self.assertEqual(page_slice(items, 4, 3), ([9], False))
        self.assertEqual(page_slice(items, 2, 5), ([5, 6, 7, 8, 9], False))
        self.assertEqual(page_slice(items, 5, 3), ([], False))

    def test_r2_bad_page(self):
        for p in (0, -1):
            with self.assertRaises(PageError):
                page_slice([1, 2], p, 1)
