# Database Changes and Migration

## What changed in the schema

Existing tables:

- `students`: added `sync_id` (UUID string, unique, non-null) and `version`
  (integer, default 0).
- `users`: added `sync_id` (UUID string, unique, non-null) and `version`
  (integer, default 0).

New tables:

| Table | Purpose |
|-------|---------|
| `sync_changes` | Office outbox of pending/sent/conflicted local operations (full payload JSON, changed fields, base version, op id, status, attempts, error) |
| `sync_state` | Local key/value sync state (cursor `last_pull_seq`, `last_result`, `last_error`, timestamps, failure counter, `is_syncing`, backup status) |
| `sync_conflicts` | Explicit conflict records with local/remote payloads, changed fields, operations, versions, resolution and resolver |
| `admission_leases` | Per-office, per-year leased admission-number ranges (`site_id` + `year` unique, block start/end, next value) |
| `sync_sites` | Central registry of office sites (`site_id`, name, SHA-256 token hash, active flag, last seen/push/pull timestamps) |
| `sync_processed_ops` | Central idempotency ledger keyed by `op_id` with stored result JSON |
| `sync_change_log` | Central ordered change stream (`seq` auto-increment cursor, entity type/sync id, operation, payload, changed fields, version, origin site, timestamps, conflict/merge metadata) |

Existing business logic, validation, duplicate-detection rules, soft-delete
behavior, import limits, auth/JWT/cookie behavior, rate limits, and role
authorization are unchanged. Changes to `students.py`,
`student_service.py` and `student_import.py` add outbox recording, SQLite
portability (`extract("year", ...)` instead of MySQL-only `YEAR()`), and
leased admission-number handling; they do not remove existing behavior.

## Existing MySQL/MariaDB deployments

Alembic revision `c3d4e5f6a7b8_offline_sync_and_leases.py` (revising
`a2b3c4d5e6f7`) adds the new columns and tables:

- adds `sync_id`/`version` columns to `students` and `users`, backfills UUIDs
  and version 0 for existing rows, then adds unique indexes/constraints;
- creates all sync/lease tables with indexes.

Apply it as usual:

```bash
cd backend
DATABASE_URL='mysql+pymysql://user:pass@host:3306/siri_samadhi' \
  ./venv/bin/alembic upgrade head
```

This migration was verified against MariaDB 10.11 in the development
environment.

When enabling sync on an existing database whose rows predate the outbox, run
once (with the server's `DATABASE_URL`):

```bash
./venv/bin/python manage.py seed-outbox
```

This queues existing unsynchronised students/users into `sync_changes`. For a
MySQL-backed office server, centralized web UI backup/restore uses
`mysqldump`/`mysql` (set `MYSQLDUMP_PATH`/`MYSQL_PATH` if they are not on
`PATH`); SQLite uses the online backup API.

New fresh office installations default to SQLite and are created by
`init_database()` / `manage.py init-db` / server launcher `--configure`.

## Fresh SQLite installation

- Path: `%PROGRAMDATA%\SiriSamadhi\server\data\siri_samadhi.db` in the
  packaged server, or `:memory:`/file paths in tests and development.
- On startup `init_database()` calls SQLAlchemy `Base.metadata.create_all`.
- Pragmas: `foreign_keys=ON`, `busy_timeout=30000`, `journal_mode=WAL`,
  `synchronous=NORMAL`; every transaction starts with `BEGIN IMMEDIATE`.
- **Upgrades:** on startup `init_database()` creates missing tables and adds
  missing `sync_id`/`version` columns (with UUID backfill and unique index) to
  existing SQLite `users`/`students` tables. Other future changes to SQLite
  table definitions will still need an explicit migration path before release.
  Always create a backup from **System & Sync** before installing a newer
  server version, and keep the `%PROGRAMDATA%\SiriSamadhi` data folder (the
  installer does not delete it).

## Backup storage

- Default backup folder: `<server data dir>/backups` (packaged server:
  `C:\ProgramData\SiriSamadhi\server\data\backups`) or `BACKUP_DIR`.
- Backup filenames: `app-YYYYMMDD-HHMMSS-<label>.(db|sql)`; labels are
  restricted to lowercase letters/digits/`-`/`_` up to 24 characters (the
  reader accepts up to 32). Invalid filenames and path traversal are rejected
  with HTTP 400.
- SQLite backups use `sqlite3.Connection.backup` while the server is running,
  run `PRAGMA integrity_check` and verify core tables (`students`, `users`)
  before reporting success.
- Restore validates the backup first (SQLite integrity + core tables, or
  `.sql` for MySQL), creates a `pre-restore` safety backup of current data,
  then replaces the database. A failed validation never touches the active
  database. After SQLite restore the engine is disposed so pooled
  connections do not keep the old file open.
- Retention (`BACKUP_RETENTION`, default 14; packaged server default 30)
  prunes oldest backups after each automatic/manual backup.
