"""Mock-only tests for the experimental Android Connection modal."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from textual.widgets import Button, Select, Static

from universal_android_connection import Device
from android_connection_screen import AndroidConnectionScreen
from tui import GoogleAITUI


class AndroidConnectionUITests(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_root_verification_in_modal(self):
        with tempfile.TemporaryDirectory() as directory:
            app = GoogleAITUI(repo=Path(directory))
            with patch("android_connection_screen.locate_adb", return_value="adb"), \
                 patch("android_connection_screen.discover", return_value=[
                     Device("one", "device"), Device("two", "device"),
                     Device("off", "offline")]), \
                 patch("android_connection_screen.root_verified", side_effect=[False, True]) as root, \
                 patch("tui.poll_connection"), \
                 patch("tui.subprocess.Popen") as checkout:
                async with app.run_test(size=(110, 40)) as pilot:
                    await pilot.click("#android_connection")
                    for _ in range(40):
                        await pilot.pause(0.05)
                        if isinstance(app.screen, AndroidConnectionScreen) and not app.screen._working:
                            break
                    screen = app.screen
                    self.assertIsInstance(screen, AndroidConnectionScreen)
                    self.assertTrue(screen.query_one("#android_connection_root", Button).disabled)
                    picker = screen.query_one("#android_connection_devices", Select)
                    picker.value = "two"
                    await pilot.pause()
                    self.assertFalse(screen.query_one("#android_connection_root", Button).disabled)
                    for expected in ("ROOT REQUIRED", "ROOT VERIFIED"):
                        screen.root_pressed()
                        for _ in range(40):
                            await pilot.pause(0.05)
                            if not screen._working:
                                break
                        self.assertIn(expected, str(screen.query_one("#android_connection_status", Static).render()))
                    self.assertEqual(root.call_count, 2)
                    root.assert_called_with("adb", "two", check_su=False)
                    self.assertTrue(app._diagnosing)
                    screen.close_pressed()
                    await pilot.pause()
                    self.assertFalse(app._diagnosing)
                checkout.assert_not_called()


if __name__ == "__main__":
    unittest.main()
