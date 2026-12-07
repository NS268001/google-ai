"""Offline regression tests for billing-module setup and safe failure reporting."""
import base64
import io
import hashlib
import tempfile
import zipfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ultra0


class BillingModulePermissionTests(unittest.TestCase):
    def _run(self, existing=True, normal="ok", fallback="ok", push_error=None,
             state=None, calls=None):
        if calls is None:
            calls = []
        def shell(*args, **kwargs):
            command = " ".join(str(a) for a in args)
            calls.append(command)
            if command.startswith("shell if [ -L "):
                self.assertIn(f"elif [ -f {ultra0.MODULE_REMOTE} ]", command)
                self.assertIn(f"elif [ -e {ultra0.MODULE_REMOTE} ]", command)
                return state if state is not None else ("present" if existing else "missing")
            if command.startswith("push "):
                self.assertTrue(Path(args[1]).is_file())
                self.assertTrue(kwargs["check"])
                if push_error:
                    raise push_error
            if command.startswith("shell test ! -L "):
                self.assertIn(f"test -f {ultra0.MODULE_REMOTE} && chmod 644 ", command)
                if isinstance(normal, Exception):
                    raise normal
                return normal
            if command.startswith("shell su -c "):
                self.assertIn(f"test ! -L {ultra0.MODULE_REMOTE} && test -f {ultra0.MODULE_REMOTE} && chmod 644 ", command)
                if isinstance(fallback, Exception):
                    raise fallback
                return fallback
            return ""
        with patch.object(ultra0, "sh", side_effect=shell), \
             patch.object(ultra0, "MODULE_B64", base64.b64encode(b"test").decode()):
            ultra0.ensure_module_apk()
        return calls

    def test_explicit_module_integrity(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "module.apk"
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("classes.dex", b"test")
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            for state, remote_hash, expected_push, failure in (
                ("present", digest, False, False),
                ("present", "0" * 64, False, True),
                ("missing", digest, True, False),
                ("missing", "0" * 64, True, True),
                ("present", "", False, True),
            ):
                with self.subTest(state=state, remote_hash=remote_hash):
                    calls = []

                    def shell(*args, **kwargs):
                        command = " ".join(str(arg) for arg in args)
                        calls.append(command)
                        if command.startswith("shell if [ -L "):
                            return state
                        if "sha256sum" in command:
                            return f"{remote_hash}  /data/local/tmp/test.apk" if remote_hash else ""
                        if "chmod 644" in command:
                            return "ok"
                        return ""

                    with patch.object(ultra0, "sh", side_effect=shell):
                        if failure:
                            with self.assertRaisesRegex(RuntimeError, "Billing module setup failed"):
                                ultra0.ensure_module_apk(source, "/data/local/tmp/test.apk")
                        else:
                            ultra0.ensure_module_apk(source, "/data/local/tmp/test.apk")
                    self.assertEqual(expected_push, any(c.startswith("push ") for c in calls))
                    self.assertEqual(not failure, any("chmod 644" in c for c in calls))

    def test_invalid_explicit_module_stops_before_push(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "invalid.apk"
            source.write_bytes(b"not a zip archive")
            with patch.object(ultra0, "sh", return_value="missing") as shell:
                with self.assertRaisesRegex(RuntimeError, "Billing module setup failed"):
                    ultra0.ensure_module_apk(source, "/data/local/tmp/test.apk")
                self.assertFalse(any(call.args[0] == "push" for call in shell.call_args_list))

    def test_existing_module_is_normalized(self):
        calls = self._run()
        self.assertTrue(any(c.startswith("shell test ! -L ") and "chmod 644 " in c for c in calls))
        self.assertFalse(any(c.startswith("push ") for c in calls))

    def test_new_module_is_pushed_before_permission_check(self):
        calls = self._run(existing=False)
        self.assertLess(next(i for i,c in enumerate(calls) if c.startswith("push ")),
                        next(i for i,c in enumerate(calls) if c.startswith("shell test ! -L ")))

    def test_authorized_root_fallback(self):
        calls = self._run(normal=RuntimeError("permission denied"))
        self.assertTrue(any(c.startswith("shell su -c ") for c in calls))

    def test_invalid_path_stops_before_push_or_chmod(self):
        for kind in ("symlink", "dangling symlink", "directory"):
            with self.subTest(kind=kind):
                calls = []
                with self.assertRaisesRegex(RuntimeError, "Billing module setup failed"):
                    self._run(state="invalid", calls=calls)
                self.assertEqual(len(calls), 1)

    def test_unknown_path_state_fails_closed(self):
        calls = []
        with self.assertRaisesRegex(RuntimeError, "Billing module setup failed"):
            self._run(state="", calls=calls)
        self.assertEqual(len(calls), 1)

    def test_root_fallback_cannot_succeed_when_guard_rejects_path(self):
        calls = []
        with self.assertRaisesRegex(RuntimeError, "Billing module setup failed"):
            self._run(normal=RuntimeError("permission denied"),
                      fallback=RuntimeError("not a regular file"), calls=calls)
        self.assertTrue(any(c.startswith("shell su -c ") for c in calls))

    def test_permission_failure_stops_and_emits_safe_marker(self):
        with patch.object(ultra0.sys, "stdout", io.StringIO()) as output:
            with self.assertRaisesRegex(RuntimeError, "Billing module setup failed"):
                self._run(normal="", fallback=RuntimeError("private@example.com"))
        self.assertIn("EPLUS_ISSUE:billing_module_setup_failed", output.getvalue())
        self.assertNotIn("private@example.com", output.getvalue())

    def test_push_failure_stops(self):
        with self.assertRaisesRegex(RuntimeError, "Billing module setup failed"):
            self._run(existing=False, push_error=RuntimeError("push failed"))


class BillingModuleMessageTests(unittest.TestCase):
    def test_native_adapters_preserve_setup_failure(self):
        import macos_runner as adapter
        for env in ({}, {adapter.LINUX_WORKDIR: "/private"}):
            with self.subTest(linux=bool(env)):
                with patch.object(adapter.subprocess, "Popen") as popen, \
                     patch.object(ultra0.sys, "stdout", io.StringIO()) as output:
                    child = popen.return_value.__enter__.return_value
                    child.stdout = iter(["EPLUS_ISSUE:billing_module_setup_failed\n"])
                    child.wait.return_value = 1
                    with self.assertRaisesRegex(RuntimeError, "^Billing module setup failed$"):
                        adapter.run_engine(["python"], env)
                self.assertNotIn("Android stage failed", output.getvalue())

    def test_dashboard_classifies_setup_failure(self):
        from tui_core import cli_issue_outcome, runtime_error_outcome
        for outcome in (
            cli_issue_outcome(["EPLUS_ISSUE:billing_module_setup_failed"], 1),
            runtime_error_outcome("Billing module setup failed", 1),
        ):
            self.assertEqual(outcome.code, "billing_module_setup_failed")
            self.assertFalse(outcome.can_review)
            self.assertIn("permissions", outcome.instruction)


if __name__ == "__main__":
    unittest.main()
