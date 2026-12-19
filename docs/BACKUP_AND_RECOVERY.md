# Backup and Recovery

## Automatic backups

- The server starts a background `BackupWorker` whenever the database is a
  real on-disk database and `BACKUP_ENABLED=true` (default).
- Automatic backups are taken every `BACKUP_INTERVAL_HOURS` (default 24) and
  run once shortly after startup if no recent backup exists.
- Retention keeps the newest `BACKUP_RETENTION` files (default 14 in backend
  env; 30 in the packaged server config).
- SQLite: uses the SQLite online backup API (safe while the server is
  handling requests, includes committed WAL data), performs
  `PRAGMA integrity_check` and verifies core tables (`students`, `users`).
  The backup is written to a temporary file and moved atomically on success.
- MySQL/MariaDB: runs `mysqldump` with a temporary `0600` defaults file (so
  passwords are not in process arguments or logs), then `mysql` for restore.
  Set `MYSQLDUMP_PATH` / `MYSQL_PATH` if the binaries are not on `PATH`.

Where backups live:

- Packaged Windows server: `C:\ProgramData\SiriSamadhi\server\data\backups`
- Otherwise `BACKUP_DIR`, or `backend/backups` when unset.

## Manual backups and downloads (admin)

**System & Sync → Backups** (or the API):

- `GET /api/system/backups` — list files (name, size, created time, type),
  last backup time/error.
- `POST /api/system/backups` — create a backup now (`label=manual`).
- `GET /api/system/backups/{filename}` — download the backup file.
- `POST /api/system/backups/{filename}/restore` — restore after confirmation.

Only admins can manage backups; staff can see backup status on the status
card but receive 403 for backup endpoints. Backup filenames must match
`app-YYYYMMDD-HHMMSS-<label>.(db|sql)` (labels: `[a-z0-9_-]` up to 32);
path traversal and arbitrary filenames are rejected with HTTP 400.

CLI alternatives (server host, with `DATABASE_URL`/`BACKUP_DIR` set):

```bash
./venv/bin/python manage.py backup --label manual
./venv/bin/python manage.py list-backups
./venv/bin/python manage.py restore --file app-20261219-090000-manual.db --yes
```

For central cloud deployments, schedule a copy of the backups folder to
off-site storage (S3/another server/USB) — a backup on the same disk is not
enough for disk failure or ransomware.

## Restore safety guarantees

1. The selected backup is validated **before** touching current data:
   - filename regex and existence;
   - SQLite: `PRAGMA integrity_check == ok` and core tables present
     (a `.sql` dump is rejected for SQLite);
   - MySQL: `.sql` file accepted for the mysql dialect.
2. A **pre-restore safety backup** of the current database is created first
   (label `pre-restore`), so even a mistaken restore can be undone.
3. Current database connections are released/engine disposed, then the
   restored snapshot is copied and verified again (`integrity_check` for
   SQLite). If any step fails, the active database is not replaced.
4. On success the sync worker is woken; the restored state becomes active.
   Note that a restored server may contain older versions of records: the
   sync engine will reconcile them as normal changes (pending/outbox rows
   included in the restored snapshot are processed). For a multi-office
   deployment, restore a central snapshot only when necessary and review
   conflicts; restoring an office snapshot that includes older central
   records does not delete remote data silently — conflicting changes surface
   as conflicts or change operations.

## Crash and disk failure recovery

- SQLite WAL means committed transactions survive a process crash; on
  startup SQLite recovers the WAL automatically. A corrupt database file is
  reported by `/health` (503) and in server logs.
- Do not manually overwrite the active DB file while the server is running;
  use the restore API/CLI so locks and verification are handled.
- If a Windows server PC fails: install the server on replacement hardware
  with the same role and admin account, copy a recent backup into the backup
  folder or restore via CLI/System & Sync, and reconfigure the same site ID
  and token on offices. If the site token is lost, central admin can disable
  the old site and create a new site (note: new site ID gets new admission
  leases; existing scanned records remain linked by `sync_id` when restored
  from a backup).
- Keep at least daily automatic backups and periodic off-site copies as
  documented in the deployment guide.

## What is not a backup

- Copying only `siri_samadhi.db` while the server is running can miss WAL
  content; use the backup API/CLI instead.
- Excluding `sync_state`/outbox tables from a SQLite backup copy is not
  supported; use the full `.db` snapshot the server creates.
