import unittest
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree.ElementTree import Element, SubElement, tostring

from subscription_ui_probe import PACKAGES, extract_candidate, read_candidate


def fixture(page, *labels, foreign=None):
    root = Element("hierarchy")
    for label in labels:
        SubElement(root, "node", package=PACKAGES[page], text=label)
    if foreign:
        SubElement(root, "node", package=foreign, text="Google AI Pro")
    return tostring(root, encoding="unicode")


class SubscriptionUIProbeTests(unittest.TestCase):
    def test_membership_candidate(self):
        self.assertEqual(extract_candidate(fixture("membership", "Current plan",
                                                   "Google AI Pro (2 TB)"), "membership"), "AI_PRO")

    def test_subscription_candidate(self):
        self.assertEqual(extract_candidate(fixture("subscription", "Subscription details",
                                                   "Google AI Ultra (30 TB)"), "subscription"), "AI_ULTRA")

    def test_reject_wrong_page_and_ambiguous_plans(self):
        for labels in (("Google AI Pro",), ("Current plan", "Google AI Pro", "Google AI Ultra"),
                       ("Current plan", "Upgrade to Google AI Ultra"), ("Current plan", "2 TB")):
            self.assertEqual(extract_candidate(fixture("membership", *labels), "membership"), "UNKNOWN")

    def test_wrong_package_or_invalid_xml(self):
        xml = fixture("subscription", "Current plan", "Google AI Pro")
        self.assertEqual(extract_candidate(xml, "membership"), "UNKNOWN")
        self.assertEqual(extract_candidate("<hierarchy>", "membership"), "UNKNOWN")
        self.assertEqual(extract_candidate(fixture("membership", "Current plan", "Google AI Pro",
                                                   foreign="other.app"), "membership"), "UNKNOWN")

    @patch("subscription_ui_probe.adb_command")
    @patch("subscription_ui_probe.online_serials", return_value=["emulator-5554"])
    def test_capture_and_cleanup(self, online, command):
        command.side_effect = [SimpleNamespace(returncode=0),
                               SimpleNamespace(returncode=0, stdout=fixture("membership", "Current plan", "Google AI Pro")),
                               SimpleNamespace(returncode=0)]
        self.assertEqual(read_candidate("adb", "emulator-5554", "membership"), "AI_PRO")
        calls = command.call_args_list
        self.assertEqual(len(calls), 3)
        path = calls[0].args[-1]
        self.assertEqual(calls[1].args[-1], path)
        self.assertEqual(calls[2].args[-3:], ("rm", "-f", path))

    @patch("subscription_ui_probe.adb_command")
    @patch("subscription_ui_probe.online_serials", return_value=["emulator-5554"])
    def test_failed_dump_still_cleans(self, online, command):
        command.side_effect = [None, SimpleNamespace(returncode=0)]
        self.assertEqual(read_candidate("adb", "emulator-5554", "membership"), "UNKNOWN")
        self.assertEqual(command.call_count, 2)

    @patch("subscription_ui_probe.adb_command")
    @patch("subscription_ui_probe.online_serials", return_value=[])
    def test_offline_device_no_capture(self, online, command):
        self.assertEqual(read_candidate("adb", "emulator-5554", "membership"), "UNKNOWN")
        command.assert_not_called()


if __name__ == "__main__":
    unittest.main()
