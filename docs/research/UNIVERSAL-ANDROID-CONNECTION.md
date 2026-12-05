# Universal Android Connection — Research

Status: research only; no runtime or checkout changes. Base: `dev`.

## Goal

Evaluate emulator-independent Android connectivity on Windows, macOS and Linux. MuMu remains supported; other emulator vendors and authorized physical Android devices are candidates, not certified integrations.

## Mandatory root requirement

Root access must already be enabled by the device owner through the emulator's documented settings or a supported development image. Merely detecting an ADB connection or a root-related setting is insufficient. Verify actual root authorization on the explicitly selected test device. If root is unavailable, denied, or cannot be verified, mark it incompatible and stop before any privileged setup or subscription operation. Do not attempt automatic rooting, unlocking, integrity bypass or changing device identity. Provide an actionable message to enable root in the chosen emulator's documented settings and retry. A stock non-rooted phone is not supported for root-dependent operations.

## Connection design to evaluate

- Separate generic ADB transport discovery from optional vendor-specific connection helpers.
- List online, offline and unauthorized devices; distinguish USB, local emulator and explicitly authorized TCP connections.
- Require explicit device selection if multiple devices are present; bind all subsequent checks to the selected device.
- Check Android version, CPU ABI, app availability and root capability before declaring an environment ready. Never infer Google offer eligibility from emulator compatibility.
- Keep the existing checkout, account checks, confirmations and payment safety controls unchanged. No automatic purchases or changes to eligibility mechanisms.
- Do not automatically scan networks or connect to arbitrary hosts.

## Candidate matrix (not yet tested)

| Environment | OS | Root gate | Status |
|---|---|---|---|
| MuMu | Windows / Apple Silicon macOS | Required | Existing workflow; Mac end-to-end unverified |
| Genymotion | Windows / macOS / Linux | Required | Research candidate; licensing, image and app availability must be verified |
| Android Studio Emulator | Windows / macOS / Linux | Required | Research candidate; standard Google Play images may not permit root |
| BlueStacks Air | Apple Silicon macOS | Required | Root availability unverified; exclude if unsupported |
| Waydroid | Linux | Required | Research candidate; app availability and compatibility unverified |
| LDPlayer | Windows | Required | Research candidate |
| Authorized physical Android device | Windows / macOS / Linux | Required | Owner-managed rooted test device only |

## Code audit targets

- `setup_env.py`: existing ADB discovery and emulator connection helper.
- `macos_runner.py`: native Android connection and environment validation.
- `tui.py`, `tui_core.py`: device status and selection UX.
- `tests/test_adb_setup.py`, `tests/test_macos.py`, `tests/test_linux.py`, `tests/test_tui_connection_offer.py`: regression coverage.

## Acceptance criteria for a later implementation

1. Missing ADB, unauthorized/offline device and absent/denied root each produce distinct diagnostics.
2. Multiple devices cannot silently select a different target.
3. A non-MuMu authorized rooted development device can complete connection diagnostics without a vendor-specific dependency.
4. Existing MuMu behavior remains covered by regression tests.
5. Root failure blocks privileged setup; unsupported devices are never marked ready.
6. No checkout behavior or payment safeguards are modified by connectivity research.
7. Record actual OS/architecture/emulator/image combinations and test evidence before claiming support.

No real emulator, root access, or checkout tests have been performed in this research branch yet.
