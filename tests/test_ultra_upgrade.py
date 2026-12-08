from datetime import date
import subprocess
import unittest
from unittest.mock import patch

from ultra_upgrade import review_dates
from device_diagnostics import GOOGLE_ONE, open_google_one_app


class UltraUpgradeTests(unittest.TestCase):
    def test_observed_dates_only(self):
        today = date(2026, 12, 8)
        self.assertEqual(review_dates("2027-12-08", today=today), (365, None))
        self.assertEqual(review_dates("2027-12-08", "2027-01-08", today=today), (365, 31))
        self.assertEqual(review_dates("2027-12-08", "2026-12-08", today=today), (365, 0))

    def test_invalid_or_expired_dates_fail_closed(self):
        for value in ("", "20261208", "2027-02-30", "2026-12-08", "2026-12-07"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                review_dates(value, today=date(2026, 12, 8))
        with self.assertRaises(ValueError):
            review_dates("2027-12-08", "2026-12-07", today=date(2026, 12, 8))

    @patch("device_diagnostics._run")
    @patch("device_diagnostics.online_serials", return_value=["device-a", "device-b"])
    @patch("device_diagnostics.locate_adb", return_value="adb")
    def test_offline_selected_device_never_launches(self, adb, online, run):
        self.assertEqual(open_google_one_app("device-c"), "device_offline")
        run.assert_not_called()

    @patch("device_diagnostics._run")
    @patch("device_diagnostics.same_boot_transports", return_value=False)
    @patch("device_diagnostics.prefer_alias", return_value="device-a")
    @patch("device_diagnostics.online_serials", return_value=["device-a", "device-b"])
    @patch("device_diagnostics.locate_adb", return_value="adb")
    def test_ambiguous_device_never_launches(self, adb, online, prefer, same, run):
        self.assertEqual(open_google_one_app(), "multiple_devices")
        run.assert_not_called()

    @patch("device_diagnostics._run")
    @patch("device_diagnostics.online_serials", return_value=["device-a"])
    @patch("device_diagnostics.locate_adb", return_value="adb")
    def test_explicit_device_launches_main_activity_only(self, adb, online, run):
        run.side_effect = [
            subprocess.CompletedProcess([], 0, stdout=f"package:{GOOGLE_ONE}\n"),
            subprocess.CompletedProcess([], 0, stdout="Status: ok\n"),
        ]
        self.assertEqual(open_google_one_app("device-a"), "opened")
        self.assertEqual(run.call_args.args[1],
                         ["-s", "device-a", "shell", "am", "start", "-W", "-a",
                          "android.intent.action.MAIN", "-c",
                          "android.intent.category.LAUNCHER", "-p", GOOGLE_ONE])


if __name__ == "__main__":
    unittest.main()
