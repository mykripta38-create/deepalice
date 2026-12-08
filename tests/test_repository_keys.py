import unittest

from app.database.repository import profile_archive_session_id


class ProfileArchiveKeyTests(unittest.TestCase):
    def test_archive_key_is_stable_and_profile_specific(self):
        first = profile_archive_session_id("same-yandex-session", "station-1", 3)
        second = profile_archive_session_id("same-yandex-session", "station-1", 4)
        self.assertEqual(first, profile_archive_session_id("same-yandex-session", "station-1", 3))
        self.assertNotEqual(first, second)
        self.assertEqual(len(first), 64)

    def test_archive_key_separates_devices_and_sessions(self):
        base = profile_archive_session_id("session-a", "station-1", 3)
        self.assertNotEqual(base, profile_archive_session_id("session-a", "station-2", 3))
        self.assertNotEqual(base, profile_archive_session_id("session-b", "station-1", 3))


if __name__ == "__main__":
    unittest.main()
