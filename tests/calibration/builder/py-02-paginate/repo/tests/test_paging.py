import unittest

from paging import PageError, page_count


class PagingTest(unittest.TestCase):
    def test_page_count(self):
        self.assertEqual(page_count(0, 10), 0)
        self.assertEqual(page_count(11, 10), 2)
        with self.assertRaises(PageError):
            page_count(5, 0)
