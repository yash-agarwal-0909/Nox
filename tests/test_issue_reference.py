import unittest

from scripts.issue_reference import parse_issue_reference


class ParseIssueReferenceTests(unittest.TestCase):
    def test_positive_ascii_references(self):
        for value, expected in [("42", 42), ("#42", 42), (" #42 ", 42),
                                ("\t001\n", 1)]:
            with self.subTest(value=value):
                self.assertEqual(parse_issue_reference(value), expected)

    def test_invalid_references(self):
        for value in ("", "  ", "#", "0", "#000", "-1", "#-1", "١٢",
                      "１２", "# 42", "42.0", "##42", "+42", "42 43"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    parse_issue_reference(value)


if __name__ == "__main__":
    unittest.main()
