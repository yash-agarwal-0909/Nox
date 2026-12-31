import unittest

from scripts.nox_discord_voice_demo import default_notification_style


class DefaultNotificationStyleTests(unittest.TestCase):
    def test_returns_confirmed_default(self):
        self.assertEqual(default_notification_style(), "concise")
