"""Non-purchasing connection diagnostics for Windows, macOS and Linux.

This module does not install tools, change emulator settings, start Frida,
load Google One, or launch Google Play Billing. Calling 'adb devices' can
start the *local* ADB server, so this is not a zero-side-effect probe.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
from importlib import metadata
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid

from device_selector import online_serials, prefer_alias, same_boot_transports


FRIDA_REQUIRED = "16.5.9"
ANDROID_16_SDK = 36
GOOGLE_ONE = "com.google.android.apps.subscriptions.red"
GOOGLE_PLAY = "com.android.vending"
GOOGLE_ONE_PLAY_URL = f"https://play.google.com/store/apps/details?id={GOOGLE_ONE}"
SAFE_TEXT = re.compile(r"^[a-zA-Z0-9._:/-]{1,90}$")


@dataclass(frozen=True)
class ConnectionDiagnosis:
    status: str
    headline: str
    details: tuple[str, ...]
    guidance: str


@dataclass(frozen=True)
class ConnectionStatus:
    state: str
    devices: tuple[str, ...] = ()


def poll_connection() -> ConnectionStatus:
    """Inspect existing ADB transports; do not install or connect devices."""
    adb = locate_adb()
    if not adb:
        return ConnectionStatus("missing_adb")
    response = _run(adb, ["devices"])
    if response is None or response.returncode:
        return ConnectionStatus("adb_error")
    online = []
    for line in response.stdout.splitlines()[1:]:
        fields = line.split()
        if len(fields) >= 2 and SAFE_TEXT.fullmatch(fields[0]) and fields[1] == "device":
            online.append(fields[0])
    if not online:
        return ConnectionStatus("disconnected")
    return ConnectionStatus("connected", tuple(sorted(set(online))))


def _clean(value: str, fallback: str = "unknown") -> str:
    text = value.strip()
    return text if SAFE_TEXT.fullmatch(text) else fallback


def locate_adb(platform_name: str | None = None) -> str | None:
    """Find an already-installed ADB binary; never download anything."""
    platform_name = platform_name or sys.platform
    configured = os.environ.get("ADB_PATH")
    if platform_name == "linux":
        binary = shutil.which(configured or "adb")
        if binary:
            return binary
        return str(Path(configured).resolve()) if configured and Path(configured).is_file() else None
    if configured and Path(configured).is_file():
        return configured
    found = shutil.which("adb")
    if found:
        return found
    if platform_name == "linux":
        return None
    home = Path.home()
    if platform_name == "win32":
        paths = [
            Path(__file__).resolve().parent / "platform-tools/adb.exe",
            Path(os.environ.get("LOCALAPPDATA") or home / ".cache") / "google-ai/platform-tools/adb.exe",
            home / "AppData/Local/Android/Sdk/platform-tools/adb.exe",
            Path(os.environ.get("LOCALAPPDATA") or home) / "Android/Sdk/platform-tools/adb.exe",
            Path("C:/Program Files/Netease/MuMuPlayer-12.0/shell/adb.exe"),
            Path("C:/Program Files/Netease/MuMuPlayerGlobal-12.0/shell/adb.exe"),
            Path("C:/Program Files (x86)/Netease/MuMuPlayer-12.0/shell/adb.exe"),
            Path("D:/Program Files/Netease/MuMu/nx_main/adb.exe"),
            Path("D:/Program Files/Netease/MuMu/nx_device/12.0/shell/adb.exe"),
            Path("C:/Program Files/Netease/MuMu/nx_device/12.0/shell/adb.exe"),
            Path("C:/Program Files/Netease/MuMu/nx_main/adb.exe"),
            Path("C:/Program Files/LDPlayer/LDPlayer9/adb.exe"),
            Path("D:/Program Files/LDPlayer/LDPlayer9/adb.exe"),
            Path(os.environ.get("PROGRAMFILES") or "C:/Program Files")
            / "Netease/MuMu Player 12/shell/adb.exe",
        ]
    else:
        paths = [
            Path("/opt/homebrew/bin/adb"),
            Path("/usr/local/bin/adb"),
            home / "Library/Android/sdk/platform-tools/adb",
            home / "Android/Sdk/platform-tools/adb",
        ]
    return next((str(path) for path in paths if path.is_file()), None)


def _run(adb: str, args: list[str]):
    try:
        return subprocess.run(
            [adb, *args], capture_output=True, text=True, errors="replace",
            timeout=8, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def _package_state(response: subprocess.CompletedProcess[str] | None) -> str:
    """Keep failed package-manager queries distinct from an absent package."""
    if response is None or response.stderr.strip():
        return "unknown"
    lines = response.stdout.strip().splitlines()
    if response.returncode == 0 and lines and all(line.startswith("package:/") for line in lines):
        return "installed"
    # Android pm path can return 1 without output when the package is absent.
    if response.returncode in (0, 1) and not lines:
        return "missing"
    return "unknown"


def play_store_major_version(adb: str, serial: str) -> tuple[int | None, str]:
    """Read Google Play Store (major, versionName) from dumpsys without side effects."""
    if not adb or not serial:
        return None, ""
    response = _run(adb, ["-s", serial, "shell", "dumpsys", "package", GOOGLE_PLAY])
    if response is None or response.returncode != 0:
        return None, ""
    match = re.search(r"versionName=([0-9]+)(?:\.[0-9A-Za-z._-]+)?", response.stdout or "")
    if not match:
        return None, ""
    return int(match.group(1)), match.group(0).split("=", 1)[1]


_FINSKY_INSTALLER_DIGEST_RE = re.compile(
    r"(?:Account determined from installer data\s*-|"
    r"Billing preferred account via [^:]+ for " + re.escape(GOOGLE_ONE) + r":)"
    r"\s*\[([A-Za-z0-9_-]{43,44})\]"
)


def play_account_digest(account: str) -> str:
    """Return Play Store Finsky's URL-safe base64 SHA-256 digest for an email."""
    normalized = str(account or "").strip().lower()
    if not normalized:
        return ""
    return base64.urlsafe_b64encode(hashlib.sha256(normalized.encode("utf-8")).digest()).decode("ascii").rstrip("=")


def mark_billing_check(adb: str, serial: str) -> str:
    """Write a non-destructive logcat marker before launching Google One."""
    if not adb or not serial:
        return ""
    marker = uuid.uuid4().hex[:12]
    response = _run(adb, ["-s", serial, "shell", "log", "-t", "EPLUS_BILLING_CHECK", marker])
    if response is None or response.returncode != 0:
        return ""
    return marker


def parse_google_one_billing_digest(log_text: str, marker: str = "") -> str:
    """Extract the latest Finsky installer billing digest for Google One after marker."""
    lines = log_text.splitlines()
    if marker:
        idx = -1
        for pos, line in enumerate(lines):
            if marker in line and "EPLUS_BILLING_CHECK" in line:
                idx = pos
        if idx < 0:
            return ""
        lines = lines[idx + 1:]
    found = ""
    for line in lines:
        if GOOGLE_ONE not in line or "Finsky" not in line:
            continue
        match = _FINSKY_INSTALLER_DIGEST_RE.search(line)
        if match:
            found = match.group(1).rstrip("=")
    return found


def read_google_one_billing_digest(adb: str, serial: str, marker: str = "") -> str:
    """Read recent Finsky billing installer logs via ADB without clearing logcat."""
    if not adb or not serial:
        return ""
    response = _run(adb, ["-s", serial, "logcat", "-d", "-s", "EPLUS_BILLING_CHECK:I", "Finsky:I"])
    if response is None or response.returncode != 0:
        return ""
    return parse_google_one_billing_digest(response.stdout or "", marker)


def billing_installer_account_mismatch(adb: str, serial: str, expected_account: str, marker: str = "") -> bool:
    """True when Finsky binds Google One Billing to a different account digest."""
    expected = play_account_digest(expected_account)
    if not expected:
        return False
    observed = read_google_one_billing_digest(adb, serial, marker)
    return bool(observed and observed != expected)


def open_google_one_listing(expected_serial: str = "") -> str:
    """Open the official app listing on the checked device after a user click."""
    adb = locate_adb()
    if not adb:
        return "missing_adb"
    online = online_serials(adb)
    if not online or (expected_serial and expected_serial not in online):
        return "device_offline"
    serial = expected_serial or prefer_alias(online)
    if not expected_serial and not same_boot_transports(adb, serial, online):
        return "multiple_devices"
    target = ["-s", serial, "shell"]
    play = _run(adb, [*target, "pm", "list", "packages", "-e", GOOGLE_PLAY])
    if play is None or play.returncode:
        return "launch_failed"
    if f"package:{GOOGLE_PLAY}" not in play.stdout.splitlines():
        return "store_unavailable"
    listing = _run(adb, [*target, "am", "start", "-W", "-a", "android.intent.action.VIEW",
                         "-d", GOOGLE_ONE_PLAY_URL, "-p", GOOGLE_PLAY])
    if listing is None or listing.returncode or "Status: ok" not in listing.stdout.splitlines():
        return "launch_failed"
    return "opened"


def open_google_one_app(expected_serial: str = "") -> str:
    """Open the official Google One launcher, never a billing intent."""
    adb = locate_adb()
    if not adb:
        return "missing_adb"
    online = online_serials(adb)
    if not online or (expected_serial and expected_serial not in online):
        return "device_offline"
    serial = expected_serial or prefer_alias(online)
    if not expected_serial and not same_boot_transports(adb, serial, online):
        return "multiple_devices"
    target = ["-s", serial, "shell"]
    packages = _run(adb, [*target, "pm", "list", "packages", "-e", GOOGLE_ONE])
    if packages is None or packages.returncode:
        return "launch_failed"
    if f"package:{GOOGLE_ONE}" not in packages.stdout.splitlines():
        return "app_unavailable"
    launched = _run(adb, [*target, "am", "start", "-W", "-a", "android.intent.action.MAIN",
                          "-c", "android.intent.category.LAUNCHER", "-p", GOOGLE_ONE])
    if launched is None or launched.returncode or "Status: ok" not in launched.stdout.splitlines():
        return "launch_failed"
    return "opened"


def linux_frida_compatibility_issue(adb: str, serial: str) -> str:
    """Fail closed if the pinned Frida version cannot support Android 16."""
    response = _run(adb, ["-s", serial, "shell", "getprop", "ro.build.version.sdk"])
    sdk = response.stdout.strip() if response is not None and response.returncode == 0 else ""
    if not re.fullmatch(r"[1-9][0-9]{0,2}", sdk):
        return "Could not read the Android SDK version. Check the USB connection and retry."
    if int(sdk) >= ANDROID_16_SDK:
        return (
            f"Device setup blocked on Android SDK {sdk}. "
            f"The pinned Frida {FRIDA_REQUIRED} predates Android 16 support."
        )
    return ""


def inspect_connection(platform_name: str | None = None) -> ConnectionDiagnosis:
    """Inspect host/Android prerequisites without touching billing or account data."""
    platform_name = platform_name or sys.platform
    mac = platform_name == "darwin"
    linux = platform_name == "linux"
    shell = {"darwin": "macOS Terminal", "win32": "Windows / PowerShell", "linux": "Linux terminal"}
    details = [f"Host: {shell.get(platform_name, 'POSIX shell')}"]
    try:
        frida = metadata.version("frida")
    except metadata.PackageNotFoundError:
        frida = ""
    details.append(
        f"Frida host: {frida or 'not installed'} "
        f"(toolkit expects {FRIDA_REQUIRED}; no installation attempted)"
    )
    install = ("Install ADB with: brew install android-platform-tools"
               if mac else "Install Android SDK Platform-Tools or enable MuMu ADB")
    if linux:
        install = "Install Android SDK Platform-Tools and add adb to PATH or set ADB_PATH"
    adb = locate_adb(platform_name)
    if not adb:
        return ConnectionDiagnosis(
            "missing_adb", "ADB not found", tuple(details),
            f"{install}. Then open the rooted Android emulator/device and retry.",
        )
    details.append("ADB: installed" if linux else f"ADB: {_clean(adb, 'installed (path hidden)')}")
    response = _run(adb, ["devices"])
    if response is None or response.returncode != 0:
        return ConnectionDiagnosis(
            "adb_error", "ADB did not respond", tuple(details),
            "Check the Android SDK installation and ADB permissions. No checkout was started.",
        )
    devices = []
    for line in response.stdout.splitlines()[1:]:
        fields = line.split()
        if len(fields) >= 2 and SAFE_TEXT.fullmatch(fields[0]):
            devices.append((fields[0], fields[1]))
    online = [serial for serial, state in devices if state == "device"]
    if not online:
        states = ", ".join(sorted({state for _, state in devices})) or "none"
        details.append(f"Android devices: {len(devices)} (states: {_clean(states, 'see adb devices')})")
        if any(state == "unauthorized" for _, state in devices):
            fix = "Unlock Android and approve its USB debugging authorization prompt."
        elif any(state == "offline" for _, state in devices):
            fix = "Restart the Android instance and verify that ADB reports 'device', not 'offline'."
        elif linux and any(state == "no" for _, state in devices):
            fix = "Check Ubuntu's Android USB device rules and your user permissions, then reconnect."
        elif linux:
            fix = "Connect the rooted phone by USB, enable USB debugging, then run adb devices."
        else:
            fix = "Start MuMu or connect a rooted Android phone, enable USB debugging, then run adb devices."
        return ConnectionDiagnosis("no_online_device", "No authorized Android device", tuple(details), fix)
    if len(online) != 1:
        details.append(f"Online Android transports: {len(online)}")
        return ConnectionDiagnosis(
            "ambiguous", "Multiple Android transports", tuple(details),
            ("Disconnect extra devices and retry." if linux else
             "Choose one explicit ADB serial in the toolkit. This diagnostic never guesses which account/device to use."),
        )
    serial = online[0]
    details.append("Android transport: online")
    recovery = (
        "Close and reopen the intended MuMu instance" if platform_name == "win32"
        else "Restart the selected Android device or emulator"
    )
    recovery += ". Wait for the Android home screen, then retry Diagnose Android connection. Billing was not checked."
    abi = _run(adb, ["-s", serial, "shell", "getprop", "ro.product.cpu.abi"])
    if abi is None or abi.returncode != 0:
        details.append("Android shell: unavailable; apps were not checked")
        return ConnectionDiagnosis(
            "android_unresponsive", "Android is not responding over ADB", tuple(details), recovery,
        )
    details.append(f"Android ABI: {_clean(abi.stdout)}")
    play = _run(adb, ["-s", serial, "shell", "pm", "path", GOOGLE_PLAY])
    play_state = _package_state(play)
    app = _run(adb, ["-s", serial, "shell", "pm", "path", GOOGLE_ONE])
    app_state = _package_state(app)
    labels = {"installed": "installed", "missing": "not detected", "unknown": "could not be checked"}
    details.append(f"Google Play Store: {labels[play_state]}")
    details.append(f"Google One: {labels[app_state]}")
    if "unknown" in (play_state, app_state):
        return ConnectionDiagnosis(
            "package_check_failed", "Android apps could not be checked", tuple(details),
            "Android's app query failed or timed out; app installation is unverified. " + recovery,
        )
    root = _run(adb, ["-s", serial, "shell", "id"])
    if root is not None and root.returncode == 0:
        details.append(
            "ADB shell: root" if "uid=0(" in root.stdout
            else "ADB shell: non-root (root may be available through su)"
        )
    if linux and (issue := linux_frida_compatibility_issue(adb, serial)):
        return ConnectionDiagnosis(
            "frida_compatibility_blocked", "Android connected; setup blocked", tuple(details), issue,
        )
    if play_state == "missing":
        return ConnectionDiagnosis(
            "missing_google_play", "Google Play Store not detected", tuple(details),
            "Enable Google Play Store or use an emulator image that includes Google Play. Billing was not checked.",
        )
    if app_state == "missing":
        return ConnectionDiagnosis(
            "missing_google_one", "Android connection found", tuple(details),
            "Install Google One from a trusted source on the selected Android device. Billing was not checked.",
        )
    if frida != FRIDA_REQUIRED:
        return ConnectionDiagnosis(
            "frida_mismatch", "Android connection found", tuple(details),
            "The toolkit uses Frida 16.5.9. Use the platform's existing setup workflow to verify compatibility; no changes were made.",
        )
    return ConnectionDiagnosis(
        "connected", "Basic Android connection found", tuple(details),
        "Root, Android-side Frida, account, offer eligibility and billing remain unverified. Use Step 1 to inspect offers.",
    )
