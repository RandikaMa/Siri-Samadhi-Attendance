"""Server administration CLI.

Examples:
    python manage.py init-db
    python manage.py create-site --site-id kandy --name "Kandy Office"
    python manage.py create-user --email admin@example.com --role admin
    python manage.py list-sites
    python manage.py disable-site --site-id kandy
    python manage.py seed-outbox
    python manage.py backup --label manual
    python manage.py list-backups
    python manage.py restore --file app-....db --yes
"""

from __future__ import annotations

import argparse
import getpass
import sys

from database import engine, init_database, sessionLocal
from provisioning import (
    ProvisioningError,
    create_site,
    create_user_account,
    list_sites,
    seed_outbox,
    set_site_active,
)
from backup_service import (
    BackupError,
    create_backup,
    list_backups,
    prune_backups,
    record_backup_success,
    restore_backup,
)


def _cmd_init_db(_args) -> int:
    if engine.dialect.name == "sqlite":
        init_database()
        print("SQLite database is ready.")
    else:
        print(
            "MySQL/MariaDB schemas are managed by Alembic. "
            "Run: alembic upgrade head"
        )
    return 0


def _cmd_create_site(args) -> int:
    db = sessionLocal()
    try:
        result = create_site(db, args.site_id, args.name)
    except ProvisioningError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()
    print(f"Site '{result['site_id']}' created.")
    print("Store this token in the office server configuration now; it is not shown again:")
    print(f"SYNC_SITE_ID={result['site_id']}")
    print(f"SYNC_SITE_TOKEN={result['token']}")
    return 0


def _cmd_list_sites(_args) -> int:
    db = sessionLocal()
    try:
        sites = list_sites(db)
    finally:
        db.close()
    if not sites:
        print("No sites registered.")
        return 0
    for site in sites:
        status = "active" if site.is_active else "disabled"
        last_seen = site.last_seen_at.isoformat() if site.last_seen_at else "never"
        print(f"{site.site_id}\t{site.name}\t{status}\tlast_seen={last_seen}")
    return 0


def _cmd_disable_site(args) -> int:
    return _set_site_state(args.site_id, False)


def _cmd_enable_site(args) -> int:
    return _set_site_state(args.site_id, True)


def _set_site_state(site_id: str, active: bool) -> int:
    db = sessionLocal()
    try:
        set_site_active(db, site_id, active)
    except ProvisioningError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()
    print(f"Site '{site_id}' {'enabled' if active else 'disabled'}.")
    return 0


def _cmd_create_user(args) -> int:
    password = args.password
    if not password:
        password = getpass.getpass("Password (min 8 characters): ")
        confirm = getpass.getpass("Confirm password: ")
        if password != confirm:
            print("Passwords do not match.", file=sys.stderr)
            return 1
    db = sessionLocal()
    try:
        user = create_user_account(db, args.email, password, args.role)
    except ProvisioningError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()
    print(f"Account created: {user.email} ({user.role})")
    return 0


def _cmd_seed_outbox(_args) -> int:
    db = sessionLocal()
    try:
        result = seed_outbox(db)
    finally:
        db.close()
    print(
        f"Queued existing records: {result['student']} student(s), "
        f"{result['user']} user(s)."
    )
    return 0


def _cmd_backup(args) -> int:
    try:
        info = create_backup(engine, args.label)
    except BackupError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    prune_backups()
    record_backup_success(sessionLocal, info["name"])
    print(f"Backup created: {info['name']} ({info['size_bytes']} bytes)")
    return 0


def _cmd_list_backups(_args) -> int:
    backups = list_backups()
    if not backups:
        print("No backups found.")
        return 0
    for item in backups:
        print(
            f"{item['name']}\t{item['created_at']}\t{item['size_bytes']} bytes"
        )
    return 0


def _cmd_restore(args) -> int:
    if not args.yes:
        confirm = input(
            f"Restore '{args.file}' and overwrite the current database? Type YES: "
        )
        if confirm != "YES":
            print("Cancelled.")
            return 1
    try:
        restore_backup(engine, args.file)
    except BackupError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"Restored from {args.file}. A safety backup was created first.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Attendance System server administration")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="Initialise a fresh SQLite database").set_defaults(func=_cmd_init_db)

    p = sub.add_parser("create-site", help="Register an office site on the central server")
    p.add_argument("--site-id", required=True)
    p.add_argument("--name", required=True)
    p.set_defaults(func=_cmd_create_site)

    sub.add_parser("list-sites", help="List registered sites").set_defaults(func=_cmd_list_sites)

    p = sub.add_parser("disable-site", help="Disable a site's sync credentials")
    p.add_argument("--site-id", required=True)
    p.set_defaults(func=_cmd_disable_site)

    p = sub.add_parser("enable-site", help="Re-enable a site's sync credentials")
    p.add_argument("--site-id", required=True)
    p.set_defaults(func=_cmd_enable_site)

    p = sub.add_parser("create-user", help="Create an application account")
    p.add_argument("--email", required=True)
    p.add_argument("--role", choices=["admin", "staff"], default="admin")
    p.add_argument("--password")
    p.set_defaults(func=_cmd_create_user)

    sub.add_parser("seed-outbox", help="Queue existing rows before enabling sync").set_defaults(func=_cmd_seed_outbox)

    p = sub.add_parser("backup", help="Create a database backup now")
    p.add_argument("--label", default="manual")
    p.set_defaults(func=_cmd_backup)

    sub.add_parser("list-backups", help="List database backups").set_defaults(func=_cmd_list_backups)

    p = sub.add_parser("restore", help="Restore a database backup")
    p.add_argument("--file", required=True)
    p.add_argument("--yes", action="store_true")
    p.set_defaults(func=_cmd_restore)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
