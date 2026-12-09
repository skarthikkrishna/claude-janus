import unittest

from logstats import summarise


class SummariseTest(unittest.TestCase):
    def test_counts(self):
        c = summarise(["GET / 200", "GET /x 404", "junk", "POST /y 503"])
        self.assertEqual(c, {"2xx": 1, "3xx": 0, "4xx": 1, "5xx": 1, "skipped": 1})
