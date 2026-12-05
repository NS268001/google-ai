"""Vendor-neutral Android connection diagnostics (experimental).

Only explicitly authorized ADB targets are inspected. No rooting, app changes,
Frida setup, billing or device identity modifications are performed.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import ipaddress
import re
import sys

from device_diagnostics import locate_adb
from device_selector import adb_command

SERIAL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:%\[\]-]{0,179}$")
HOST = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")


@dataclass(frozen=True)
class Device:
    serial: str
    state: str


def discover(adb: str) -> list[Device]:
    response = adb_command(adb, "devices")
    if response is None or response.returncode != 0:
        raise RuntimeError("ADB device listing failed.")
    devices = {}
    for line in response.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and SERIAL.fullmatch(parts[0]) and parts[1] in (
            "device", "offline", "unauthorized", "no", "recovery", "sideload", "bootloader"
        ):
            devices[parts[0]] = Device(parts[0], parts[1])
    return list(devices.values())


def select_device(devices: list[Device], serial: str | None = None) -> str:
    if serial:
        if not SERIAL.fullmatch(serial):
            raise RuntimeError("Invalid ADB serial.")
        found = next((d for d in devices if d.serial == serial), None)
        if found is None:
            raise RuntimeError("Selected device not found.")
        if found.state != "device":
            raise RuntimeError(f"Selected device is {found.state}; authorize or reconnect it.")
        return found.serial
    online = [d.serial for d in devices if d.state == "device"]
    if not online:
        raise RuntimeError("No authorized online Android device.")
    if len(online) != 1:
        raise RuntimeError("Multiple online devices. Choose one explicitly with --serial.")
    return online[0]


def validate_endpoint(endpoint: str) -> str:
    host, separator, port = endpoint.rpartition(":")
    if not separator or not re.fullmatch(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535:
        raise RuntimeError("Use an explicit host:port endpoint.")
    if host.startswith("[") and host.endswith("]"):
        try:
            ipaddress.IPv6Address(host[1:-1])
        except ValueError as exc:
            raise RuntimeError("Invalid IPv6 endpoint.") from exc
    elif not HOST.fullmatch(host):
        raise RuntimeError("Invalid endpoint hostname.")
    return endpoint


def connect(adb: str, endpoint: str) -> None:
    endpoint = validate_endpoint(endpoint)
    response = adb_command(adb, "connect", endpoint, timeout=15)
    if response is None or response.returncode != 0:
        raise RuntimeError("ADB connect failed.")
    # Some ADB versions report connection failures with exit code zero.
    if not any(d.serial == endpoint and d.state == "device" for d in discover(adb)):
        raise RuntimeError("Endpoint is not an authorized online ADB device.")


def root_verified(adb: str, serial: str, *, check_su: bool = False) -> bool:
    """Verify UID 0 only; optionally ask an existing root manager to run id."""
    if not SERIAL.fullmatch(serial):
        return False
    response = adb_command(adb, "-s", serial, "shell", "id", "-u")
    if response is not None and response.returncode == 0 and response.stdout.strip() == "0":
        return True
    if not check_su:
        return False
    response = adb_command(adb, "-s", serial, "shell", "su", "-c", "id -u", timeout=15)
    return response is not None and response.returncode == 0 and response.stdout.strip() == "0"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="List ADB devices only.")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--serial", help="Select an existing ADB device.")
    target.add_argument("--connect", metavar="HOST:PORT", help="Connect your authorized ADB endpoint.")
    parser.add_argument("--check-su", action="store_true",
                        help="Explicitly request UID check through an existing root manager.")
    args = parser.parse_args(argv)
    if args.list and (args.serial or args.connect or args.check_su):
        parser.error("--list cannot be combined with connection or root-check options")
    try:
        adb = locate_adb()
        if not adb:
            raise RuntimeError("ADB not found. Install Android SDK Platform-Tools.")
        if args.connect:
            connect(adb, args.connect)
        devices = discover(adb)
        if args.list:
            for device in devices:
                print(f"{device.serial}\t{device.state}")
            return 0
        serial = select_device(devices, args.serial or args.connect)
        if not root_verified(adb, serial, check_su=args.check_su):
            print("ROOT REQUIRED: UID 0 was not verified. Enable root on your authorized development device and retry.", file=sys.stderr)
            return 2
        print(f"{serial}: ADB authorized; root verified (UID 0).")
        print("Connection diagnostic passed; app, Frida and subscription compatibility are not established.")
        return 0
    except RuntimeError as exc:
        print(f"Connection blocked: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
