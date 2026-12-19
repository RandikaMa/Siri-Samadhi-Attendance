"""Shared configuration, paths and helpers for the desktop launchers."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse


APP_NAME = "SiriSamadhi"
APP_TITLE = "Siri Samadhi Dhamma School"
APP_VERSION = "1.1.0"

_REPO_ROOT = Path(__file__).resolve().parent.parent


def is_windows() -> bool:
    return os.name == "nt"


def _env_dir(name: str, fallback: Path) -> Path:
    value = os.environ.get(name)
    return Path(value).expanduser() if value else fallback


def local_app_data_dir() -> Path:
    if is_windows():
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_NAME
    return _env_dir("XDG_CONFIG_HOME", Path.home() / ".config") / APP_NAME


def program_data_dir() -> Path:
    if is_windows():
        base = os.environ.get("PROGRAMDATA") or r"C:\ProgramData"
        return Path(base) / APP_NAME
    return _env_dir(
        "XDG_DATA_HOME", Path.home() / ".local" / "share"
    ) / APP_NAME


def client_config_path() -> Path:
    override = os.environ.get("SIRI_CLIENT_CONFIG_PATH")
    if override:
        return Path(override).expanduser()
    return local_app_data_dir() / "config.json"


def server_config_path() -> Path:
    override = os.environ.get("SIRI_SERVER_CONFIG_PATH")
    if override:
        return Path(override).expanduser()
    return program_data_dir() / "server" / "config.json"


def client_storage_dir() -> Path:
    return local_app_data_dir() / "webview"


def app_resource_dir() -> Path:
    """Directory holding bundled resources (PyInstaller _MEIPASS or repo)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return _REPO_ROOT


def find_resource(*relative_candidates: str) -> Path | None:
    roots = [app_resource_dir(), _REPO_ROOT]
    for root in roots:
        for candidate in relative_candidates:
            path = root / candidate
            if path.exists():
                return path
    return None


def read_json(path: Path) -> dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    """Write JSON safely (never leave a half-written config behind)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(temp_name, 0o600)
        except OSError:
            pass
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def normalize_server_url(value: str) -> str:
    """Return a clean origin (no trailing slash, no path) or raise ValueError."""
    raw = (value or "").strip()
    if not raw:
        raise ValueError("Enter the office server address.")
    if "://" not in raw:
        raw = f"http://{raw}"
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("The address must start with http:// or https://.")
    if not parsed.hostname:
        raise ValueError("Enter a valid server address (for example http://192.168.1.20:8000).")
    if parsed.query or parsed.fragment:
        raise ValueError("The server address must not include a query or fragment.")
    if parsed.path not in {"", "/"}:
        raise ValueError("Enter only the server address, without a page path.")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("The port number is not valid.") from exc
    host = parsed.hostname
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    netloc = host if port is None else f"{host}:{port}"
    return f"{parsed.scheme}://{netloc}"


def load_client_config(path: Path | None = None) -> dict[str, Any]:
    return read_json(path or client_config_path())


def save_client_config(server_url: str, path: Path | None = None) -> dict[str, Any]:
    normalized = normalize_server_url(server_url)
    data = {"server_url": normalized}
    write_json_atomic(path or client_config_path(), data)
    return data


def get_client_server_url(config_path: Path | None = None) -> str | None:
    data = load_client_config(config_path)
    value = data.get("server_url")
    if not isinstance(value, str):
        return None
    try:
        return normalize_server_url(value)
    except ValueError:
        return None


def client_app_url(server_url: str, setup_url: str | None = None) -> str:
    """Return the app entry URL with a cache-busting version marker.

    WebView2 keeps a persistent profile between launches and can otherwise
    reuse an old cached SPA shell after the office server is upgraded. The
    ``desktop=1`` marker lets the web UI show the native "Change server"
    action only inside the desktop client. When ``setup_url`` is supplied the
    UI can navigate straight to the local setup page without depending on the
    WebView JavaScript bridge.
    """
    url = f"{normalize_server_url(server_url)}/?v={APP_VERSION}&desktop=1"
    if setup_url:
        url += f"&setup={quote(setup_url, safe='')}"
    return url
