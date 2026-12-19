"""Automatic and manual database backups with integrity verification.

SQLite backups use SQLite's online backup API (safe while the server is
running, includes committed WAL pages). MySQL/MariaDB backups shell out to
``mysqldump`` using a temporary credentials file so passwords never appear in
process arguments or logs.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine, make_url

from sync_service import get_state, set_state, utcnow

logger = logging.getLogger("attendance.backup")

BACKUP_NAME_RE = re.compile(r"^app-\d{8}-\d{6}-[a-z0-9_-]{1,32}\.(db|sql)$")
BACKUP_LOCK = threading.RLock()


class BackupError(RuntimeError):
    pass


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    aware = (
        value.replace(tzinfo=timezone.utc)
        if value.tzinfo is None
        else value.astimezone(timezone.utc)
    )
    return aware.isoformat().replace("+00:00", "Z")


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed
    except ValueError:
        return None


def get_backup_dir() -> Path:
    configured = os.getenv("BACKUP_DIR")
    if configured:
        path = Path(configured)
    else:
        path = Path(__file__).resolve().parent / "backups"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _retention_count() -> int:
    try:
        value = int(os.getenv("BACKUP_RETENTION", "14"))
        return max(1, value)
    except ValueError:
        return 14


def _interval_hours() -> float:
    try:
        value = float(os.getenv("BACKUP_INTERVAL_HOURS", "24"))
        return value if value > 0 else 24.0
    except ValueError:
        return 24.0


def _make_filename(label: str, extension: str) -> str:
    safe_label = re.sub(r"[^a-z0-9_-]", "-", label.lower())[:24] or "manual"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    backup_dir = get_backup_dir()
    candidate = f"app-{stamp}-{safe_label}.{extension}"
    counter = 1
    while (backup_dir / candidate).exists():
        candidate = f"app-{stamp}-{safe_label}-{counter}.{extension}"
        counter += 1
    return candidate


def _file_info(path: Path) -> dict[str, Any]:
    stat = path.stat()
    return {
        "name": path.name,
        "size_bytes": stat.st_size,
        "created_at": _iso(
            datetime.fromtimestamp(stat.st_mtime, timezone.utc).replace(tzinfo=None)
        ),
        "type": "sqlite" if path.suffix == ".db" else "mysql",
    }


def _sqlite_integrity_check(path: Path) -> bool:
    try:
        connection = sqlite3.connect(str(path), timeout=30)
        try:
            result = connection.execute("PRAGMA integrity_check").fetchone()
            return bool(result and result[0] == "ok")
        finally:
            connection.close()
    except sqlite3.Error:
        return False


def _sqlite_has_core_tables(path: Path) -> bool:
    try:
        connection = sqlite3.connect(str(path), timeout=30)
        try:
            names = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            return {"students", "users"}.issubset(names)
        finally:
            connection.close()
    except sqlite3.Error:
        return False


def _create_sqlite_backup(engine: Engine, label: str) -> dict[str, Any]:
    database = engine.url.database
    if not database or database == ":memory:":
        raise BackupError("Backups are not available for an in-memory database.")
    source_path = Path(database)
    if not source_path.exists():
        raise BackupError("The local database file was not found.")
    backup_dir = get_backup_dir()
    filename = _make_filename(label, "db")
    final_path = backup_dir / filename
    temp_path = backup_dir / f".{filename}.tmp"
    try:
        source = sqlite3.connect(str(source_path), timeout=30)
        try:
            destination = sqlite3.connect(str(temp_path), timeout=30)
            try:
                source.backup(destination)
                check = destination.execute("PRAGMA integrity_check").fetchone()
                if not check or check[0] != "ok":
                    raise BackupError("The backup failed its integrity check.")
                destination.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                destination.commit()
            finally:
                destination.close()
        finally:
            source.close()
        os.replace(temp_path, final_path)
    except sqlite3.Error as exc:
        temp_path.unlink(missing_ok=True)
        raise BackupError("The backup could not be created.") from exc
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise
    if not _sqlite_integrity_check(final_path) or not _sqlite_has_core_tables(final_path):
        final_path.unlink(missing_ok=True)
        raise BackupError("The backup could not be verified.")
    return _file_info(final_path)


def _write_mysql_defaults_file(url) -> str:
    handle = tempfile.NamedTemporaryFile(
        mode="w", prefix="siri-mysql-", suffix=".cnf", delete=False
    )
    try:
        lines = ["[client]"]
        if url.username:
            lines.append(f"user={url.username}")
        if url.password is not None:
            lines.append(f"password={url.password}")
        if url.host:
            lines.append(f"host={url.host}")
        if url.port:
            lines.append(f"port={url.port}")
        handle.write("\n".join(lines) + "\n")
    finally:
        handle.close()
    try:
        os.chmod(handle.name, 0o600)
    except OSError:
        pass
    return handle.name


def _create_mysql_backup(engine: Engine, label: str) -> dict[str, Any]:
    url = make_url(str(engine.url))
    database = url.database
    if not database:
        raise BackupError("The database name is not configured.")
    binary = os.getenv("MYSQLDUMP_PATH", "mysqldump")
    if not shutil.which(binary) and not Path(binary).exists():
        raise BackupError(
            "The mysqldump tool is not available on this server; backups "
            "could not be created automatically."
        )
    backup_dir = get_backup_dir()
    filename = _make_filename(label, "sql")
    final_path = backup_dir / filename
    temp_path = backup_dir / f".{filename}.tmp"
    defaults_file = _write_mysql_defaults_file(url)
    try:
        result = subprocess.run(
            [
                binary,
                f"--defaults-extra-file={defaults_file}",
                "--single-transaction",
                "--quick",
                "--routines",
                "--triggers",
                "--result-file",
                str(temp_path),
                database,
            ],
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
        )
        if result.returncode != 0:
            # Never include stderr verbatim (it might mention paths/details).
            logger.warning("mysqldump exited with status %s", result.returncode)
            raise BackupError("The database backup could not be created.")
        if not temp_path.exists() or temp_path.stat().st_size == 0:
            raise BackupError("The database backup was empty.")
        os.replace(temp_path, final_path)
    except subprocess.TimeoutExpired as exc:
        temp_path.unlink(missing_ok=True)
        raise BackupError("The database backup timed out.") from exc
    finally:
        temp_path.unlink(missing_ok=True)
        try:
            os.unlink(defaults_file)
        except OSError:
            pass
    return _file_info(final_path)


def create_backup(engine: Engine, label: str = "manual") -> dict[str, Any]:
    with BACKUP_LOCK:
        if engine.dialect.name == "sqlite":
            return _create_sqlite_backup(engine, label)
        return _create_mysql_backup(engine, label)


def list_backups() -> list[dict[str, Any]]:
    backup_dir = get_backup_dir()
    items: list[dict[str, Any]] = []
    for path in sorted(backup_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if path.is_file() and BACKUP_NAME_RE.match(path.name):
            try:
                items.append(_file_info(path))
            except OSError:
                continue
    return items


def prune_backups() -> int:
    retention = _retention_count()
    backups = list_backups()
    removed = 0
    backup_dir = get_backup_dir()
    for item in backups[retention:]:
        try:
            (backup_dir / item["name"]).unlink(missing_ok=True)
            removed += 1
        except OSError:
            continue
    return removed


def restore_backup(engine: Engine, filename: str) -> dict[str, Any]:
    if not BACKUP_NAME_RE.match(filename):
        raise BackupError("Invalid backup file name.")
    backup_dir = get_backup_dir()
    source_path = backup_dir / filename
    if not source_path.is_file():
        raise BackupError("The selected backup was not found.")

    with BACKUP_LOCK:
        if engine.dialect.name == "sqlite":
            if source_path.suffix != ".db":
                raise BackupError("This backup is not a local SQLite backup.")
            if not _sqlite_integrity_check(source_path) or not _sqlite_has_core_tables(source_path):
                raise BackupError("The selected backup failed integrity verification.")
            database = engine.url.database
            if not database or database == ":memory:":
                raise BackupError("Restore is not available for an in-memory database.")
            # Always save the current state before overwriting it.
            create_backup(engine, "pre-restore")
            engine.dispose()
            destination_path = Path(database)
            source = sqlite3.connect(str(source_path), timeout=30)
            try:
                destination = sqlite3.connect(str(destination_path), timeout=30)
                try:
                    source.backup(destination)
                    check = destination.execute("PRAGMA integrity_check").fetchone()
                    if not check or check[0] != "ok":
                        raise BackupError("Restored database failed integrity verification.")
                    destination.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                    destination.commit()
                finally:
                    destination.close()
            except sqlite3.Error as exc:
                raise BackupError("The backup could not be restored.") from exc
            finally:
                source.close()
            return _file_info(source_path)

        # MySQL/MariaDB restore
        if source_path.suffix != ".sql":
            raise BackupError("This backup is not a MySQL/MariaDB backup.")
        url = make_url(str(engine.url))
        binary = os.getenv("MYSQL_PATH", "mysql")
        if not shutil.which(binary) and not Path(binary).exists():
            raise BackupError("The mysql client tool is not available on this server.")
        create_backup(engine, "pre-restore")
        defaults_file = _write_mysql_defaults_file(url)
        try:
            with source_path.open("rb") as sql_file:
                result = subprocess.run(
                    [
                        binary,
                        f"--defaults-extra-file={defaults_file}",
                        url.database or "",
                    ],
                    stdin=sql_file,
                    capture_output=True,
                    timeout=600,
                    check=False,
                )
            if result.returncode != 0:
                logger.warning("mysql restore exited with status %s", result.returncode)
                raise BackupError("The database backup could not be restored.")
        except subprocess.TimeoutExpired as exc:
            raise BackupError("The database restore timed out.") from exc
        finally:
            try:
                os.unlink(defaults_file)
            except OSError:
                pass
        return _file_info(source_path)


def record_backup_success(session_factory, filename: str) -> None:
    db = session_factory()
    try:
        now = _iso(utcnow())
        set_state(db, "backup_last_at", now)
        set_state(db, "backup_last_file", filename)
        set_state(db, "backup_last_error", None)
        db.commit()
    except Exception:  # noqa: BLE001 - status reporting must never crash worker
        logger.exception("Could not record backup success status")
        db.rollback()
    finally:
        db.close()


def record_backup_error(session_factory, message: str) -> None:
    db = session_factory()
    try:
        set_state(db, "backup_last_error", message[:500])
        db.commit()
    except Exception:  # noqa: BLE001
        logger.exception("Could not record backup error status")
        db.rollback()
    finally:
        db.close()


def backup_status(session_factory) -> dict[str, Any]:
    db = session_factory()
    try:
        last_at = get_state(db, "backup_last_at")
        last_file = get_state(db, "backup_last_file")
        last_error = get_state(db, "backup_last_error")
    finally:
        db.close()
    backups = list_backups()
    return {
        "last_backup_at": last_at,
        "last_backup_file": last_file,
        "last_error": last_error,
        "count": len(backups),
    }


def maybe_run_auto_backup(engine: Engine, session_factory) -> dict[str, Any] | None:
    """Create an automatic backup when the configured interval has elapsed."""
    interval = _interval_hours()
    db = session_factory()
    try:
        last_at = _parse_iso(get_state(db, "backup_last_at"))
    except Exception:  # noqa: BLE001 - schema may not be initialised yet
        logger.warning("Backup state is not available yet")
        return None
    finally:
        db.close()
    now = utcnow()
    if last_at is not None and now - last_at < timedelta(hours=interval):
        return None
    try:
        info = create_backup(engine, "auto")
        prune_backups()
        record_backup_success(session_factory, info["name"])
        return info
    except BackupError as exc:
        logger.warning("Automatic backup failed: %s", exc)
        record_backup_error(session_factory, str(exc))
        return None
    except Exception:
        logger.exception("Automatic backup failed unexpectedly")
        record_backup_error(
            session_factory,
            "Automatic backup failed. Please check the server.",
        )
        return None


class BackupWorker(threading.Thread):
    def __init__(self, engine: Engine, session_factory):
        super().__init__(name="backup-worker", daemon=True)
        self._engine = engine
        self._session_factory = session_factory
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        while not self._stop_event.is_set():
            maybe_run_auto_backup(self._engine, self._session_factory)
            interval = _interval_hours()
            check_seconds = max(30.0, min(3600.0, interval * 3600.0 / 4))
            if self._stop_event.wait(timeout=check_seconds):
                return
