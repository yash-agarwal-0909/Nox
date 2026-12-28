import unittest

from scripts.label_slug import normalize_label


class NormalizeLabelTests(unittest.TestCase):
    def test_trims_and_lowercases_label(self):
        self.assertEqual(normalize_label(" Help Wanted "), "help-wanted")

    def test_collapses_mixed_whitespace(self):
        self.assertEqual(normalize_label("\tNeeds \n\t Review\r"), "needs-review")

    def test_preserves_non_whitespace_characters(self):
        self.assertEqual(normalize_label("  Bug/Fix - NOW  "), "bug/fix---now")

    def test_rejects_blank_input(self):
        for label in ("", "  ", "\t\n\r"):
            with self.subTest(label=label), self.assertRaises(ValueError):
                normalize_label(label)


if __name__ == "__main__":
    unittest.main()
