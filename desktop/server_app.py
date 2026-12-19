"""Office/central server launcher for packaged Windows installations.

Run without arguments to start the server using ``config.json``. The installer
calls ``--configure`` once to write the configuration, initialise the local
SQLite database and create the first administrator account. No console window
is shown in the packaged build; logs go to ``<data_dir>/logs/server.log``.
"""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import os
import secrets
import json
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from desktop.config import (
    APP_TITLE,
    APP_VERSION,
    app_resource_dir,
    is_windows,
    read_json,
    server_config_path,
    write_json_atomic,
)


logger = logging.getLogger("siri.server")


def _ensure_backend_path() -> Path | None:
    source_backend = Path(__file__).resolve().parent.parent / "backend"
    if (source_backend / "main.py").is_file():
        if str(source_backend) not in sys.path:
            sys.path.insert(0, str(source_backend))
        return source_backend
    return None


def default_config() -> dict[str, Any]:
    return {
        "role": "office",
        "host": "0.0.0.0",
        "port": 8000,
        "database_url": "",
        "frontend_dist": "",
        "jwt_secret": "",
        "sync": {
            "enabled": False,
            "central_url": "",
            "site_id": "",
            "site_token": "",
            "interval_seconds": 60,
            "timeout_seconds": 20,
            "lease_size": 100,
            "tls_verify": True,
            "allow_insecure_http": False,
            "ca_file": "",
        },
        "backup": {
            "enabled": True,
            "interval_hours": 24,
            "retention": 30,
        },
    }


def _merge_defaults(defaults: dict[str, Any], existing: dict[str, Any]) -> dict[str, Any]:
    merged = dict(defaults)
    for key, value in existing.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            nested = dict(merged[key])
            nested.update(value)
            merged[key] = nested
        else:
            merged[key] = value
    return merged


def load_server_config(config_path: Path) -> dict[str, Any]:
    return _merge_defaults(default_config(), read_json(config_path))


def resolve_data_dir(config: dict[str, Any], config_path: Path) -> Path:
    configured = config.get("data_dir")
    if isinstance(configured, str) and configured.strip():
        return Path(configured).expanduser()
    return config_path.parent / "data"


def _find_frontend_dist(config: dict[str, Any]) -> Path | None:
    candidates: list[Path] = []
    configured = config.get("frontend_dist")
    if isinstance(configured, str) and configured.strip():
        candidates.append(Path(configured).expanduser())
    # Bundled with the PyInstaller server executable.
    candidates.append(app_resource_dir() / "frontend_dist")
    candidates.append(app_resource_dir() / "frontend" / "dist")
    # Running from the repository on any OS.
    candidates.append(Path(__file__).resolve().parent.parent / "frontend" / "dist")
    for candidate in candidates:
        if (candidate / "index.html").is_file():
            return candidate
    return None


def apply_config_to_env(config: dict[str, Any], config_path: Path) -> dict[str, str]:
    """Translate server config into backend environment variables."""
    if not config.get("jwt_secret"):
        config["jwt_secret"] = secrets.token_urlsafe(64)
    data_dir = resolve_data_dir(config, config_path)
    data_dir.mkdir(parents=True, exist_ok=True)
    backup_dir = data_dir / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)

    database_url = config.get("database_url") or ""
    if not str(database_url).strip():
        db_path = (data_dir / "siri_samadhi.db").resolve()
        database_url = f"sqlite:///{db_path.as_posix()}"
    env: dict[str, str] = {
        "DATABASE_URL": str(database_url),
        "JWT_SECRET": str(config["jwt_secret"]),
        "JWT_ALGORITHM": "HS256",
        "ACCESS_TOKEN_EXPIRE_MINUTES": "480",
        "ALLOW_REGISTRATION": "false",
        "COOKIE_SECURE": "false",
        "ENABLE_API_DOCS": "false",
        "APP_ROLE": "central" if config.get("role") == "central" else "office",
        "BACKUP_ENABLED": "true" if config["backup"].get("enabled", True) else "false",
        "BACKUP_DIR": str(backup_dir),
        "BACKUP_INTERVAL_HOURS": str(config["backup"].get("interval_hours", 24)),
        "BACKUP_RETENTION": str(config["backup"].get("retention", 30)),
    }

    frontend = _find_frontend_dist(config)
    if frontend is not None:
        env["FRONTEND_DIST"] = str(frontend)

    sync = config.get("sync", {})
    if config.get("role") == "office":
        env["SYNC_ENABLED"] = "true" if sync.get("enabled") else "false"
        env["SYNC_SITE_ID"] = str(sync.get("site_id") or "")
        env["SYNC_SITE_TOKEN"] = str(sync.get("site_token") or "")
        env["SYNC_CENTRAL_URL"] = str(sync.get("central_url") or "")
        env["SYNC_INTERVAL_SECONDS"] = str(sync.get("interval_seconds", 60))
        env["SYNC_TIMEOUT_SECONDS"] = str(sync.get("timeout_seconds", 20))
        env["ADMISSION_LEASE_SIZE"] = str(sync.get("lease_size", 100))
        env["SYNC_TLS_VERIFY"] = "true" if sync.get("tls_verify", True) else "false"
        env["SYNC_ALLOW_INSECURE_HTTP"] = (
            "true" if sync.get("allow_insecure_http", False) else "false"
        )
        if sync.get("ca_file"):
            env["SYNC_CA_FILE"] = str(sync["ca_file"])
    else:
        env["SYNC_ENABLED"] = "false"

    for key, value in env.items():
        os.environ[key] = value
    config["data_dir"] = str(data_dir)
    return env


def _write_initial_login(data_dir: Path, email: str, password: str, port: int) -> Path:
    path = data_dir / "initial-login.txt"
    hostname = socket.gethostname()
    lines = [
        "Siri Samadhi Dhamma School - Student Management System",
        "",
        "Initial administrator account (keep this file private):",
        f"  Email:    {email}",
        f"  Password: {password}",
        "",
        "Open the desktop app and sign in with these details.",
        f"On other office computers use: http://{hostname}:{port}",
        "",
        "After signing in, change this password and remove this file.",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return path


def ensure_database_and_admin(
    config: dict[str, Any],
    config_path: Path,
    *,
    admin_email: str | None = None,
    admin_password: str | None = None,
) -> None:
    """Initialise the local database and guarantee a first admin login."""
    _ensure_backend_path()
    from sqlalchemy import func, select

    from database import engine, init_database, sessionLocal
    from models import User
    from provisioning import ProvisioningError, create_user_account

    if engine.dialect.name == "sqlite":
        init_database()

    data_dir = resolve_data_dir(config, config_path)
    db = sessionLocal()
    try:
        user_count = int(db.scalar(select(func.count()).select_from(User)) or 0)
        if admin_email and admin_password:
            from sqlalchemy import select as sa_select

            existing = db.scalar(sa_select(User).where(User.email == admin_email.strip().lower()))
            if existing is not None:
                logger.info("Administrator account %s already exists; keeping it.", admin_email)
                return
            try:
                user = create_user_account(db, admin_email, admin_password, role="admin")
                logger.info("Administrator account created: %s", user.email)
            except ProvisioningError as exc:
                raise RuntimeError(f"Could not create administrator: {exc}") from exc
        elif user_count == 0:
            # First run without installer-supplied credentials: generate a
            # strong password and write it to a private file in the data dir.
            email = "admin@school.local"
            password = secrets.token_urlsafe(12)
            create_user_account(db, email, password, role="admin")
            path = _write_initial_login(
                data_dir, email, password, int(config.get("port", 8000))
            )
            logger.warning(
                "No account existed yet; created initial admin and wrote %s", path
            )
    finally:
        db.close()


class SingleInstance:
    def __init__(self, name: str = r"Global\SiriSamadhiServer"):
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
            self._handle = handle
            if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
                self._kernel32.CloseHandle(handle)
                self._handle = None
                return False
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


def _configure_logging(data_dir: Path) -> None:
    log_dir = data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        logging.handlers.RotatingFileHandler(
            log_dir / "server.log",
            maxBytes=5 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
    ]
    if sys.stderr is not None and not getattr(sys, "frozen", False):
        handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )
    # Keep uvicorn/fastapi logs in the same file.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access", "attendance"):
        logging.getLogger(name).handlers = []
        logging.getLogger(name).propagate = True


def _validate_port(value: int) -> int:
    if value < 1 or value > 65535:
        raise ValueError("Port must be between 1 and 65535.")
    return value


def _normalize_central_url(value: str) -> str:
    raw = value.strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Central URL must be a valid http:// or https:// address.")
    hostname = parsed.hostname.lower()
    if parsed.scheme == "http" and hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError(
            "The central server must use HTTPS (except on localhost for testing)."
        )
    return raw.rstrip("/")


def configure(args, config_path: Path) -> int:
    existing = read_json(config_path)
    config = _merge_defaults(default_config(), existing)

    if args.role:
        config["role"] = args.role
    if args.host:
        config["host"] = args.host
    if args.port is not None:
        config["port"] = _validate_port(args.port)
    if args.data_dir:
        config["data_dir"] = str(Path(args.data_dir).expanduser())
    if args.database_url is not None:
        config["database_url"] = args.database_url
    if args.frontend_dist:
        config["frontend_dist"] = str(Path(args.frontend_dist).expanduser())

    sync = config["sync"]
    if args.central_url is not None:
        sync["central_url"] = _normalize_central_url(args.central_url)
    if args.site_id is not None:
        sync["site_id"] = args.site_id.strip().lower()
    if args.site_token is not None:
        sync["site_token"] = args.site_token.strip()
    if args.lease_size is not None:
        if args.lease_size < 1:
            raise ValueError("Admission lease size must be at least 1.")
        sync["lease_size"] = args.lease_size
    if args.sync_enabled is not None:
        sync["enabled"] = bool(args.sync_enabled)
    if args.sync_interval is not None:
        if args.sync_interval < 5:
            raise ValueError("Sync interval must be at least 5 seconds.")
        sync["interval_seconds"] = args.sync_interval

    backup = config["backup"]
    if args.backup_interval_hours is not None:
        backup["interval_hours"] = max(1, args.backup_interval_hours)
    if args.backup_retention is not None:
        backup["retention"] = max(1, args.backup_retention)

    if not config.get("jwt_secret"):
        config["jwt_secret"] = secrets.token_urlsafe(64)

    if config["role"] == "office" and sync.get("enabled"):
        if not sync.get("central_url") or not sync.get("site_id") or not sync.get("site_token"):
            raise ValueError(
                "Enabling sync requires a central URL, site id and site token."
            )

    if args.admin_email and not args.admin_password:
        raise ValueError("An administrator password is required with the email.")
    if args.admin_password and len(args.admin_password) < 8:
        raise ValueError("The administrator password must be at least 8 characters.")

    _clear_readonly_server_files(config_path, config)
    if is_windows():
        # The installer runs elevated as an administrator, but the server
        # itself runs under the SYSTEM scheduled task. Make sure both SYSTEM
        # and administrators can write the config and data folders before
        # creating/opening the SQLite database.
        data_dir = resolve_data_dir(config, config_path)
        config_path.parent.mkdir(parents=True, exist_ok=True)
        data_dir.mkdir(parents=True, exist_ok=True)
        _grant_server_permissions([config_path.parent, data_dir])
    write_json_atomic(config_path, config)
    apply_config_to_env(config, config_path)
    ensure_database_and_admin(
        config,
        config_path,
        admin_email=args.admin_email,
        admin_password=args.admin_password,
    )
    # Persist any generated data_dir/secret updates without losing edits.
    write_json_atomic(config_path, config)
    return 0


def _is_interactive_windows_session() -> bool:
    """True when launched by a signed-in user rather than Task Scheduler/SYSTEM."""
    if not is_windows():
        return False
    try:
        import ctypes

        session_id = ctypes.c_ulong()
        kernel32 = ctypes.windll.kernel32
        if not kernel32.ProcessIdToSessionId(
            kernel32.GetCurrentProcessId(), ctypes.byref(session_id)
        ):
            return False
        return session_id.value != 0
    except Exception:
        # Fall back to the environment when the API is unavailable.
        return bool(os.environ.get("SESSIONNAME"))


def _show_message(title: str, text: str, *, error: bool = False) -> None:
    """Show a native Windows dialog for interactive launches only."""
    if not _is_interactive_windows_session():
        return
    try:
        import ctypes

        flags = 0x10 if error else 0x40  # MB_ICONERROR / MB_ICONINFORMATION
        ctypes.windll.user32.MessageBoxW(None, text, title, flags)
    except Exception:
        logger.exception("Could not show Windows message dialog")


def _server_health_url(port: int) -> str:
    return f"http://127.0.0.1:{port}/health"


def _server_is_healthy(port: int, timeout: float = 1.5) -> bool:
    try:
        with urllib.request.urlopen(_server_health_url(port), timeout=timeout) as response:
            return response.status == 200
    except Exception:
        return False


def _open_dashboard(port: int) -> None:
    url = f"http://localhost:{port}/"
    try:
        opened = webbrowser.open(url)
    except Exception:
        logger.exception("Could not open the default browser")
        opened = False
    if not opened:
        _show_message(
            APP_TITLE,
            "The server is running.\n\nOpen this address in your web browser:\n"
            f"{url}",
        )


def _open_dashboard_when_ready(port: int, stop: threading.Event, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while not stop.is_set() and time.monotonic() < deadline:
        if _server_is_healthy(port, timeout=1.0):
            _open_dashboard(port)
            return
        stop.wait(0.4)


def _wait_for_health(port: int, timeout: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _server_is_healthy(port, timeout=1.0):
            return True
        time.sleep(0.4)
    return False


def _is_admin() -> bool:
    """True when the current Windows process is elevated."""
    if not is_windows():
        return False
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _start_scheduled_task(task_name: str = "SiriSamadhiServer") -> bool:
    """Ask Windows Task Scheduler to start the installed server task.

    The scheduled task runs as SYSTEM, so it can always write to the
    installer-created ProgramData directory. A normal user opening the Start
    Menu shortcut should wake the task instead of trying to start the server
    in their own (possibly unprivileged) session.
    """
    if not is_windows():
        return False
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        result = subprocess.run(
            ["schtasks.exe", "/Run", "/TN", task_name],
            capture_output=True,
            timeout=15,
            creationflags=creationflags,
            check=False,
        )
        return result.returncode == 0
    except Exception:
        logger.exception("Could not start the scheduled server task")
        return False


def _relaunch_elevated(config_path: Path) -> bool:
    """Relaunch this server launcher via UAC when ProgramData is read-only."""
    if not is_windows():
        return False
    try:
        import ctypes

        if getattr(sys, "frozen", False):
            executable = sys.executable
            params = f'--config "{config_path}"'
            workdir = str(Path(sys.executable).resolve().parent)
        else:
            executable = sys.executable
            params = f'-m desktop.server_app --config "{config_path}"'
            workdir = str(Path(__file__).resolve().parent.parent)
        shell32 = ctypes.windll.shell32
        shell32.ShellExecuteW.restype = ctypes.c_void_p
        result = shell32.ShellExecuteW(
            None, "runas", executable, params, workdir, 1
        )
        return bool(result) and int(result) > 32
    except Exception:
        logger.exception("Could not relaunch server with administrator rights")
        return False


def _directory_writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        fd, probe = tempfile.mkstemp(prefix=".siri-write-test-", dir=str(path))
        os.close(fd)
        try:
            os.unlink(probe)
        except OSError:
            pass
        return True
    except OSError:
        return False


def _file_writable(path: Path) -> bool:
    if not path.exists():
        return True
    try:
        with path.open("r+b"):
            return True
    except OSError:
        return False


def _sqlite_database_file(
    config: dict[str, Any], config_path: Path
) -> Path | None:
    raw = str(config.get("database_url") or "").strip()
    if not raw:
        return resolve_data_dir(config, config_path) / "siri_samadhi.db"
    if not raw.lower().startswith("sqlite") or ":///" not in raw:
        return None
    path_part = raw.split(":///", 1)[1].split("?", 1)[0]
    if not path_part or path_part == ":memory:":
        return None
    return Path(unquote(path_part))


def _server_data_paths(
    config_path: Path, config: dict[str, Any]
) -> tuple[Path, list[Path]]:
    data_dir = resolve_data_dir(config, config_path)
    paths = [config_path, data_dir / "logs" / "server.log"]
    database_file = _sqlite_database_file(config, config_path)
    if database_file is not None:
        paths.extend(
            [
                database_file,
                Path(str(database_file) + "-wal"),
                Path(str(database_file) + "-shm"),
            ]
        )
    return data_dir, paths


def _make_path_writable(path: Path) -> None:
    try:
        if not path.exists():
            return
        if is_windows():
            # Clear the Windows read-only attribute; SQLite otherwise opens
            # the database read-only and fails on the first write.
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        else:
            mode = path.stat().st_mode
            if not mode & stat.S_IWUSR:
                os.chmod(path, mode | stat.S_IWUSR)
    except OSError:
        pass


def _clear_readonly_server_files(
    config_path: Path, config: dict[str, Any]
) -> None:
    _, paths = _server_data_paths(config_path, config)
    for path in paths:
        _make_path_writable(path)


def _can_run_server(
    config_path: Path, config: dict[str, Any], needs_config_write: bool
) -> bool:
    if needs_config_write and not _directory_writable(config_path.parent):
        return False
    data_dir, paths = _server_data_paths(config_path, config)
    if not _directory_writable(data_dir):
        return False
    backups_dir = data_dir / "backups"
    if backups_dir.exists() and not _directory_writable(backups_dir):
        return False
    if not _directory_writable(data_dir / "logs"):
        return False
    for path in paths:
        if path.exists() and not _file_writable(path):
            return False
    return True


def _grant_server_permissions(roots: list[Path]) -> bool:
    """Grant SYSTEM and Administrators full control over server data.

    Used by the elevated launcher and the SYSTEM scheduled task to repair
    permissions on an existing ProgramData folder after an upgrade or a
    manual copy/restore that lost inherited write access.
    """
    if not is_windows():
        return False
    changed = False
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    for root in roots:
        if not root.exists():
            continue
        for sid in ("*S-1-5-18", "*S-1-5-32-544"):
            try:
                result = subprocess.run(
                    [
                        "icacls.exe",
                        str(root),
                        "/grant",
                        f"{sid}:(OI)(CI)F",
                        "/T",
                        "/C",
                    ],
                    capture_output=True,
                    timeout=60,
                    creationflags=creationflags,
                    check=False,
                )
                if result.returncode == 0:
                    changed = True
            except Exception:
                logger.exception("Could not repair permissions for %s", root)
    return changed


def _repair_server_permissions(
    config_path: Path, config: dict[str, Any], needs_config_write: bool
) -> bool:
    _clear_readonly_server_files(config_path, config)
    if _can_run_server(config_path, config, needs_config_write):
        return True
    if is_windows():
        data_dir = resolve_data_dir(config, config_path)
        roots: list[Path] = []
        for candidate in (config_path.parent, data_dir):
            if candidate not in roots:
                roots.append(candidate)
        _grant_server_permissions(roots)
        _clear_readonly_server_files(config_path, config)
    return _can_run_server(config_path, config, needs_config_write)


def _permission_error_message(config_path: Path, config: dict[str, Any]) -> str:
    data_dir = resolve_data_dir(config, config_path)
    return (
        "Administrator permission is required to write the server data folder:\n"
        f"{data_dir}\n\n"
        "Start the 'SiriSamadhiServer' task in Windows Task Scheduler "
        "(it runs as SYSTEM), or right-click 'Siri Samadhi Server' and "
        "choose 'Run as administrator'."
    )


def run_server(config_path: Path) -> int:
    config_exists = config_path.is_file()
    if config_exists:
        config = load_server_config(config_path)
    else:
        # Fresh manual launch: create defaults and an initial admin.
        config = default_config()
        config["jwt_secret"] = secrets.token_urlsafe(64)

    port = int(config.get("port", 8000))
    interactive = _is_interactive_windows_session()
    # The scheduled task runs headless. When a user opens the Start Menu
    # shortcut again, show the dashboard instead of silently exiting.
    if interactive and _server_is_healthy(port):
        logger.info("Server is already running; opening the dashboard")
        _open_dashboard(port)
        return 0

    # Prefer waking the SYSTEM scheduled task; this works even for a standard
    # user who cannot write to C:\ProgramData\SiriSamadhi\server.
    if interactive and _start_scheduled_task():
        if _wait_for_health(port, timeout=15.0):
            logger.info("Scheduled server task started; opening the dashboard")
            _open_dashboard(port)
            return 0

    needs_config_write = (not config_exists) or (not config.get("jwt_secret"))
    writable = _can_run_server(config_path, config, needs_config_write)
    if not writable:
        # A read-only attribute can be cleared without elevation.
        _clear_readonly_server_files(config_path, config)
        writable = _can_run_server(config_path, config, needs_config_write)
    if (
        interactive
        and is_windows()
        and not writable
        and not _is_admin()
    ):
        if _relaunch_elevated(config_path):
            return 0
        raise RuntimeError(_permission_error_message(config_path, config))
    if not writable and is_windows():
        writable = _repair_server_permissions(
            config_path, config, needs_config_write
        )
    if not writable:
        message = _permission_error_message(config_path, config)
        if interactive:
            raise RuntimeError(message)
        logger.error(message)
        return 1

    if not config_exists:
        write_json_atomic(config_path, config)
    elif not config.get("jwt_secret"):
        config["jwt_secret"] = secrets.token_urlsafe(64)
        write_json_atomic(config_path, config)

    data_dir = resolve_data_dir(config, config_path)
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        _configure_logging(data_dir)
    except OSError as exc:
        if interactive:
            raise RuntimeError(
                "Could not write the server data folder:\n"
                f"{data_dir}\n\n{exc}\n\n"
                "Start the 'SiriSamadhiServer' task in Windows Task Scheduler, "
                "or run the server as administrator."
            ) from exc
        return 1

    instance = SingleInstance()
    if not instance.acquire():
        logger.info("Server is already running; exiting duplicate launch")
        if interactive:
            if _wait_for_health(port, timeout=15.0):
                _open_dashboard(port)
                return 0
            _show_message(
                APP_TITLE,
                "The server is already starting.\n\n"
                f"Open http://localhost:{port}/ in your browser in a moment.",
            )
        return 0
    try:
        before_config = dict(config)
        apply_config_to_env(config, config_path)
        if config != before_config:
            try:
                write_json_atomic(config_path, config)
            except OSError:
                # The in-memory config is sufficient to run; only persist the
                # derived data_dir when the location is writable.
                logger.warning("Could not update server config file", exc_info=True)
        ensure_database_and_admin(config, config_path)
        _ensure_backend_path()
        import uvicorn

        import main as backend_main

        host = str(config.get("host", "0.0.0.0"))
        logger.info("Starting Siri Samadhi server %s on %s:%s", APP_VERSION, host, port)
        dashboard_stop = threading.Event()
        if interactive:
            threading.Thread(
                target=_open_dashboard_when_ready,
                args=(port, dashboard_stop),
                name="open-dashboard",
                daemon=True,
            ).start()
        try:
            uvicorn.run(
                backend_main.app,
                host=host,
                port=port,
                log_level="info",
                log_config=None,
                access_log=True,
            )
        finally:
            dashboard_stop.set()
        return 0
    except KeyboardInterrupt:
        return 0
    except SystemExit as exc:
        # uvicorn exits with a SystemExit when it cannot bind (for example
        # another instance is already listening on the port).
        code = exc.code if isinstance(exc.code, int) else 1
        logger.error("Server stopped with exit code %s", code)
        return 0 if code == 0 else 1
    except Exception as exc:
        logger.exception("Server failed to start: %s", exc)
        return 1
    finally:
        instance.release()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Siri Samadhi office/central server")
    parser.add_argument("--config", help="Path to server config.json")
    parser.add_argument("--version", action="version", version=APP_VERSION)
    parser.add_argument("--configure", action="store_true", help="Write configuration and initialise the database, then exit")
    parser.add_argument("--role", choices=["office", "central"])
    parser.add_argument("--host")
    parser.add_argument("--port", type=int)
    parser.add_argument("--data-dir")
    parser.add_argument("--database-url")
    parser.add_argument("--frontend-dist")
    parser.add_argument("--central-url")
    parser.add_argument("--site-id")
    parser.add_argument("--site-token")
    parser.add_argument("--lease-size", type=int)
    parser.add_argument("--sync-enabled", dest="sync_enabled", action="store_true", default=None)
    parser.add_argument("--sync-disabled", dest="sync_enabled", action="store_false")
    parser.add_argument("--sync-interval", type=int)
    parser.add_argument("--backup-interval-hours", type=int)
    parser.add_argument("--backup-retention", type=int)
    parser.add_argument("--admin-email")
    parser.add_argument("--admin-password")
    parser.add_argument(
        "--params-file",
        help="JSON file of configuration values (used by the Windows installer; deleted after reading)",
    )
    return parser


_PARAM_KEYS = (
    "role",
    "host",
    "port",
    "data_dir",
    "database_url",
    "frontend_dist",
    "central_url",
    "site_id",
    "site_token",
    "lease_size",
    "sync_enabled",
    "sync_interval",
    "backup_interval_hours",
    "backup_retention",
    "admin_email",
    "admin_password",
)


def _apply_params_file(args) -> None:
    """Load installer-supplied values from JSON and remove the temp file."""
    path = Path(args.params_file).expanduser()
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"Could not read the installer parameters file: {exc}") from exc
    finally:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    raw = raw.lstrip("\ufeff")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("The installer parameters file is not valid JSON.") from exc
    if not isinstance(data, dict):
        raise ValueError("The installer parameters file must contain an object.")
    for key in _PARAM_KEYS:
        value = data.get(key)
        if value is None:
            continue
        if getattr(args, key, None) is None:
            setattr(args, key, value)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    config_path = (
        Path(args.config).expanduser()
        if args.config
        else server_config_path()
    )
    interactive_launch = not args.configure
    try:
        if args.params_file:
            _apply_params_file(args)
        if args.configure:
            return configure(args, config_path)
        code = run_server(config_path)
        if code != 0 and interactive_launch:
            _show_message(
                APP_TITLE,
                "The server could not start.\n\n"
                "Check the log file:\n"
                f"{resolve_data_dir(load_server_config(config_path), config_path) / 'logs' / 'server.log'}",
                error=True,
            )
        return code
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        if interactive_launch:
            _show_message(APP_TITLE, f"Configuration error:\n{exc}", error=True)
        return 2
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        if interactive_launch:
            _show_message(APP_TITLE, f"Error:\n{exc}", error=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
