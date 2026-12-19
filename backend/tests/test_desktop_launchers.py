"""Tests for the non-GUI parts of the desktop client/server launchers.

These run on Linux/CI as well; the pywebview window and Windows installers
themselves can only be exercised on Windows.
"""

import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    from tests.e2e_utils import ApiClient, clean_env, free_port, wait_until
except ImportError:  # unittest discover -s tests
    from e2e_utils import ApiClient, clean_env, free_port, wait_until

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from unittest import mock

from desktop import client_app as desktop_client  # noqa: E402
from desktop import config as desktop_config  # noqa: E402
from desktop import server_app  # noqa: E402
from desktop import setup_server  # noqa: E402


class DesktopConfigAndSetupTests(unittest.TestCase):
    def test_url_normalization_and_config_roundtrip(self):
        self.assertEqual(
            desktop_config.normalize_server_url("192.168.1.20:8000/"),
            "http://192.168.1.20:8000",
        )
        self.assertEqual(
            desktop_config.normalize_server_url(" https://school.example "),
            "https://school.example",
        )
        self.assertEqual(
            desktop_config.normalize_server_url("http://[::1]:8000/"),
            "http://[::1]:8000",
        )
        self.assertEqual(
            desktop_config.client_app_url("http://office-pc:8000/"),
            f"http://office-pc:8000/?v={desktop_config.APP_VERSION}&desktop=1",
        )
        self.assertEqual(
            desktop_config.client_app_url(
                "http://office-pc:8000/", "http://127.0.0.1:9999/setup"
            ),
            f"http://office-pc:8000/?v={desktop_config.APP_VERSION}&desktop=1"
            "&setup=http%3A%2F%2F127.0.0.1%3A9999%2Fsetup",
        )
        for bad in ("", "ftp://server", "http://", "http://host:99999", "http://host/page"):
            with self.assertRaises(ValueError, msg=bad):
                desktop_config.normalize_server_url(bad)

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "nested" / "config.json"
            self.assertIsNone(desktop_config.get_client_server_url(path))
            saved = desktop_config.save_client_config("school-office:8000/", path)
            self.assertEqual(saved["server_url"], "http://school-office:8000")
            self.assertEqual(
                desktop_config.get_client_server_url(path),
                "http://school-office:8000",
            )
            # Corrupt config is treated as not configured, not a crash.
            path.write_text("{not json", encoding="utf-8")
            self.assertIsNone(desktop_config.get_client_server_url(path))

    def test_setup_and_retry_pages(self):
        class HealthHandler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):  # noqa: A002
                return

            def do_GET(self):  # noqa: N802
                if self.path == "/health":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"status":"ok"}')
                else:
                    self.send_response(404)
                    self.end_headers()

        health = ThreadingHTTPServer(("127.0.0.1", 0), HealthHandler)
        health_thread = threading.Thread(target=health.serve_forever, daemon=True)
        health_thread.start()
        target = f"http://127.0.0.1:{health.server_address[1]}"
        try:
            with tempfile.TemporaryDirectory() as td:
                config_path = Path(td) / "config.json"
                with setup_server.SetupServer(config_path) as server:
                    page = urllib.request.urlopen(server.local_url).read().decode()
                    self.assertIn("Connect to your office server", page)
                    self.assertIn("192.168.1.20:8000", page)

                    # Invalid URL is rejected without saving anything.
                    bad = urllib.request.Request(
                        server.local_url + "save",
                        data=urllib.parse.urlencode({"server_url": "ftp://bad"}).encode(),
                        method="POST",
                    )
                    with self.assertRaises(urllib.error.HTTPError) as ctx:
                        urllib.request.urlopen(bad)
                    self.assertEqual(ctx.exception.code, 400)
                    self.assertFalse(config_path.exists())

                    # Unreachable server: address is saved, retry page shown.
                    unreachable = urllib.request.Request(
                        server.local_url + "save",
                        data=urllib.parse.urlencode(
                            {"server_url": "http://127.0.0.1:1"}
                        ).encode(),
                        method="POST",
                    )
                    body = urllib.request.urlopen(unreachable).read().decode()
                    self.assertIn("Server address saved", body)
                    self.assertEqual(
                        desktop_config.get_client_server_url(config_path),
                        "http://127.0.0.1:1",
                    )
                    server.set_state("retry", "http://127.0.0.1:1")
                    retry_page = urllib.request.urlopen(server.local_url).read().decode()
                    self.assertIn("Waiting for the office server", retry_page)
                    self.assertIn("Change server address", retry_page)

                    # Healthy server redirects to the app.
                    class NoRedirect(urllib.request.HTTPRedirectHandler):
                        def redirect_request(self, *args, **kwargs):
                            return None

                    healthy = urllib.request.Request(
                        server.local_url + "save",
                        data=urllib.parse.urlencode({"server_url": target}).encode(),
                        method="POST",
                    )
                    opener = urllib.request.build_opener(NoRedirect)
                    with self.assertRaises(urllib.error.HTTPError) as redirect:
                        opener.open(healthy)
                    app_url = desktop_config.client_app_url(
                        target, server.local_url + "setup"
                    )
                    self.assertEqual(redirect.exception.code, 302)
                    self.assertEqual(redirect.exception.headers["Location"], app_url)
                    self.assertEqual(
                        desktop_config.get_client_server_url(config_path), target
                    )
                    # /check also redirects once the server is healthy.
                    with self.assertRaises(urllib.error.HTTPError) as check:
                        opener.open(server.local_url + "check")
                    self.assertEqual(check.exception.code, 302)
                    self.assertEqual(check.exception.headers["Location"], app_url)
        finally:
            health.shutdown()
            health.server_close()

    def test_change_server_bridge_returns_to_setup(self):
        with tempfile.TemporaryDirectory() as td:
            config_path = Path(td) / "config.json"
            desktop_config.save_client_config("http://127.0.0.1:1", config_path)
            shell = desktop_client.ClientShell(config_path)
            shell.setup_server.start()
            try:
                class FakeWindow:
                    def __init__(self):
                        self.loaded: list[str] = []

                    def load_url(self, url: str):
                        self.loaded.append(url)

                window = FakeWindow()
                shell._window = window
                self.assertTrue(desktop_client.ClientApi(shell).change_server())
                self.assertEqual(shell.setup_server.get_mode(), "setup")
                self.assertEqual(
                    window.loaded, [shell.setup_server.local_url + "setup"]
                )
                page = urllib.request.urlopen(
                    shell.setup_server.local_url + "setup"
                ).read().decode()
                self.assertIn("Connect to your office server", page)
                self.assertIn("http://127.0.0.1:1", page)
                self.assertIn("Cancel", page)
            finally:
                shell.setup_server.stop()

    def test_client_window_passes_js_api_to_create_window(self):
        class FakeWebview:
            settings: dict = {}

            def __init__(self):
                self.create_args = None
                self.create_kwargs: dict = {}
                self.start_kwargs: dict = {}

            def create_window(self, *args, **kwargs):
                self.create_args = args
                self.create_kwargs = kwargs
                return object()

            def start(self, **kwargs):
                self.start_kwargs = kwargs

        fake = FakeWebview()

        class FakeShell:
            _window = None
            _online = False

            def monitor(self, window):
                return None

            def stop(self):
                return None

        shell = FakeShell()
        with mock.patch.dict(sys.modules, {"webview": fake}):
            self.assertEqual(
                desktop_client._run_window(
                    shell, "online", "http://office-pc:8000/", False
                ),
                0,
            )
        self.assertIn("js_api", fake.create_kwargs)
        self.assertIsInstance(fake.create_kwargs["js_api"], desktop_client.ClientApi)
        self.assertNotIn("js_api", fake.start_kwargs)
        self.assertTrue(fake.settings.get("ALLOW_DOWNLOADS"))

    def test_client_configure_cli(self):
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            env = clean_env(PYTHONPATH=str(ROOT))
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "desktop.client_app",
                    "--config",
                    str(cfg_path),
                    "--configure",
                    "--server-url",
                    "office-pc:8000",
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                json.loads(cfg_path.read_text())["server_url"],
                "http://office-pc:8000",
            )
            bad = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "desktop.client_app",
                    "--config",
                    str(cfg_path),
                    "--configure",
                    "--server-url",
                    "ftp://nope",
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(bad.returncode, 2)
            self.assertTrue(bad.stderr.strip())


class ServerLauncherTests(unittest.TestCase):
    def test_interactive_relaunch_opens_dashboard(self):
        class HealthHandler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):  # noqa: A002
                return

            def do_GET(self):  # noqa: N802
                if self.path == "/health":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"status":"ok"}')
                else:
                    self.send_response(404)
                    self.end_headers()

        health = ThreadingHTTPServer(("127.0.0.1", 0), HealthHandler)
        thread = threading.Thread(target=health.serve_forever, daemon=True)
        thread.start()
        port = health.server_address[1]
        try:
            with tempfile.TemporaryDirectory() as td:
                config_path = Path(td) / "config.json"
                config_path.write_text(
                    json.dumps({"port": port, "jwt_secret": "x" * 64}),
                    encoding="utf-8",
                )
                with mock.patch.object(
                    server_app, "_is_interactive_windows_session", return_value=True
                ), mock.patch.object(
                    server_app.webbrowser, "open", return_value=True
                ) as open_browser:
                    self.assertEqual(server_app.run_server(config_path), 0)
                open_browser.assert_called_once_with(f"http://localhost:{port}/")
        finally:
            health.shutdown()
            health.server_close()

    def test_interactive_launch_starts_scheduled_task(self):
        with tempfile.TemporaryDirectory() as td:
            config_path = Path(td) / "config.json"
            config_path.write_text(
                json.dumps({"port": 8123, "jwt_secret": "x" * 64}),
                encoding="utf-8",
            )
            with mock.patch.object(
                server_app, "_is_interactive_windows_session", return_value=True
            ), mock.patch.object(
                server_app, "_server_is_healthy", return_value=False
            ), mock.patch.object(
                server_app, "_start_scheduled_task", return_value=True
            ) as start_task, mock.patch.object(
                server_app, "_wait_for_health", return_value=True
            ), mock.patch.object(
                server_app, "_open_dashboard"
            ) as open_dashboard:
                self.assertEqual(server_app.run_server(config_path), 0)
            start_task.assert_called_once()
            open_dashboard.assert_called_once_with(8123)

    def test_interactive_launch_elevates_when_data_dir_is_read_only(self):
        with tempfile.TemporaryDirectory() as td:
            config_path = Path(td) / "config.json"
            config_path.write_text(
                json.dumps({"port": 8123, "jwt_secret": "x" * 64}),
                encoding="utf-8",
            )
            with mock.patch.object(
                server_app, "_is_interactive_windows_session", return_value=True
            ), mock.patch.object(
                server_app, "_server_is_healthy", return_value=False
            ), mock.patch.object(
                server_app, "_start_scheduled_task", return_value=False
            ), mock.patch.object(
                server_app, "is_windows", return_value=True
            ), mock.patch.object(
                server_app, "_can_run_server", return_value=False
            ), mock.patch.object(
                server_app, "_is_admin", return_value=False
            ), mock.patch.object(
                server_app, "_relaunch_elevated", return_value=True
            ) as relaunch:
                self.assertEqual(server_app.run_server(config_path), 0)
            relaunch.assert_called_once_with(config_path)

            with mock.patch.object(
                server_app, "_is_interactive_windows_session", return_value=True
            ), mock.patch.object(
                server_app, "_server_is_healthy", return_value=False
            ), mock.patch.object(
                server_app, "_start_scheduled_task", return_value=False
            ), mock.patch.object(
                server_app, "is_windows", return_value=True
            ), mock.patch.object(
                server_app, "_can_run_server", return_value=False
            ), mock.patch.object(
                server_app, "_is_admin", return_value=False
            ), mock.patch.object(
                server_app, "_relaunch_elevated", return_value=False
            ):
                with self.assertRaises(RuntimeError) as ctx:
                    server_app.run_server(config_path)
            self.assertIn("Administrator permission", str(ctx.exception))

    def test_readonly_database_file_is_detected_and_repaired(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            config_path = root / "server" / "config.json"
            data_dir = config_path.parent / "data"
            data_dir.mkdir(parents=True)
            database_path = data_dir / "siri_samadhi.db"
            database_path.write_bytes(b"sqlite")
            config = {
                "port": 8123,
                "jwt_secret": "x" * 64,
                "database_url": f"sqlite:///{database_path.as_posix()}",
            }
            database_path.chmod(stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)
            try:
                if os.access(database_path, os.W_OK):
                    self.skipTest("current user can write read-only files")
                self.assertFalse(
                    server_app._can_run_server(config_path, config, False)
                )
                data_dir_path, paths = server_app._server_data_paths(
                    config_path, config
                )
                self.assertEqual(data_dir_path, data_dir)
                self.assertIn(database_path, paths)
                self.assertIn(
                    Path(str(database_path) + "-wal"), paths
                )
                self.assertTrue(
                    server_app._repair_server_permissions(
                        config_path, config, False
                    )
                )
                self.assertTrue(server_app._file_writable(database_path))
                self.assertTrue(
                    server_app._can_run_server(config_path, config, False)
                )
            finally:
                try:
                    database_path.chmod(stat.S_IWRITE | stat.S_IREAD)
                except OSError:
                    pass

    def test_windows_permission_repair_grants_system_and_administrators(self):
        with tempfile.TemporaryDirectory() as td:
            config_path = Path(td) / "config.json"
            (Path(td) / "data").mkdir()
            config = {"port": 8123, "jwt_secret": "x" * 64}
            calls: list[list[str]] = []

            def fake_run(args, **kwargs):
                calls.append(list(args))

                class Result:
                    returncode = 0

                return Result()

            with mock.patch.object(
                server_app, "is_windows", return_value=True
            ), mock.patch.object(
                server_app.subprocess, "run", side_effect=fake_run
            ), mock.patch.object(
                server_app, "_can_run_server", side_effect=[False, True]
            ):
                self.assertTrue(
                    server_app._repair_server_permissions(
                        config_path, config, False
                    )
                )
            self.assertEqual(len(calls), 4)
            for args in calls:
                self.assertEqual(args[0], "icacls.exe")
                self.assertTrue(
                    any("(OI)(CI)F" in arg for arg in args), args
                )
                self.assertIn("/T", args)
            sids = {args[3] for args in calls}
            self.assertEqual(
                sids, {"*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F"}
            )

    def test_configure_launch_and_fresh_default_admin(self):
        with tempfile.TemporaryDirectory(prefix="siri-launcher-") as td:
            root = Path(td)
            config_path = root / "server" / "config.json"
            port = free_port()
            env = clean_env(PYTHONPATH=str(ROOT))
            params_path = root / "params.json"
            # Simulate the UTF-8 BOM written by the Windows installer.
            params_path.write_text(
                "\ufeff"
                + json.dumps(
                    {
                        "role": "office",
                        "port": port,
                        "admin_email": "admin@example.com",
                        "admin_password": "password123",
                    }
                ),
                encoding="utf-8",
            )
            configure = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "desktop.server_app",
                    "--configure",
                    "--config",
                    str(config_path),
                    "--params-file",
                    str(params_path),
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=90,
            )
            self.assertEqual(configure.returncode, 0, configure.stderr)
            self.assertFalse(params_path.exists())
            saved = json.loads(config_path.read_text())
            self.assertEqual(saved["role"], "office")
            self.assertEqual(saved["port"], port)
            self.assertGreaterEqual(len(saved["jwt_secret"]), 32)
            data_dir = config_path.parent / "data"
            database_file = data_dir / "siri_samadhi.db"
            self.assertTrue(database_file.is_file())
            self.assertTrue((data_dir / "backups").is_dir())
            # Simulate a database that lost write permission after install;
            # the launcher must repair it before serving writes.
            database_file.chmod(stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)

            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "desktop.server_app",
                    "--config",
                    str(config_path),
                ],
                cwd=ROOT,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                base = f"http://127.0.0.1:{port}"
                wait_until(
                    lambda: _health_ok(base + "/health"),
                    timeout=30,
                    message="server launcher health",
                )
                api = ApiClient(base)
                api.login("admin@example.com", "password123")
                status = api.status()
                self.assertEqual(status["mode"], "standalone")
                self.assertEqual(status["version"], "1.1.0")
                created = api.create_student(
                    "Readonly Repair Test", "2012-05-10", "2026-01-10"
                )
                self.assertTrue(
                    created["admission_number"].startswith("2026")
                )
                # Packaged server serves the built frontend on the same origin.
                root_status, root_body, root_headers = api.request(
                    "GET", "/", raw=True
                )
                if root_status == 200:
                    self.assertIn(b"<div id=\"root\">", root_body)
                    csp = next(
                        (
                            value
                            for key, value in root_headers.items()
                            if key.lower() == "content-security-policy"
                        ),
                        "",
                    )
                    self.assertIn("default-src", csp)
                log_text = (data_dir / "logs" / "server.log").read_text()
                self.assertNotIn(saved["jwt_secret"], log_text)
                self.assertIn("Starting Siri Samadhi server", log_text)
                # A second launch exits instead of fighting for the port.
                second = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "desktop.server_app",
                        "--config",
                        str(config_path),
                    ],
                    cwd=ROOT,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                self.assertIn(second.returncode, (0, 1))
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)

            # Fresh manual run without --configure creates a default admin and
            # writes initial-login.txt rather than leaving the server unusable.
            fresh_root = root / "fresh"
            fresh_config = fresh_root / "config.json"
            fresh_port = free_port()
            fresh_env = clean_env(PYTHONPATH=str(ROOT))
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "desktop.server_app",
                    "--config",
                    str(fresh_config),
                ],
                cwd=ROOT,
                env=fresh_env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                base = f"http://127.0.0.1:{fresh_port}"
                # The default port is 8000; configure a random port by writing
                # config first is not possible here, so this check uses port 8000
                # only when free. Skip the HTTP portion otherwise.
                startup_file = fresh_root / "data" / "initial-login.txt"
                if fresh_port == 8000:
                    wait_until(
                        lambda: _health_ok(base + "/health"),
                        timeout=30,
                        message="fresh server health",
                    )
                    text = startup_file.read_text()
                    match = re.search(r"Email:\s+(\S+)", text)
                    password = re.search(r"Password:\s+(\S+)", text).group(1)
                    self.assertEqual(match.group(1), "admin@school.local")
                    api = ApiClient(base)
                    api.login("admin@school.local", password)
                    self.assertEqual(api.status()["mode"], "standalone")
                else:
                    wait_until(startup_file.is_file, timeout=30, message="initial login file")
                    self.assertIn("admin@school.local", startup_file.read_text())
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)


class ServerReconfigureTests(unittest.TestCase):
    def test_reconfigure_preserves_secret_admin_and_data(self):
        """Simulates installing a newer server over an existing installation."""
        with tempfile.TemporaryDirectory(prefix="siri-upgrade-") as td:
            root = Path(td)
            config_path = root / "server" / "config.json"
            port = free_port()
            env = clean_env(PYTHONPATH=str(ROOT))
            base = f"http://127.0.0.1:{port}"

            configure = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "desktop.server_app",
                    "--configure",
                    "--config",
                    str(config_path),
                    "--role",
                    "office",
                    "--port",
                    str(port),
                    "--admin-email",
                    "admin@example.com",
                    "--admin-password",
                    "password123",
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=90,
            )
            self.assertEqual(configure.returncode, 0, configure.stderr)
            first = json.loads(config_path.read_text())
            secret = first["jwt_secret"]

            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "desktop.server_app",
                    "--config",
                    str(config_path),
                ],
                cwd=ROOT,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                wait_until(lambda: _health_ok(base + "/health"), timeout=30)
                api = ApiClient(base)
                api.login("admin@example.com", "password123")
                student = api.create_student(
                    "Upgrade Survivor", "2012-06-06", "2026-01-10"
                )
                self.assertTrue(student["admission_number"].startswith("2026"))
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)

            # Re-run configure like a newer installer would: existing data,
            # JWT secret and administrator must be preserved even though the
            # installer supplies the admin fields again.
            reconfigure = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "desktop.server_app",
                    "--configure",
                    "--config",
                    str(config_path),
                    "--role",
                    "office",
                    "--port",
                    str(port),
                    "--lease-size",
                    "250",
                    "--admin-email",
                    "admin@example.com",
                    "--admin-password",
                    "different-password-456",
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=90,
            )
            self.assertEqual(reconfigure.returncode, 0, reconfigure.stderr)
            second = json.loads(config_path.read_text())
            self.assertEqual(second["jwt_secret"], secret)
            self.assertEqual(second["sync"]["lease_size"], 250)

            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "desktop.server_app",
                    "--config",
                    str(config_path),
                ],
                cwd=ROOT,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                wait_until(lambda: _health_ok(base + "/health"), timeout=30)
                api = ApiClient(base)
                # Original password still works; existing account untouched.
                api.login("admin@example.com", "password123")
                found = api.find_student("Upgrade Survivor")
                self.assertIsNotNone(found)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)


def _health_ok(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=1) as response:
            return response.status == 200
    except Exception:
        return False


if __name__ == "__main__":
    unittest.main()
