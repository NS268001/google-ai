from contextlib import redirect_stdout
from datetime import date
import io
import json
import subprocess
import unittest
from unittest.mock import MagicMock, patch

from device_diagnostics import GOOGLE_ONE, open_google_one_app, play_store_major_version
from multiline_ultra import FridaBridge, StateError
from ultra_checkout import ULTRA, ULTRA_LABELS
from ultra_upgrade import (
    CHARGE_FULL_PRICE, UPGRADE_CHANGED, UPGRADE_LAUNCHED, UPGRADE_SCAN,
    parse_upgrade_scan, review_dates, run, select_ultra_quotes, select_upgrade_sources,
    upgrade_approval_digest,
)

ULTRA20 = "g1.20tb.v2"


def _purchase(products, *, token="PRIVATE-PRO-TOKEN", state=1, auto_renewing=True, purchase_time=1767225600000):
    return {
        "products": list(products),
        "purchaseToken": token,
        "purchaseState": state,
        "autoRenewing": auto_renewing,
        "purchaseTime": purchase_time,
    }


def _ultra_offer(product=ULTRA, micros=199990000, token="PRIVATE-ULTRA-TOKEN"):
    return {
        "product": product,
        "id": "monthly",
        "token": token,
        "phases": [{
            "micros": micros,
            "formatted": f"${micros / 1000000:.2f}",
            "currency": "USD",
            "period": "P1M",
        }],
    }


class _UpgradeBridge:
    def __init__(self, purchases, offers, launch_code=0):
        self.purchases = purchases
        self.offers = offers
        self.launch_code = launch_code
        self.queried = []
        self.launched = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def query_purchases(self):
        return self.purchases

    def query(self, products):
        self.queried.append(list(products))
        return self.offers

    def launch(self, message):
        self.launched.append(message)
        return {"code": self.launch_code}


def _invoke(bridge, **kwargs):
    with redirect_stdout(io.StringIO()) as out:
        code = run(
            "emulator-5554", "tester@example.com",
            bridge_factory=lambda *_: bridge, **kwargs,
        )
    return code, out.getvalue()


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
    def test_offline_selected_device_never_launches(self, adb, online, run_mock):
        self.assertEqual(open_google_one_app("device-c"), "device_offline")
        run_mock.assert_not_called()

    @patch("device_diagnostics._run")
    @patch("device_diagnostics.same_boot_transports", return_value=False)
    @patch("device_diagnostics.prefer_alias", return_value="device-a")
    @patch("device_diagnostics.online_serials", return_value=["device-a", "device-b"])
    @patch("device_diagnostics.locate_adb", return_value="adb")
    def test_ambiguous_device_never_launches(self, adb, online, prefer, same, run_mock):
        self.assertEqual(open_google_one_app(), "multiple_devices")
        run_mock.assert_not_called()

    @patch("device_diagnostics._run")
    @patch("device_diagnostics.online_serials", return_value=["device-a"])
    @patch("device_diagnostics.locate_adb", return_value="adb")
    def test_explicit_device_launches_main_activity_only(self, adb, online, run_mock):
        run_mock.side_effect = [
            subprocess.CompletedProcess([], 0, stdout=f"package:{GOOGLE_ONE}\n"),
            subprocess.CompletedProcess([], 0, stdout="Status: ok\n"),
        ]
        self.assertEqual(open_google_one_app("device-a"), "opened")
        self.assertEqual(run_mock.call_args.args[1],
                         ["-s", "device-a", "shell", "am", "start", "-W", "-a",
                          "android.intent.action.MAIN", "-c",
                          "android.intent.category.LAUNCHER", "-p", GOOGLE_ONE])

    def test_play_store_major_version_parses_dumpsys(self):
        with patch("device_diagnostics._run", return_value=subprocess.CompletedProcess(
                [], 0, stdout="  versionCode=84411234 minSdk=23\n  versionName=44.1.12-31 [0] [PR]\n")):
            self.assertEqual(play_store_major_version("adb", "emulator-5554"), (44, "44.1.12-31"))
        with patch("device_diagnostics._run", return_value=None):
            self.assertEqual(play_store_major_version("adb", "emulator-5554"), (None, ""))

    def test_select_upgrade_sources_filters_non_pro_and_auto_renew_off(self):
        rows = [
            _purchase(["g1.2tb.ai.12months_eft"], auto_renewing=True),
            _purchase(["g1.2tb.ai.6months_eft"], auto_renewing=False, token="OFF"),
            _purchase(["g1.2tb.ai.3months_eft"], auto_renewing=None, token="UNK"),
            _purchase(["g1.30gb", "g1.workspace_addon"], auto_renewing=True, token="PLANA"),
            _purchase([ULTRA], auto_renewing=True, token="ALREADY"),
            _purchase(["g1.2tb.ai.2months_eft"], state=2, token="PENDING"),
            "invalid",
        ]
        sources = select_upgrade_sources(rows)
        self.assertEqual([row["source_product"] for row in sources], [
            "g1.2tb.ai.12months_eft", "g1.2tb.ai.6months_eft",
            "g1.2tb.ai.3months_eft", ULTRA,
        ])
        self.assertTrue(sources[0]["eligible"])
        self.assertEqual(sources[1]["reason"], "auto_renew_off")
        self.assertFalse(sources[1]["eligible"])
        self.assertEqual(sources[2]["reason"], "auto_renew_unknown")
        self.assertEqual(sources[3]["reason"], "already_ultra")

    def test_scan_never_launches_and_hides_tokens(self):
        bridge = _UpgradeBridge(
            [_purchase(["g1.2tb.ai.12months_eft"])],
            [_ultra_offer(ULTRA, 199990000), _ultra_offer(ULTRA20, 99990000)],
        )
        code, output = _invoke(bridge, play_version_reader=lambda _: "Google Play Store 43.0 is older than 45.x.")
        self.assertEqual(code, 0)
        self.assertEqual(bridge.launched, [])
        self.assertNotIn("PRIVATE-PRO-TOKEN", output)
        self.assertNotIn("PRIVATE-ULTRA-TOKEN", output)
        parsed = parse_upgrade_scan(output)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["sources"][0]["source_product"], "g1.2tb.ai.12months_eft")
        self.assertEqual({o["product"] for o in parsed["ultra_offers"]}, set(ULTRA_LABELS))
        self.assertIn("43.0", parsed["play_store_warning"])

    def test_approved_upgrade_launches_charge_full_price_mode_5(self):
        purchases = [_purchase(["g1.2tb.ai.12months_eft"], token="SECRET-PRO-TOKEN")]
        offers = [_ultra_offer(ULTRA, 199990000), _ultra_offer(ULTRA20, 99990000, token="SECRET-20TB")]
        _, scan_out = _invoke(_UpgradeBridge(purchases, offers), play_version_reader=lambda _: "")
        parsed = parse_upgrade_scan(scan_out)
        source = parsed["sources"][0]
        ultra_20 = next(row for row in parsed["ultra_offers"] if row["product"] == ULTRA20)
        digest = upgrade_approval_digest(source["products"], ultra_20)

        launch_bridge = _UpgradeBridge(purchases, offers)
        code, launch_out = _invoke(
            launch_bridge, product=ULTRA20, source_product="g1.2tb.ai.12months_eft", approved=digest,
        )
        self.assertEqual(code, 0)
        self.assertIn(UPGRADE_LAUNCHED, launch_out)
        self.assertNotIn("SECRET-PRO-TOKEN", launch_out)
        self.assertNotIn("SECRET-20TB", launch_out)
        self.assertEqual(len(launch_bridge.launched), 1)
        message = launch_bridge.launched[0]
        self.assertEqual(message["stage"], "pro-to-ultra-upgrade")
        self.assertEqual(message["oldToken"], "SECRET-PRO-TOKEN")
        self.assertEqual(message["replacementMode"], CHARGE_FULL_PRICE)
        self.assertEqual(message["items"], [{"product": ULTRA20, "offerToken": "SECRET-20TB", "keep": False}])
        self.assertEqual(message["expectedProducts"], [ULTRA20])

    def test_changed_subscription_or_price_refuses_launch(self):
        purchases = [_purchase(["g1.2tb.ai.12months_eft"])]
        offers = [_ultra_offer(ULTRA20, 99990000)]
        _, scan_out = _invoke(_UpgradeBridge(purchases, offers), play_version_reader=lambda _: "")
        parsed = parse_upgrade_scan(scan_out)
        digest = upgrade_approval_digest(parsed["sources"][0]["products"], parsed["ultra_offers"][0])

        # Case 1: autoRenewing turned off before launch
        changed_off = _UpgradeBridge([_purchase(["g1.2tb.ai.12months_eft"], auto_renewing=False)], offers)
        code, out = _invoke(changed_off, product=ULTRA20, source_product="g1.2tb.ai.12months_eft", approved=digest)
        self.assertEqual(code, 2)
        self.assertIn(UPGRADE_CHANGED, out)
        self.assertEqual(changed_off.launched, [])

        # Case 2: Ultra price changed before launch
        changed_price = _UpgradeBridge(purchases, [_ultra_offer(ULTRA20, 129990000)])
        code, out = _invoke(changed_price, product=ULTRA20, source_product="g1.2tb.ai.12months_eft", approved=digest)
        self.assertEqual(code, 2)
        self.assertIn(UPGRADE_CHANGED, out)
        self.assertEqual(changed_price.launched, [])

        # Case 3: Duplicate ambiguous source purchases
        dup_bridge = _UpgradeBridge(purchases * 2, offers)
        code, out = _invoke(dup_bridge, product=ULTRA20, source_product="g1.2tb.ai.12months_eft", approved=digest)
        self.assertEqual(code, 2)
        self.assertEqual(dup_bridge.launched, [])

    def test_billing_flow_error_reports_safe_code_and_blocks_tokens(self):
        purchases = [_purchase(["g1.2tb.ai.12months_eft"], token="RAW-TOKEN")]
        offers = [_ultra_offer(ULTRA20, 99990000, token="RAW-OFFER")]
        _, scan_out = _invoke(_UpgradeBridge(purchases, offers), play_version_reader=lambda _: "")
        parsed = parse_upgrade_scan(scan_out)
        digest = upgrade_approval_digest(parsed["sources"][0]["products"], parsed["ultra_offers"][0])

        failed = _UpgradeBridge(purchases, offers, launch_code=6)
        code, out = _invoke(failed, product=ULTRA20, source_product="g1.2tb.ai.12months_eft", approved=digest)
        self.assertEqual(code, 1)
        self.assertIn("EPLUS_ISSUE:billing_flow_error", out)
        self.assertIn("code=6", out)
        self.assertNotIn("RAW-TOKEN", out)
        self.assertNotIn("RAW-OFFER", out)
        self.assertNotIn(UPGRADE_LAUNCHED, out)

    def test_parse_upgrade_scan_rejects_untrusted_payloads(self):
        self.assertIsNone(parse_upgrade_scan("no marker"))
        self.assertIsNone(parse_upgrade_scan(UPGRADE_SCAN + "{bad json"))
        self.assertIsNone(parse_upgrade_scan(UPGRADE_SCAN + json.dumps({"sources": "bad", "ultra_offers": []})))
        self.assertIsNone(parse_upgrade_scan(UPGRADE_SCAN + json.dumps({
            "sources": [{"source_product": "bad", "products": ["bad"], "auto_renewing": True, "eligible": True, "reason": ""}],
            "ultra_offers": [],
        })))

    def test_frida_bridge_query_purchases_uses_verify_and_fails_closed(self):
        bridge = FridaBridge(timeout=1)
        bridge.script = MagicMock()

        def post_ok(msg):
            self.assertEqual(msg, {"type": "command", "action": "verify"})
            bridge._on_message({"type": "send", "payload": {
                "ev": "purchases", "code": 0,
                "rows": [{"products": ["g1.2tb.ai.12months_eft"], "autoRenewing": True}],
            }}, None)

        bridge.script.post.side_effect = post_ok
        rows = bridge.query_purchases()
        self.assertEqual(rows[0]["autoRenewing"], True)

        def post_err(msg):
            bridge._on_message({"type": "send", "payload": {"ev": "purchases", "code": 3, "rows": []}}, None)

        bridge.script.post.side_effect = post_err
        with self.assertRaisesRegex(StateError, "code=3"):
            bridge.query_purchases()


if __name__ == "__main__":
    unittest.main()
