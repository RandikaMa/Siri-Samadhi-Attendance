# Backend

FastAPI + SQLAlchemy backend for the Student Management System. Fresh office
installations default to SQLite (WAL, single server process, LAN clients);
existing MySQL/MariaDB deployments remain supported through Alembic.

## Stack

- FastAPI (uvicorn)
- SQLAlchemy 2.x (declarative models in `models.py`)
- Pydantic v2 schemas (`schemas.py`)
- SQLite via the standard library or MySQL/MariaDB via PyMySQL
- Alembic for MySQL/MariaDB schema migrations (`alembic/`)
- JWT auth (`security.py`), bcrypt/argon2 password hashing via pwdlib
- Standard-library HTTPS sync client (`sync_client.py`)
- Background sync worker (`sync_engine.py`) and backup worker (`backup_service.py`)

## Setup

```bash
python -m venv venv
./venv/bin/pip install -r requirements.txt
```

Create `backend/.env` from `.env.example` and set at least:

```
# SQLite (fresh office install):
DATABASE_URL=sqlite:////absolute/path/to/siri_samadhi.db
# or existing MySQL/MariaDB:
# DATABASE_URL=mysql+pymysql://user:pass@127.0.0.1:3306/siri_samadhi
JWT_SECRET=change-me-to-a-long-random-string-at-least-32-characters
```

Generate a strong `JWT_SECRET` with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

## Database setup and migrations

- **Fresh SQLite office installation:** run `./venv/bin/python manage.py
  init-db` (or rely on `init_database()` at startup, which `create_all`s the
  current model metadata). SQLite connections use `journal_mode=WAL`,
  `synchronous=NORMAL`, `foreign_keys=ON`, `busy_timeout=30000` and
  `BEGIN IMMEDIATE` transactions.
- **MySQL/MariaDB (existing deployments):** the schema is managed by Alembic.
  The existing database was baselined with `alembic stamp` at the initial
  revision, and later schema changes land as new revisions (including
  `c3d4e5f6a7b8_offline_sync_and_leases.py` for sync IDs, versions, outboxes,
  conflict tables and admission leases).

```bash
cd backend

# Apply all pending migrations (MySQL/MariaDB)
./venv/bin/alembic upgrade head

# Fresh SQLite tables
./venv/bin/python manage.py init-db

# Create a new migration after editing models.py
./venv/bin/alembic revision --autogenerate -m "describe the change"

./venv/bin/alembic current    # show the applied revision
./venv/bin/alembic history    # show all revisions
```

Do not recreate MySQL/MariaDB tables by hand.

## Running

```bash
cd backend
./venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000
```

For production the backend can also serve the built React app from
`../frontend/dist` or `FRONTEND_DIST` on the same origin. Run a single
worker/process: the login rate limiter, registration lock and background
sync/backup workers are per-process. `GET /health` returns `503` when the
database is unreachable (use it as a readiness probe).

## Accounts, roles and provisioning

| Role  | Meaning |
|-------|---------|
| admin | Full access, duplicate override, deletes, sync/conflicts/backups/site management |
| staff | Day-to-day records management, no delete/duplicate override/admin actions |

- Accounts created before the role system was added are `admin`.
- Self-registered accounts are `staff` (the first account on a fresh setup
  becomes `admin`; see below).
- Only `admin` may submit with `confirm_duplicate=true`; staff receive
  `403 Forbidden`. The UI hides admin actions and the backend enforces them.
- Manage accounts, sites and backups from the CLI while the server is running:

```bash
./venv/bin/python manage.py --help
./venv/bin/python manage.py create-user --email admin@example.com --role admin
./venv/bin/python manage.py create-site --site-id kandy --name "Kandy Office"
./venv/bin/python manage.py list-sites
./venv/bin/python manage.py disable-site --site-id kandy   # enable-site
./venv/bin/python manage.py seed-outbox                   # once when enabling sync on existing data
./venv/bin/python manage.py backup --label manual
./venv/bin/python manage.py list-backups
./venv/bin/python manage.py restore --file <backup-name> --yes
```

`create-user` prompts for a password when `--password` is omitted (preferred,
keeps it out of shell history). `create-site` prints the site token **once**;
only its SHA-256 hash is stored.

## Self-registration

`POST /register` is **disabled by default**. Set `ALLOW_REGISTRATION=true`
in the environment to create accounts. The **first** account created becomes
an `admin`; every later account is `staff`. Remove the variable again once the
accounts you need exist.

## Offline sync (office + central)

Set `APP_ROLE=office` (default) or `APP_ROLE=central` on the same codebase.
Office servers queue every student/user create/update/delete in `sync_changes`
(transactional outbox) and a background worker runs pull → push → pull cycles.
Central servers expose `/api/sync/*` only when `APP_ROLE=central` and process
idempotent pushes into `sync_change_log`. Conflicts are detected per field
(disjoint fields merge automatically; overlapping changes or delete-vs-update
open a conflict for admin review). Admission numbers are allocated from
central-coordinated leases when sync is enabled.

Key variables (full reference in `docs/DEPLOYMENT.md` and
`backend/.env.example`):

| Variable | Default | Purpose |
|----------|---------|---------|
| `APP_ROLE` | `office` | `office` or `central` |
| `SYNC_ENABLED` | `false` | Enable background sync on an office |
| `SYNC_SITE_ID` / `SYNC_SITE_TOKEN` | – | Site credentials created on central |
| `SYNC_CENTRAL_URL` | – | Central base URL (HTTPS except localhost) |
| `SYNC_INTERVAL_SECONDS` | `15` | Normal cycle interval; failures back off up to 60s |
| `SYNC_BATCH_SIZE` | `50` | Push batch size |
| `SYNC_TIMEOUT_SECONDS` | `10` | Per-request timeout |
| `SYNC_TLS_VERIFY` | `true` | Verify TLS certificates |
| `SYNC_CA_FILE` | unset | Private CA bundle (if needed) |
| `SYNC_ALLOW_INSECURE_HTTP` | `false` | Non-localhost HTTP (tests/lab only) |
| `ADMISSION_LEASE_SIZE` | `100` | Numbers reserved per offline lease |

### Sync API surface

- Central-only, authenticated with `X-Site-Id` + `Authorization: Bearer
  <site-token>`: `GET /api/sync/ping`, `POST /api/sync/push`,
  `POST /api/sync/pull`, `POST /api/sync/admission-blocks`.
- User-facing system APIs (any authenticated user for status; admin for the
  rest): `GET /api/system/status`, `POST /api/system/sync/run`,
  `GET /api/system/conflicts`, `POST /api/system/conflicts/{id}/resolve`,
  `GET/POST /api/system/backups`, `GET /api/system/backups/{name}`,
  `POST /api/system/backups/{name}/restore`, and central-only
  `GET/POST /api/system/sites`, `POST /api/system/sites/{id}/enable|disable`.

See [`../docs/SYNC_PROTOCOL.md`](../docs/SYNC_PROTOCOL.md) for the exact
protocol, state machine and conflict resolution rules.

## Backups

`BackupWorker` takes automatic backups (default every 24h, retention 14;
packaged server uses 30) for on-disk SQLite via the online backup API with
`PRAGMA integrity_check`, or via `mysqldump` for MySQL/MariaDB. Admins can
create, list, download and restore backups in **System & Sync** or via the
CLI. Restores validate the backup and create a `pre-restore` safety backup
before touching active data. See [`../docs/BACKUP_AND_RECOVERY.md`](../docs/BACKUP_AND_RECOVERY.md).

## Dashboard summary

`GET /api/students/summary?year=2026` returns `total_students`,
`admitted_this_year`, `latest_admission_number`, and the five most recent
active students.

## Bulk import

`POST /api/students/import` (multipart `file`, optional form field
`allow_duplicates=true`) imports students from a `.csv` or `.xlsx` file.
Each valid row creates a student with an automatically generated admission
number (leased when sync is enabled); invalid rows are reported with row
numbers and reasons and skipped. Duplicate rows (normalised name + date of
birth against existing students or earlier rows) are skipped unless
`allow_duplicates=true` (admin only).

- Required headers: `full_name`, `admission_date`, `date_of_birth`
- Optional headers: `address`, `telephone_number`, `email`, `gender`,
  `guardian_name`, `guardian_contact`, `additional_information`
- Dates: `YYYY-MM-DD` (ISO), also accepts `DD/MM/YYYY`, `DD-MM-YYYY`,
  `DD.MM.YYYY`, `MM/DD/YYYY`, or real Excel date cells.
- Limits: 5 MB, max 1000 rows per file, UTF-8 CSV recommended.
- `GET /api/students/import-template` downloads a sample CSV template.

## Configuration reference

| Variable | Default | Purpose |
|----------|---------|---------|
| `DATABASE_URL` | – (required) | SQLAlchemy database URL |
| `JWT_SECRET` | – (required) | Secret used to sign JWTs |
| `JWT_ALGORITHM` | `HS256` | JWT signing algorithm |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `30` | Session lifetime in minutes |
| `ACCESS_TOKEN_EXPIRE_SECONDS` | unset | Overrides minutes (short test sessions) |
| `ALLOW_REGISTRATION` | `false` | Enable `POST /register` |
| `COOKIE_SECURE` | `false` | Mark the auth cookie `Secure` (HTTPS) |
| `CORS_ORIGINS` | `http://localhost:5173` | Comma-separated allowed browser origins |
| `TRUST_PROXY_HEADERS` | `false` | Trust `X-Forwarded-For` (only behind your proxy) |
| `ENABLE_API_DOCS` | `true` | Set `false` in production to disable `/docs`, `/redoc`, `/openapi.json` |
| `FRONTEND_DIST` | auto-detected | Built React `index.html` directory |
| `BACKUP_ENABLED` | `true` | Background backups for on-disk databases |
| `BACKUP_DIR` | `backend/backups` | Backup folder |
| `BACKUP_INTERVAL_HOURS` | `24` | Automatic backup interval |
| `BACKUP_RETENTION` | `14` | Backups kept after pruning |
| `MYSQLDUMP_PATH` / `MYSQL_PATH` | `mysqldump` / `mysql` | MySQL tools |

## Tests

```bash
cd backend
./venv/bin/python -m unittest discover -s tests -v
```

The suite includes existing API/auth/import tests plus real-process uvicorn
end-to-end tests for sync, offline/reconnect, conflicts, leases, backups,
restore, LAN concurrency, site provisioning, crash recovery and desktop
launchers. Windows GUI/installer builds are not runnable on Linux; see
[`../docs/TESTING.md`](../docs/TESTING.md).

## Security model

- Browser sessions use an **httpOnly, SameSite=Lax** cookie (`access_token`),
  set by `POST /login` and cleared by `POST /logout`. The frontend never
  touches the raw token (it is not readable from JavaScript).
- API clients and Swagger UI may still authenticate with an
  `Authorization: Bearer <token>` header (the token is also returned in the
  login response body for those clients).
- The login endpoint is **rate limited**: 10 failed attempts per minute per
  client IP returns `429 Too Many Requests` with a `Retry-After` header.
  `X-Forwarded-For` is only used when `TRUST_PROXY_HEADERS=true`, so clients
  cannot spoof the header to bypass the limit.
- `POST /logout` clears the cookie **and** increments the account's
  `token_version`, so every token issued for that account before logout
  (cookie or Bearer) is rejected immediately. `token_version` is never
  synchronized.
- Accounts with `is_active = false` cannot sign in and existing tokens for
  them are rejected with `401`.
- Only `admin` accounts may delete student records (`DELETE /api/students/{id}`);
  staff receive `403 Forbidden` and admin buttons are hidden in the UI.
- Central sync API tokens are stored only as SHA-256 hashes, are never returned
  by listing endpoints or logged, and are accepted only on central servers.
- The API sends security headers: `X-Content-Type-Options`, `X-Frame-Options: DENY`,
  `Referrer-Policy`, `Permissions-Policy`, `Strict-Transport-Security`,
  `Cross-Origin-Opener-Policy`, and `Content-Security-Policy`. Auth responses
  (`/login`, `/logout`, `/register`, `/me`) are `Cache-Control: no-store`.
- `COOKIE_SECURE=true` marks the auth cookie `Secure` (enable behind HTTPS);
  terminate TLS at a reverse proxy in front of uvicorn.
- CSRF: cookie is `SameSite=Lax`, and state-changing requests authenticated
  only by cookie are rejected when the `Origin` header does not match the app
  or an allowed origin in `CORS_ORIGINS`.
- Validation errors (`422`) return structured `loc`/`field`/`msg`/`type`
  entries without echoing submitted values (such as passwords).
- Bulk import caps uploads at 5 MB, rows at 1000, and guards `.xlsx` archives
  against excessive decompression.
- Placeholder `JWT_SECRET` values copied from `.env.example` are rejected at
  startup. Set `ENABLE_API_DOCS=false` in production.
