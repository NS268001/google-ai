"""Offline tests for non-purchasing connection diagnostics."""
import subprocess
import tempfile
from pathlib import Path
import unittest
from unittest.mock import call, patch

import device_diagnostics as diag


def result(stdout="", returncode=0):
    return subprocess.CompletedProcess([], returncode, stdout, "")


class ConnectionGuideTests(unittest.TestCase):
    def inspect_with_responses(self, *, abi=None, play=None, app=None):
        responses = {
            "ro.product.cpu.abi": abi,
            diag.GOOGLE_PLAY: play,
            diag.GOOGLE_ONE: app,
        }

        def fake_run(adb, args):
            if args == ["devices"]:
                return result("List of devices attached\nemulator-5554 device\n")
            if args[-1] == "id":
                return result("uid=2000(shell)\n")
            return responses[args[-1]]

        with patch.object(diag, "locate_adb", return_value="adb"), \
             patch.object(diag.metadata, "version", return_value="16.5.9"), \
             patch.object(diag, "_run", side_effect=fake_run) as run:
            return diag.inspect_connection("win32"), run

    def test_unresponsive_shell_does_not_claim_apps_are_missing(self):
        for response in (None, result("", 1)):
            with self.subTest(response=response):
                found, run = self.inspect_with_responses(abi=response)
                self.assertEqual(found.status, "android_unresponsive")
                self.assertIn("not responding", found.headline)
                self.assertIn("MuMu", found.guidance)
                self.assertIn("Billing was not checked", found.guidance)
                self.assertNotIn("not detected", " ".join(found.details))
                self.assertNotIn("pm", str(run.call_args_list))

    def test_failed_package_queries_are_unknown_and_sanitized(self):
        installed = result("package:/data/app/base.apk\n")
        failures = (
            None,
            subprocess.CompletedProcess([], 1, "", "adb: device offline emulator-5554"),
            result("Error: package service unavailable private@example.test", 1),
            result("Error: package service unavailable private@example.test"),
            result("", 2),
        )
        for package in (diag.GOOGLE_PLAY, diag.GOOGLE_ONE):
            for failure in failures:
                with self.subTest(package=package, failure=failure):
                    found, _ = self.inspect_with_responses(
                        abi=result("arm64-v8a\n"),
                        play=failure if package == diag.GOOGLE_PLAY else installed,
                        app=failure if package == diag.GOOGLE_ONE else installed,
                    )
                    self.assertEqual(found.status, "package_check_failed")
                    self.assertIn("could not be checked", " ".join(found.details))
                    self.assertIn("Billing was not checked", found.guidance)
                    rendered = " ".join((found.headline, *found.details, found.guidance))
                    for private in ("private@example.test", "emulator-5554", "data/app", "Error:"):
                        self.assertNotIn(private, rendered)

    def test_incomplete_package_check_takes_priority_over_missing_app(self):
        for play, app in ((result(), None), (None, result())):
            with self.subTest(play=play, app=app):
                found, _ = self.inspect_with_responses(abi=result("arm64-v8a"), play=play, app=app)
                self.assertEqual(found.status, "package_check_failed")

    def test_successful_empty_package_query_still_reports_missing_app(self):
        installed = result("package:/data/app/base.apk\n")
        for code in (0, 1):
            for package, expected in ((diag.GOOGLE_PLAY, "missing_google_play"),
                                      (diag.GOOGLE_ONE, "missing_google_one")):
                with self.subTest(package=package, code=code):
                    found, _ = self.inspect_with_responses(
                        abi=result("arm64-v8a\n"),
                        play=result("", code) if package == diag.GOOGLE_PLAY else installed,
                        app=result("", code) if package == diag.GOOGLE_ONE else installed,
                    )
                    self.assertEqual(found.status, expected)

    def test_google_one_listing_only_opens_play_on_the_checked_device(self):
        with patch.object(diag, "locate_adb", return_value="adb"), \
             patch.object(diag, "online_serials", return_value=["emulator-5554", "emulator-5556"]), \
             patch.object(diag, "_run", side_effect=[
                 result("package:com.android.vending\n"), result("Status: ok\n"),
             ]) as run:
            self.assertEqual(diag.open_google_one_listing("emulator-5556"), "opened")
        self.assertEqual(run.call_args_list, [
            call("adb", ["-s", "emulator-5556", "shell", "pm", "list", "packages", "-e", "com.android.vending"]),
            call("adb", ["-s", "emulator-5556", "shell", "am", "start", "-W", "-a", "android.intent.action.VIEW",
                         "-d", "https://play.google.com/store/apps/details?id=com.google.android.apps.subscriptions.red",
                         "-p", "com.android.vending"]),
        ])

    def test_google_one_listing_rejects_disconnected_target_or_ambiguous_devices(self):
        with patch.object(diag, "locate_adb", return_value="adb"), \
             patch.object(diag, "online_serials", return_value=["emulator-5554", "emulator-5556"]), \
             patch.object(diag, "same_boot_transports", return_value=False), \
             patch.object(diag, "_run") as run:
            self.assertEqual(diag.open_google_one_listing("offline"), "device_offline")
            self.assertEqual(diag.open_google_one_listing(), "multiple_devices")
        run.assert_not_called()

    def test_google_one_listing_requires_enabled_play_store(self):
        with patch.object(diag, "locate_adb", return_value="adb"), \
             patch.object(diag, "online_serials", return_value=["emulator-5554"]), \
             patch.object(diag, "_run", return_value=result()) as run:
            self.assertEqual(diag.open_google_one_listing(), "store_unavailable")
        run.assert_called_once()

    def test_poll_only_reads_adb_transports(self):
        with patch.object(diag, "locate_adb", return_value="adb"), \
             patch.object(diag, "_run", return_value=result(
                 "List of devices attached\nemulator-5554 device\nemulator-5556 offline\n")) as run:
            found = diag.poll_connection()
        self.assertEqual(found.state, "connected")
        self.assertEqual(found.devices, ("emulator-5554",))
        run.assert_called_once_with("adb", ["devices"])

    def test_poll_missing_and_unauthorized_are_not_connected(self):
        with patch.object(diag, "locate_adb", return_value=None):
            self.assertEqual(diag.poll_connection().state, "missing_adb")
        with patch.object(diag, "locate_adb", return_value="adb"), \
             patch.object(diag, "_run", return_value=result("List of devices attached\nemulator-5554 unauthorized\n")):
            self.assertEqual(diag.poll_connection().state, "disconnected")

    def test_adb_path_configuration_is_used(self):
        with tempfile.TemporaryDirectory() as folder:
            adb = Path(folder) / "adb.exe"
            adb.touch()
            with patch.dict(diag.os.environ, {"ADB_PATH": str(adb)}), \
                 patch.object(diag.shutil, "which", return_value=None):
                self.assertEqual(diag.locate_adb("win32"), str(adb))

    def test_missing_adb_gives_native_macos_guidance(self):
        with patch.object(diag, "locate_adb", return_value=None), \
             patch.object(diag.metadata, "version", side_effect=diag.metadata.PackageNotFoundError):
            found = diag.inspect_connection("darwin")
        self.assertEqual(found.status, "missing_adb")
        self.assertIn("brew install android-platform-tools", found.guidance)
        self.assertNotIn("PowerShell", " ".join(found.details + (found.guidance,)))

    def test_missing_adb_gives_windows_guidance(self):
        with patch.object(diag, "locate_adb", return_value=None), \
             patch.object(diag.metadata, "version", return_value="16.5.9"):
            found = diag.inspect_connection("win32")
        self.assertIn("MuMu", found.guidance)
        self.assertNotIn("brew", found.guidance)

    def test_unauthorized_device_has_actionable_message(self):
        with patch.object(diag, "locate_adb", return_value="adb"), \
             patch.object(diag.metadata, "version", return_value="16.5.9"), \
             patch.object(diag, "_run", return_value=result("List of devices attached\nemulator-5554 unauthorized\n")):
            found = diag.inspect_connection("win32")
        self.assertEqual(found.status, "no_online_device")
        self.assertIn("approve", found.guidance)

    def test_multiple_devices_fail_closed(self):
        with patch.object(diag, "locate_adb", return_value="adb"), \
             patch.object(diag.metadata, "version", return_value="16.5.9"), \
             patch.object(diag, "_run", return_value=result("List of devices attached\nemulator-5554 device\n127.0.0.1:16384 device\n")) as run:
            found = diag.inspect_connection("win32")
        self.assertEqual(found.status, "ambiguous")
        self.assertEqual(run.call_count, 1)

    def test_connected_device_uses_only_inspection_commands(self):
        calls = []
        def fake_run(adb, args):
            calls.append(args)
            if args == ["devices"]:
                return result("List of devices attached\nemulator-5554 device\n")
            if args[-2:] == ["getprop", "ro.product.cpu.abi"]:
                return result("arm64-v8a\n")
            if args[-3:] == ["pm", "path", diag.GOOGLE_ONE]:
                return result("package:/data/app/google-one/base.apk\n")
            if args[-3:] == ["pm", "path", diag.GOOGLE_PLAY]:
                return result("package:/data/app/play/base.apk\n")
            if args[-1:] == ["id"]:
                return result("uid=2000(shell) gid=2000(shell)\n")
            raise AssertionError(args)
        with patch.object(diag, "locate_adb", return_value="adb"), \
             patch.object(diag.metadata, "version", return_value="16.5.9"), \
             patch.object(diag, "_run", side_effect=fake_run):
            found = diag.inspect_connection("darwin")
        self.assertEqual(found.status, "connected")
        self.assertIn("Basic Android", found.headline)
        self.assertIn("unverified", found.guidance)
        self.assertEqual(len(calls), 5)
        flattened = str(calls).lower()
        for unsafe in ("connect", "install", "push", "root", "force-stop", "billing", "frida-server", "tap"):
            self.assertNotIn(unsafe, flattened)

    def test_missing_google_one_does_not_claim_billing_ready(self):
        def fake_run(adb, args):
            if args == ["devices"]:
                return result("List of devices attached\nemulator-5554 device\n")
            if args[-2:] == ["getprop", "ro.product.cpu.abi"]:
                return result("arm64-v8a\n")
            if args[-3:] == ["pm", "path", diag.GOOGLE_PLAY]:
                return result("package:/data/app/play/base.apk\n")
            return result("", 1)
        with patch.object(diag, "locate_adb", return_value="adb"), \
             patch.object(diag.metadata, "version", return_value="16.5.9"), \
             patch.object(diag, "_run", side_effect=fake_run):
            found = diag.inspect_connection("win32")
        self.assertEqual(found.status, "missing_google_one")
        self.assertIn("not detected", " ".join(found.details))

    def test_missing_play_store_is_reported(self):
        def fake_run(adb, args):
            if args == ["devices"]:
                return result("List of devices attached\nemulator-5554 device\n")
            if args[-2:] == ["getprop", "ro.product.cpu.abi"]:
                return result("arm64-v8a\n")
            if args[-3:] == ["pm", "path", diag.GOOGLE_ONE]:
                return result("package:/data/app/one/base.apk\n")
            return result("", 1)
        with patch.object(diag, "locate_adb", return_value="adb"), \
             patch.object(diag.metadata, "version", return_value="16.5.9"), \
             patch.object(diag, "_run", side_effect=fake_run):
            found = diag.inspect_connection("win32")
        self.assertEqual(found.status, "missing_google_play")

    def test_safe_text_does_not_echo_unsupported_data(self):
        self.assertEqual(diag._clean("secret\nanother"), "unknown")


if __name__ == "__main__":
    unittest.main()
