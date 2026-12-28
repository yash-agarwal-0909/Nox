import unittest

from scripts.notification_preference import default_notification_channel


class DefaultNotificationChannelTests(unittest.TestCase):
    def test_returns_developer_selected_default(self):
        self.assertEqual(default_notification_channel(), "in-app")


if __name__ == "__main__":
    unittest.main()
