"""Native desktop client shell.

The office desktop app is a thin native window (pywebview/WebView2) that
loads the web interface from the local office server. It has no console, no
manual startup steps and shows a friendly setup/retry page inside the same
window when the server address is missing or the server is unreachable.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from desktop.config import (
    APP_TITLE,
    APP_VERSION,
    client_app_url,
    client_config_path,
    client_storage_dir,
    get_client_server_url,
    is_windows,
    local_app_data_dir,
    normalize_server_url,
    save_client_config,
)
from desktop.setup_server import SetupServer, probe_server_health


logger = logging.getLogger("siri.client")


class SingleInstance:
    """Prevent two copies of the desktop client opening on one Windows session."""

    def __init__(self, name: str = r"Local\SiriSamadhiDesktopClient"):
        self.name = name
        self._handle = None
        self._kernel32 = None

    def acquire(self) -> bool:
        if not is_windows():
            return True
        try:
            import ctypes

            self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            self._kernel32.CreateMutexW.restype = ctypes.c_void_p
            handle = self._kernel32.CreateMutexW(None, False, self.name)
            if not handle:
                return True
            if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
                self._kernel32.CloseHandle(handle)
                return False
            self._handle = handle
            return True
        except Exception:
            logger.exception("Single-instance check failed; continuing")
            return True

    def release(self) -> None:
        if self._kernel32 is not None and self._handle:
            try:
                self._kernel32.CloseHandle(self._handle)
            except Exception:
                pass
        self._handle = None


def _configure_logging() -> None:
    log_dir = local_app_data_dir() / "logs"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(
            filename=str(log_dir / "client.log"),
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )
    except OSError:
        logging.basicConfig(level=logging.INFO)


def _url_on_server(current_url: str, server_url: str) -> bool:
    """True when current_url already points at the office server origin."""
    try:
        current = urlparse(current_url)
        server = urlparse(normalize_server_url(server_url))
    except (TypeError, ValueError):
        return False
    return (current.scheme, current.netloc) == (server.scheme, server.netloc)


class ClientShell:
    """Coordinates the setup/retry page and the remote office server."""

    def __init__(self, config_path: Path | None = None):
        self.config_path = config_path or client_config_path()
        self.setup_server = SetupServer(self.config_path)
        self._online = False
        self._window = None
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def setup_page_url(self) -> str:
        """Local setup page URL that always opens the address form."""
        return f"{self.setup_server.local_url}setup"

    def _client_app_url(self, server_url: str) -> str:
        return client_app_url(server_url, self.setup_page_url())

    def begin_server_change(self) -> bool:
        """Switch the native window to the local office-server setup page."""
        server_url = get_client_server_url(self.config_path) or ""
        with self._lock:
            self._online = False
        self.setup_server.set_state("setup", server_url)
        window = self._window
        if window is None:
            return False
        try:
            window.load_url(self.setup_page_url())
            return True
        except Exception:
            logger.exception("Could not open the office server setup page")
            return False

    def initial_state(self) -> tuple[str, str | None]:
        """Return ("online"|"retry"|"setup", server_url)."""
        server_url = get_client_server_url(self.config_path)
        if not server_url:
            self.setup_server.set_state("setup", "", "")
            return "setup", None
        if probe_server_health(server_url):
            self.setup_server.set_state("retry", server_url)
            return "online", server_url
        self.setup_server.set_state("retry", server_url, "Waiting for the office server to start.")
        return "retry", server_url

    def start(self) -> tuple[str, str]:
        self.setup_server.start()
        mode, server_url = self.initial_state()
        self._apply_mode(mode, server_url, window=None)
        target = (
            self._client_app_url(server_url)
            if mode == "online" and server_url
            else self.setup_server.local_url
        )
        return mode, target

    def _apply_mode(
        self,
        mode: str,
        server_url: str | None,
        *,
        window,
    ) -> None:
        with self._lock:
            was_online = self._online
            self._online = mode == "online"
            server_url = server_url or get_client_server_url(self.config_path) or ""
            if mode == "online":
                self.setup_server.set_state("retry", server_url)
            elif mode == "setup":
                self.setup_server.set_state("setup", server_url)
            else:
                self.setup_server.set_state("retry", server_url)
        if window is not None and mode == "online" and not was_online and server_url:
            try:
                current_url = window.get_current_url() or ""
            except Exception:
                current_url = ""
            if not _url_on_server(current_url, server_url):
                try:
                    window.load_url(self._client_app_url(server_url))
                except Exception:
                    logger.exception("Could not load office server URL")

    def monitor(self, window) -> None:
        """Watch connectivity and switch between the app and retry page."""
        local_url = self.setup_server.local_url
        while not self._stop.wait(4.0):
            try:
                with self._lock:
                    currently_online = self._online
                if self.setup_server.get_mode() == "setup":
                    # The user is choosing a new server address; do not
                    # interrupt the form with automatic navigation.
                    with self._lock:
                        self._online = False
                    continue
                server_url = get_client_server_url(self.config_path)
                if not server_url:
                    # The user is on the setup page; wait for it to save.
                    if currently_online:
                        with self._lock:
                            self._online = False
                        self.setup_server.set_state("setup", "")
                        window.load_url(local_url)
                    continue
                healthy = probe_server_health(server_url)
                if healthy and not currently_online:
                    self._apply_mode("online", server_url, window=window)
                elif not healthy and currently_online:
                    self._apply_mode("retry", server_url, window=window)
                    try:
                        window.load_url(local_url)
                    except Exception:
                        logger.exception("Could not load retry page")
            except Exception:
                logger.exception("Connectivity monitor error")

    def stop(self) -> None:
        self._stop.set()
        self.setup_server.stop()


class ClientApi:
    """Small JS bridge exposed to the web UI inside the desktop client."""

    def __init__(self, shell: ClientShell):
        self._shell = shell

    def change_server(self) -> bool:
        return self._shell.begin_server_change()


def _run_window(shell: ClientShell, mode: str, target_url: str, debug: bool) -> int:
    try:
        import webview
    except Exception as exc:
        logger.error("pywebview is not available: %s", exc)
        print(
            f"This desktop client requires pywebview and WebView2 ({exc}). "
            "Install the packaged Windows client or install pywebview.",
            file=sys.stderr,
        )
        shell.stop()
        return 1

    # pywebview blocks file downloads unless this setting is enabled. Without
    # it CSV templates and database backups cannot be saved from the desktop
    # client window even though the server responds correctly.
    if hasattr(webview, "settings"):
        webview.settings["ALLOW_DOWNLOADS"] = True

    window = webview.create_window(
        APP_TITLE,
        target_url,
        js_api=ClientApi(shell),
        width=1280,
        height=820,
        min_size=(960, 640),
        background_color="#0a1a2b",
    )
    shell._window = window
    shell._online = mode == "online"

    start_kwargs: dict = {
        "private_mode": False,
        "storage_path": str(client_storage_dir()),
        "func": shell.monitor,
        "args": (window,),
    }
    if is_windows():
        start_kwargs["gui"] = "edgechromium"
    if debug:
        start_kwargs["debug"] = True
    try:
        webview.start(**start_kwargs)
    finally:
        shell.stop()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Siri Samadhi desktop client")
    parser.add_argument("--version", action="version", version=APP_VERSION)
    parser.add_argument(
        "--configure",
        action="store_true",
        help="Save the office server address and exit (used by the installer)",
    )
    parser.add_argument("--server-url", help="Office server URL for --configure")
    parser.add_argument("--config", help="Override the client config file path")
    parser.add_argument("--reset", action="store_true", help="Clear the saved server address")
    args = parser.parse_args(argv)

    config_path = Path(args.config).expanduser() if args.config else client_config_path()

    if args.reset:
        try:
            config_path.unlink(missing_ok=True)
        except OSError as exc:
            print(f"Could not reset configuration: {exc}", file=sys.stderr)
            return 1
        return 0

    if args.configure:
        try:
            save_client_config(args.server_url or "", config_path)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        except OSError as exc:
            print(f"Could not save configuration: {exc}", file=sys.stderr)
            return 1
        return 0

    _configure_logging()
    instance = SingleInstance()
    if not instance.acquire():
        logger.info("Another client window is already open; exiting")
        return 0

    shell = ClientShell(config_path)
    try:
        mode, target_url = shell.start()
        return _run_window(
            shell,
            mode,
            target_url,
            debug=bool(os.environ.get("SIRI_WEBVIEW_DEBUG")),
        )
    finally:
        instance.release()


if __name__ == "__main__":
    raise SystemExit(main())
