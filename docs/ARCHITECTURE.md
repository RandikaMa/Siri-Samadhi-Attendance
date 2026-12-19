# Architecture

Siri Samadhi Dhamma School Student Management System (version 1.1.0) runs as
an **offline-first, LAN-first** application with optional central
synchronization between school locations.

## Deployment topology

```
                    Internet (HTTPS, optional)
   ┌──────────────────────────┐          ┌──────────────────────────┐
   │  Office server (Kandy)   │          │  Central cloud server    │
   │  FastAPI + SQLite (WAL)  │ ───────► │  FastAPI + SQLite or     │
   │  Sync worker + backups   │ ◄─────── │  MariaDB/MySQL           │
   │  Serves web UI on :8000  │   sync   │  APP_ROLE=central        │
   └────────────▲─────────────┘          └────────────▲─────────────┘
                │ LAN HTTP                        sync │
   ┌────────────┴─────────────┐          ┌─────────────┴────────────┐
   │ Office desktop clients   │          │ Office server (Colombo)  │
   │ (native WebView2 window) │          │ FastAPI + SQLite + UI    │
   └──────────────────────────┘          └──────────────────────────┘
```

- **One office server per physical location.** It is the single source of
  truth for that office on the local network. It stores all student/user
  records in a local SQLite database, serves the React web interface, runs the
  background synchronization worker, and takes automatic backups.
- **Office desktop computers** run a small native Windows shell
  (`desktop/client_app.py`, pywebview + WebView2). They load the web UI from
  the office server over the LAN. They do not keep a copy of the database, so
  every computer sees the same live data and everything works when the
  internet is down.
- **Central server** is the same FastAPI codebase started with
  `APP_ROLE=central`. It exposes the central-only `/api/sync/*` endpoints,
  stores the shared change log, resolves field-level conflicts, and allocates
  admission-number blocks. In the Windows server installer, choose
  **Central sync server** as the role.
- Single-computer deployments can run the office server alone
  (`SYNC_ENABLED=false`, mode reported as `standalone`). An existing
  MariaDB/MySQL installation can still be used by setting `DATABASE_URL`
  accordingly.

## Backend modules

| Module | Responsibility |
|--------|----------------|
| `main.py` | FastAPI app, auth, students routes included, static SPA serving, security headers/CSP, lifespan (DB init, sync worker, backup worker) |
| `models.py` | SQLAlchemy models: `User`, `Student`, `AdmissionSequence`, `AdmissionLease`, `SyncChange`, `SyncState`, `SyncConflict`, `SyncSite`, `SyncProcessedOp`, `SyncChangeLog` |
| `database.py` | Engine/session creation; SQLite WAL + `busy_timeout` + `BEGIN IMMEDIATE`; `init_database()` for fresh SQLite installs |
| `students.py` / `student_service.py` / `student_import.py` | Existing student business logic, validation, duplicate detection, CSV/XLSX import, admission-number allocation (local or leased) |
| `security.py` | JWT cookie/Bearer auth, logout token-version revocation, password hashing, placeholder-secret rejection |
| `provisioning.py` | Shared admin helpers: create office site (token shown once), enable/disable site, create user account, seed outbox |
| `sync_config.py` | Environment-driven settings and central URL validation |
| `sync_service.py` | Entity serialization/validation, office outbox `record_change`, conflict creation/application/resolution, own-change reconciliation |
| `sync_client.py` | Standard-library HTTPS client for the office → central API (TLS verification, CA file support) |
| `sync_central.py` | Central push processor (idempotency, version/field conflict detection, direct central edits), ordered pull stream |
| `sync_engine.py` | Sync cycle (pull → push → pull), batching, retry/backoff worker, admission-lease prefetch, status reporting |
| `sync_api.py` | Central-only `/api/sync/ping`, `/push`, `/pull`, `/admission-blocks` |
| `backup_service.py` | SQLite online backup / MySQL dump, integrity checks, retention, restore with safety backup, background worker |
| `system_api.py` | Client-friendly status, manual sync trigger, conflict resolution, backup management, central site management |
| `manage.py` | Server administration CLI (`init-db`, `create-user`, `create-site`, `list-sites`, `disable-site`, `enable-site`, `seed-outbox`, `backup`, `list-backups`, `restore`) |
| `alembic/` | MySQL/MariaDB migrations including `c3d4e5f6a7b8` for sync/lease support |

## Local database (office server)

SQLite is the default for fresh office installations:

- Write-ahead logging (`journal_mode=WAL`) and `synchronous=NORMAL`.
- `busy_timeout=30000` ms and `BEGIN IMMEDIATE` on every transaction, so
  concurrent HTTP requests from several LAN computers serialize cleanly while
  reads continue.
- One uvicorn process per server (the login rate limiter and registration
  lock are in-memory; sync/backup workers are threads). LAN load is handled by
  the async server plus short SQLite transactions; do not start multiple
  workers.
- `init_database()` creates all tables on a fresh SQLite file. Existing
  MySQL/MariaDB databases continue to use Alembic migrations.

See [`DATABASE_AND_MIGRATION.md`](DATABASE_AND_MIGRATION.md) for schema changes.

## Frontend

- React 19 + TypeScript + Vite + Tailwind/shadcn. In production builds
  (`frontend/.env.production` sets `VITE_API_URL=`) the API is **same-origin**,
  so no `localhost:8000` address is baked into the bundle. Development keeps
  the `http://localhost:8000` fallback (or `.env` override).
- The backend serves `frontend/dist` from `/` with an SPA catch-all,
  `/assets` static files, and a relaxed CSP only for `text/html` responses.
- `/system` ("System & Sync") shows local server/sync status, pending and
  failed changes, open conflicts, last sync, backups, version guidance, and
  (on the central hub) office-location management. The sidebar shows a live
  status indicator polled from `/api/system/status`.
- Admin-only actions mirror backend authorization: run sync now, compare and
  resolve conflicts (local vs central), create/download/restore backups, and
  manage central sites.

## Desktop packaging

- `desktop/client_app.py`: windowed PyInstaller app. Config lives in
  `%LOCALAPPDATA%\SiriSamadhi\config.json`; a single-instance mutex prevents
  duplicate windows; a first-run/retry page inside the same native window
  handles a missing address or unreachable server; WebView2 storage is
  persistent under `%LOCALAPPDATA%\SiriSamadhi\webview`.
- `desktop/server_app.py`: windowed PyInstaller launcher for the office or
  central server. Reads/writes `%PROGRAMDATA%\SiriSamadhi\server\config.json`,
  generates a strong JWT secret, initializes SQLite, creates the first admin,
  starts uvicorn on `0.0.0.0:8000`, and logs to rotating files under
  `%PROGRAMDATA%\SiriSamadhi\server\data\logs`.
- Installers: Inno Setup scripts in `installer/` (`client.iss`, `server.iss`).
  The server installer registers a Windows scheduled task at startup (running
  as `SYSTEM`), starts the server, and opens the firewall port for the LAN.
  The client installer writes the chosen office-server address for the
  installing user and creates shortcuts. `installer/build_windows.ps1` builds
  both on Windows.

## Non-goals and limits

- Clients do not run their own database and do not sync directly with the
  central server; the office server is always the LAN hub.
- Attendance, Settings and Help remain UI placeholders.
- Laravel-style multi-master replication is intentionally not used: conflicts
  are resolved field-by-field by the central server or manually by an admin.
- Windows executables/installers cannot be compiled on Linux; see
  [`INSTALLATION_WINDOWS.md`](INSTALLATION_WINDOWS.md) and
  [`TESTING.md`](TESTING.md).
