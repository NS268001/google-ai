# Universal Android Connection — experimental diagnostics

This branch adds a standalone, vendor-neutral ADB connection and root diagnostic. It does not change the existing dashboard, checkout, payment safeguards, or offer logic.

Run from the repository root on Windows, macOS or Linux with Python 3.10+ and Android SDK Platform-Tools available.

```sh
python universal_android_connection.py --list
python universal_android_connection.py --serial YOUR_ADB_SERIAL
```

To connect to your own authorized ADB endpoint explicitly:

```sh
python universal_android_connection.py --connect 127.0.0.1:5555
```

The address is an example only: use the documented address/port for your running emulator. No port scanning or automatic device rooting is performed. USB authorization must already be approved.

A device passes only when the selected ADB shell reports UID 0. If your authorized development device uses an existing root manager instead, explicitly opt into the UID check with `--check-su`; approve any request on the device. If UID 0 cannot be verified, the command exits with code 2. Connection failures exit with code 1. Listing is informational only. Multiple distinct online serials require explicit selection.

This is an experimental connection diagnostic, not certification that a particular emulator or Google Play configuration works. Root alone does not establish Android-side Frida, application, offer or billing compatibility.

Offline tests:

```sh
python -m unittest discover -s tests -p 'test_universal_android_connection.py' -v
```

Real emulator tests and dashboard integration remain pending.
