"""Experimental foreground-screen membership candidates, no billing actions.

Only inspect a user-selected, already-open Google One membership screen or
Play subscription detail screen. Candidate labels are not proof of ownership.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from uuid import uuid4
from xml.etree import ElementTree

from device_diagnostics import locate_adb
from device_selector import adb_command, online_serials
from subscription_diagnostics import UNKNOWN, classify_plan

PACKAGES = {"membership": "com.google.android.apps.subscriptions.red",
            "subscription": "com.android.vending"}
HEADINGS = {"membership": {"current plan", "your current plan", "your membership",
                           "gói hiện tại", "gói thành viên của bạn"},
            "subscription": {"subscription details", "manage subscription",
                             "chi tiết gói thuê bao", "quản lý gói thuê bao"}}
# Only exact plan labels; never match promotional sentences or storage alone.
MAX_XML = 2_000_000
SERIAL = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


def extract_candidate(xml: str, page: str) -> str:
    """Return a candidate only for an unambiguous supported foreground page."""
    if page not in PACKAGES or len(xml) > MAX_XML or "<!" in xml:
        return UNKNOWN
    try:
        root = ElementTree.fromstring(xml)
    except (ElementTree.ParseError, ValueError):
        return UNKNOWN
    if root.tag != "hierarchy":
        return UNKNOWN
    nodes = list(root.iter("node"))
    # Ignore system bars, but reject foreign application nodes and mixed pages.
    packages = {n.get("package") for n in nodes if n.get("package")}
    if PACKAGES[page] not in packages or packages - {PACKAGES[page], "com.android.systemui"}:
        return UNKNOWN
    labels = {value.strip() for n in nodes if n.get("package") == PACKAGES[page]
              for value in (n.get("text", ""), n.get("content-desc", "")) if value.strip()}
    if not any(label.casefold() in HEADINGS[page] for label in labels):
        return UNKNOWN
    plans = {classify_plan(label) for label in labels} - {UNKNOWN}
    return next(iter(plans)) if len(plans) == 1 else UNKNOWN


def read_candidate(adb: str, serial: str, page: str) -> str:
    """Fresh UI dump with cleanup; never return raw text or device identifiers."""
    if page not in PACKAGES or not SERIAL.fullmatch(serial):
        return UNKNOWN
    if serial not in online_serials(adb):
        return UNKNOWN
    path = "/sdcard/eplus-membership-" + uuid4().hex + ".xml"
    args = ("-s", serial, "shell")
    try:
        result = adb_command(adb, *args, "uiautomator", "dump", path, timeout=20)
        if result is None or result.returncode != 0:
            return UNKNOWN
        result = adb_command(adb, *args, "cat", path, timeout=8)
        if result is None or result.returncode != 0:
            return UNKNOWN
        return extract_candidate(result.stdout, page)
    finally:
        adb_command(adb, *args, "rm", "-f", path, timeout=5)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--page", required=True, choices=PACKAGES)
    parser.add_argument("--serial", help="Explicit authorized ADB device serial")
    args = parser.parse_args()
    adb = locate_adb()
    if not adb:
        print("ADB unavailable; install Platform-Tools separately.", file=sys.stderr)
        return 2
    devices = online_serials(adb)
    serial = args.serial or (devices[0] if len(devices) == 1 else "")
    if not serial or serial not in devices:
        print("Select exactly one online device using --serial.", file=sys.stderr)
        return 2
    print("Open the current plan or owned subscription detail page on the intended account.")
    try:
        confirmed = input("Confirmed the correct page and account? [y/N] ").strip().lower() == "y"
    except (EOFError, KeyboardInterrupt):
        return 2
    if not confirmed:
        return 2
    candidate = read_candidate(adb, serial, args.page)
    print(json.dumps({"page": args.page, "candidate_plan": candidate,
                      "account_verified_by_tool": False, "ownership_verified": False,
                      "upgrade_eligible": None, "proration_eligible": None}, indent=2))
    return 0 if candidate != UNKNOWN else 1


if __name__ == "__main__":
    sys.exit(main())
