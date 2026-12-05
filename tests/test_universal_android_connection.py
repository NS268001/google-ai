"""Offline regression coverage for generic ADB connection diagnostics."""
import subprocess
import unittest
from unittest.mock import patch

import universal_android_connection as conn


def result(stdout="", code=0):
    return subprocess.CompletedProcess([], code, stdout, "")


class UniversalConnectionTests(unittest.TestCase):
    def test_discovery_lists_states(self):
        with patch.object(conn, "adb_command", return_value=result(
            "List of devices attached\nemulator-5554 device\nphone unauthorized\nvm offline\n"
        )):
            self.assertEqual(conn.discover("adb"), [
                conn.Device("emulator-5554", "device"),
                conn.Device("phone", "unauthorized"),
                conn.Device("vm", "offline"),
            ])

    def test_multiple_devices_require_explicit_serial(self):
        devices = [conn.Device("one", "device"), conn.Device("two", "device")]
        with self.assertRaisesRegex(RuntimeError, "Multiple"):
            conn.select_device(devices)
        self.assertEqual(conn.select_device(devices, "two"), "two")

    def test_offline_and_unauthorized_are_rejected(self):
        for state in ("offline", "unauthorized"):
            with self.subTest(state=state), self.assertRaisesRegex(RuntimeError, state):
                conn.select_device([conn.Device("phone", state)], "phone")

    def test_invalid_endpoint_rejected(self):
        for value in ("-host:5555", "host:0", "host:65536", "host", "host;cmd:5555"):
            with self.subTest(value=value), self.assertRaises(RuntimeError):
                conn.validate_endpoint(value)

    def test_valid_endpoints(self):
        for endpoint in ("127.0.0.1:5555", "localhost:5555", "[::1]:5555"):
            self.assertEqual(conn.validate_endpoint(endpoint), endpoint)

    def test_connect_checks_actual_online_state(self):
        with patch.object(conn, "adb_command", return_value=result("failed to connect")), \
             patch.object(conn, "discover", return_value=[]):
            with self.assertRaisesRegex(RuntimeError, "not an authorized"):
                conn.connect("adb", "127.0.0.1:5555")

    def test_root_requires_exact_uid_zero(self):
        for response in (None, result("2000"), result("0", 1), result("uid=0 fake")):
            with self.subTest(response=response), patch.object(conn, "adb_command", return_value=response):
                self.assertFalse(conn.root_verified("adb", "phone"))
        with patch.object(conn, "adb_command", return_value=result("0\n")):
            self.assertTrue(conn.root_verified("adb", "phone"))

    def test_su_is_opt_in(self):
        with patch.object(conn, "adb_command", side_effect=[result("2000"), result("0")]) as adb:
            self.assertTrue(conn.root_verified("adb", "phone", check_su=True))
            self.assertEqual(adb.call_count, 2)
        with patch.object(conn, "adb_command", return_value=result("2000")) as adb:
            self.assertFalse(conn.root_verified("adb", "phone"))
            adb.assert_called_once_with("adb", "-s", "phone", "shell", "id", "-u")

    def test_main_blocks_without_root(self):
        with patch.object(conn, "locate_adb", return_value="adb"), \
             patch.object(conn, "discover", return_value=[conn.Device("phone", "device")]), \
             patch.object(conn, "root_verified", return_value=False):
            self.assertEqual(conn.main(["--serial", "phone"]), 2)

    def test_main_lists_without_root_check(self):
        with patch.object(conn, "locate_adb", return_value="adb"), \
             patch.object(conn, "discover", return_value=[conn.Device("phone", "offline")]), \
             patch.object(conn, "root_verified") as root:
            self.assertEqual(conn.main(["--list"]), 0)
            root.assert_not_called()


if __name__ == "__main__":
    unittest.main()
