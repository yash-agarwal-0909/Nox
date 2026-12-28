import unittest

from scripts.priority_tag import format_priority_tag


class FormatPriorityTagTests(unittest.TestCase):
    def test_formats_all_valid_priorities(self):
        for priority in range(1, 6):
            with self.subTest(priority=priority):
                self.assertEqual(format_priority_tag(priority), f"P{priority}")

    def test_rejects_out_of_range_integers(self):
        for priority in (-1, 0, 6, 100):
            with self.subTest(priority=priority), self.assertRaises(ValueError):
                format_priority_tag(priority)

    def test_rejects_non_integers_including_booleans(self):
        for priority in (True, False, 1.0, "1", None):
            with self.subTest(priority=priority), self.assertRaises(ValueError):
                format_priority_tag(priority)


if __name__ == "__main__":
    unittest.main()
