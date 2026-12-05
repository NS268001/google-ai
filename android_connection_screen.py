"""Experimental, independent Android connection panel for the Textual dashboard."""
from __future__ import annotations

from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, Input, Select, Static

from device_diagnostics import locate_adb
from universal_android_connection import Device, connect, discover, root_verified, select_device


class AndroidConnectionScreen(ModalScreen[None]):
    """Inspect an explicitly selected authorized ADB device, without checkout."""
    CSS = """
    AndroidConnectionScreen { align: center middle; background: #071526 80%; }
    #android_connection_card { width: 72; max-width: 96%; height: 90%;
        max-height: 27; padding: 0 2; background: #15243a; border: round #3d6383; }
    #android_connection_body { height: 1fr; min-height: 1; }
    #android_connection_title { text-style: bold; margin-bottom: 1; }
    #android_connection_devices, #android_connection_endpoint { width: 100%; }
    #android_connection_status { height: auto; margin-top: 1; }
    .android_connection_actions { height: 3; }
    .android_connection_actions Button { width: 1fr; min-width: 0; }
    #android_connection_close { width: 100%; }
    """

    def __init__(self) -> None:
        super().__init__()
        self._working = False
        self._devices: list[Device] = []

    def compose(self) -> ComposeResult:
        with Vertical(id="android_connection_card"):
            yield Static("Android Connection", id="android_connection_title")
            with VerticalScroll(id="android_connection_body"):
                yield Static("Experimental ADB diagnostics · root is required.")
                yield Select([], prompt="Choose an Android device", id="android_connection_devices")
                with Horizontal(classes="android_connection_actions"):
                    yield Button("Refresh devices", id="android_connection_refresh")
                yield Input(placeholder="Authorized host:port", id="android_connection_endpoint")
                with Horizontal(classes="android_connection_actions"):
                    yield Button("Connect endpoint", id="android_connection_connect")
                yield Checkbox("Request UID check via existing su (optional)", id="android_connection_su")
                with Horizontal(classes="android_connection_actions"):
                    yield Button("Verify root", id="android_connection_root", variant="primary")
                yield Static("No root check performed.", id="android_connection_status", markup=False)
                yield Static("Selection is for diagnostics only. It does not select a checkout target or certify app compatibility.")
            yield Button("Close", id="android_connection_close")

    def on_mount(self) -> None:
        self._begin("refresh")

    def _set_working(self, active: bool) -> None:
        self._working = active
        for widget_id in ("devices", "refresh", "endpoint", "connect", "su", "close"):
            self.query_one("#android_connection_" + widget_id).disabled = active
        value = self.query_one("#android_connection_devices", Select).value
        self.query_one("#android_connection_root", Button).disabled = (
            active or not isinstance(value, str)
        )

    def _status(self, message: str) -> None:
        self.query_one("#android_connection_status", Static).update(message)

    def _begin(self, operation: str, value: str = "", check_su: bool = False) -> None:
        if self._working:
            return
        self._set_working(True)
        self._status("Working… root not verified.")
        self._inspect(operation, value, check_su)

    @on(Button.Pressed, "#android_connection_refresh")
    def refresh_pressed(self) -> None:
        self._begin("refresh")

    @on(Button.Pressed, "#android_connection_connect")
    def connect_pressed(self) -> None:
        endpoint = self.query_one("#android_connection_endpoint", Input).value.strip()
        if not endpoint:
            self._status("Enter the authorized ADB host:port.")
            return
        self._begin("connect", endpoint)

    @on(Select.Changed, "#android_connection_devices")
    def selected_changed(self, event: Select.Changed) -> None:
        if not self._working:
            self._status("Device selection changed. Root not verified.")
            self._set_working(False)

    @on(Checkbox.Changed, "#android_connection_su")
    def root_mode_changed(self) -> None:
        if not self._working:
            self._status("Root check mode changed. Verify root again.")

    @on(Button.Pressed, "#android_connection_root")
    def root_pressed(self) -> None:
        value = self.query_one("#android_connection_devices", Select).value
        if not isinstance(value, str):
            self._status("Choose an authorized online Android device.")
            return
        self._begin("root", value, self.query_one("#android_connection_su", Checkbox).value)

    @on(Button.Pressed, "#android_connection_close")
    def close_pressed(self) -> None:
        if not self._working:
            self.dismiss(None)

    @work(thread=True, exclusive=True, group="universal-android-diagnostics")
    def _inspect(self, operation: str, value: str, check_su: bool) -> None:
        devices = None
        preferred = ""
        try:
            adb = locate_adb()
            if not adb:
                raise RuntimeError("ADB not found. Install Android SDK Platform-Tools.")
            if operation == "connect":
                connect(adb, value)
                preferred = value
            devices = discover(adb)
            if operation == "root":
                serial = select_device(devices, value)
                preferred = serial
                if root_verified(adb, serial, check_su=check_su):
                    message = f"{serial}: ROOT VERIFIED (UID 0). ADB/root diagnostics passed only."
                else:
                    message = "ROOT REQUIRED: enable root on the authorized development device and retry."
            elif devices:
                message = "Select an online device and verify root. Root not verified."
            else:
                message = "No ADB devices found. Start your Android instance or connect an authorized endpoint."
        except RuntimeError as exc:
            message = f"Connection blocked: {exc}"
        except Exception:
            message = "Android connection diagnostic failed. Root not verified."
        try:
            self.app.call_from_thread(self._finished, devices, preferred, message)
        except RuntimeError:
            pass

    def _finished(self, devices: list[Device] | None, preferred: str, message: str) -> None:
        if not self.is_mounted:
            return
        picker = self.query_one("#android_connection_devices", Select)
        if devices is not None:
            previous = picker.value
            self._devices = devices
            options = [(f"{d.serial} · {d.state}", d.serial) for d in devices if d.state == "device"]
            picker.set_options(options)
            online = [value for _, value in options]
            selected = preferred if preferred in online else previous if previous in online else None
            if selected is None and len(online) == 1:
                selected = online[0]
            if selected is not None:
                picker.value = selected
            unavailable = [f"{d.serial} ({d.state})" for d in devices if d.state != "device"]
            if unavailable:
                message += "\nUnavailable: " + ", ".join(unavailable)
        # Select changes generated by refreshing the list are queued; render
        # the final diagnostic after those notifications have been processed.
        self.call_after_refresh(self._complete, message)

    def _complete(self, message: str) -> None:
        if self.is_mounted:
            self._set_working(False)
            self._status(message)
