import unittest

from scripts.branch_display_name import branch_display_name


class BranchDisplayNameTests(unittest.TestCase):
    def test_uses_last_component_and_replaces_separators(self):
        self.assertEqual(branch_display_name("feature/add-tests"), "Add tests")
        self.assertEqual(branch_display_name("a/b/foo--__bar_baz"), "Foo bar baz")

    def test_trims_and_preserves_remaining_case(self):
        self.assertEqual(branch_display_name("  _hello WORLD-  "), "Hello WORLD")
        self.assertEqual(branch_display_name("Already Named"), "Already Named")

    def test_rejects_blank_result(self):
        for branch in ("", "   ", "feature/", "feature/-__-", " / _ "):
            with self.subTest(branch=branch):
                with self.assertRaises(ValueError):
                    branch_display_name(branch)


if __name__ == "__main__":
    unittest.main()
