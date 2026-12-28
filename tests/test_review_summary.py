import unittest

from scripts.review_summary import default_review_summary


class DefaultReviewSummaryTests(unittest.TestCase):
    def test_returns_developer_selected_style(self):
        self.assertEqual(default_review_summary(), "detailed")


if __name__ == "__main__":
    unittest.main()
