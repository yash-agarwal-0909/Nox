import unittest

from scripts.discord_digest_layout import default_digest_layout


class DefaultDigestLayoutTests(unittest.TestCase):
    def test_returns_confirmed_default(self):
        self.assertEqual(default_digest_layout(), "compact")


if __name__ == "__main__":
    unittest.main()
