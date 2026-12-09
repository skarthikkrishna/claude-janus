import unittest

from paging import PageError, page_slice


class PageSliceTest(unittest.TestCase):
    def test_first_and_last(self):
        self.assertEqual(page_slice(list(range(5)), 1, 2), ([0, 1], True))
        self.assertEqual(page_slice(list(range(5)), 3, 2), ([4], False))

    def test_page_zero(self):
        with self.assertRaises(PageError):
            page_slice([1], 0, 1)
