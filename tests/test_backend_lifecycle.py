import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from desktop.app.services import backend_lifecycle as lifecycle


def health(version):
    return {"application": "Syscontable", "status": "ok", "packaged_version": version}


class BackendLifecycleTests(unittest.TestCase):
    def test_only_known_binary_locations(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            install, temp = root / "install", root / "temp"
            for path in (
                install / lifecycle.BACKEND_NAME,
                temp / "_MEI1234" / "backend" / lifecycle.BACKEND_NAME,
            ):
                self.assertTrue(lifecycle._trusted_executable(path, install, temp))
            for path in (
                install / "python.exe",
                root / lifecycle.BACKEND_NAME,
                temp / "_MEI1234" / lifecycle.BACKEND_NAME,
                temp / "_MEIother" / "backend" / lifecycle.BACKEND_NAME,
            ):
                self.assertFalse(lifecycle._trusted_executable(path, install, temp))

    def test_health_requires_packaged_syscontable_identity(self):
        self.assertIsNone(lifecycle._packaged_version({"packaged_version": "1.0.0"}))
        self.assertIsNone(lifecycle._packaged_version({"application": "Syscontable", "status": "ok"}))
        self.assertEqual(lifecycle._packaged_version(health("1.0.4")), "1.0.4")

    @patch.object(lifecycle, "_health")
    @patch.object(lifecycle, "_port_open")
    @patch.object(lifecycle, "_stop_previous_packaged_api")
    def test_development_listener_is_never_stopped(self, stop, port, get_health):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "backend"
            path.mkdir()
            (path / lifecycle.BACKEND_NAME).touch()
            with patch.object(lifecycle.sys, "frozen", True, create=True), \
                 patch.object(lifecycle.sys, "_MEIPASS", directory, create=True):
                get_health.return_value = {"application": "Syscontable", "status": "ok"}
                port.return_value = True
                with self.assertRaisesRegex(RuntimeError, "puerto 8000"):
                    lifecycle.start_packaged_backend(after_update=True)
                stop.assert_not_called()

    @patch.object(lifecycle, "_health")
    @patch.object(lifecycle, "_wait_port_closed", return_value=False)
    @patch.object(lifecycle, "_stop_previous_packaged_api")
    @patch.object(lifecycle.subprocess, "Popen")
    def test_after_update_releases_old_api_before_starting_new(self, popen, stop, wait_port, get_health):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "backend"
            path.mkdir()
            (path / lifecycle.BACKEND_NAME).touch()
            process = popen.return_value
            process.poll.return_value = None
            calls = []
            stop.side_effect = lambda version: calls.append(("stop", version))
            popen.side_effect = lambda *a, **kw: calls.append(("start", a[0], kw)) or process
            get_health.side_effect = [health("0.1.0"), health(lifecycle.VERSION)]
            with patch.object(lifecycle.sys, "frozen", True, create=True), \
                 patch.object(lifecycle.sys, "_MEIPASS", directory, create=True):
                self.assertIs(lifecycle.start_packaged_backend(after_update=True), process)
            self.assertEqual(calls[0], ("stop", "0.1.0"))
            self.assertEqual(calls[1][0], "start")
            self.assertIn("--managed-desktop", calls[1][1])
            self.assertEqual(calls[1][2]["stdin"], subprocess.PIPE)

    @patch.object(lifecycle.sys, "platform", "win32")
    @patch.object(lifecycle, "_listener_pid", return_value=42)
    @patch.object(lifecycle.psutil, "Process")
    def test_unknown_listener_executable_is_not_terminated(self, process, pid):
        target, current = Mock(), Mock()
        target.username.return_value = current.username.return_value = "user"
        target.exe.return_value = str(Path(tempfile.gettempdir()) / "python.exe")
        process.side_effect = [target, current]
        with self.assertRaisesRegex(RuntimeError, "puerto 8000"):
            lifecycle._stop_previous_packaged_api("1.0.4")
        target.terminate.assert_not_called()

    @patch.object(lifecycle.sys, "platform", "win32")
    @patch.object(lifecycle, "_listener_pid", return_value=42)
    @patch.object(lifecycle, "_health", return_value=health("1.0.4"))
    @patch.object(lifecycle, "_wait_port_closed", return_value=True)
    @patch.object(lifecycle.psutil, "Process")
    def test_recovers_only_verified_legacy_listener(self, process, wait_port, get_health, pid):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(lifecycle.sys, "executable", str(Path(directory) / "Syscontable.exe")):
                target, current = Mock(), Mock()
                target.username.return_value = current.username.return_value = "user"
                target.exe.return_value = str(Path(directory) / lifecycle.BACKEND_NAME)
                target.is_running.return_value = True
                target.cmdline.return_value = [target.exe.return_value]
                target.parent.return_value = None
                process.side_effect = [target, current]
                lifecycle._stop_previous_packaged_api("1.0.4")
                target.terminate.assert_called_once()
                target.wait.assert_called_once_with(timeout=10)
                wait_port.assert_called_once()

    def test_shutdown_closes_private_pipe_and_waits_without_killing(self):
        process = Mock()
        lifecycle.stop_packaged_backend(process)
        process.stdin.close.assert_called_once()
        process.wait.assert_called_once_with(timeout=25)
        process.terminate.assert_not_called()
        process.kill.assert_not_called()

    def test_timeout_does_not_force_kill_managed_backend(self):
        process = Mock()
        process.wait.side_effect = subprocess.TimeoutExpired("backend", 25)
        lifecycle.stop_packaged_backend(process)
        process.terminate.assert_not_called()
        process.kill.assert_not_called()
