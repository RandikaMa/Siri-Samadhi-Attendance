# Siri Samadhi Dhamma School — Student Management System

An **offline-first, LAN-first** student records system for Siri Samadhi Dhamma
School, Kandy, built with FastAPI + SQLite (MySQL/MariaDB supported) and a
React 19 + TypeScript interface. Version 1.1.0 adds multi-computer LAN
access, central synchronization between school locations, field-level
conflict resolution, automatic backups, and native Windows desktop packaging.

Attendance, Settings and Help remain UI placeholders ("coming soon"); student
management and the System & Sync tools are implemented.

## Deployment topologies

- **Single computer:** one office server on the PC; browse to
  `http://localhost:8000` or use the desktop client.
- **One office on a LAN:** one office server per location; office PCs run the
  native Windows client (or a browser) and connect to the office server over
  the LAN. Works with no internet connection.
- **Multiple locations:** each office server synchronizes outbound over HTTPS
  with one online **central server** (`APP_ROLE=central`), which provides the
  shared change log, conflict detection and coordinated admission-number
  leases.

```
Office PC (desktop client) ──LAN HTTP──► Office server (FastAPI + SQLite + UI)
                                             │  HTTPS sync (optional)
                                             ▼
                                        Central server (APP_ROLE=central)
```

## Repository layout

| Path | Contents |
|------|----------|
| `backend/` | FastAPI app, SQLAlchemy models, sync engine, backups, Alembic migrations, tests |
| `frontend/` | React 19 + TypeScript + Vite, Tailwind/shadcn UI |
| `desktop/` | Native pywebview/WebView2 client shell and office/central server launcher |
| `installer/` | PyInstaller specs, Inno Setup scripts, Windows build script, icon generator |
| `docs/` | Architecture, sync protocol, database/migration, deployment, Windows installation, backup/recovery, user guide, testing report |

## Documentation

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — components and data flow
- [`docs/SYNC_PROTOCOL.md`](docs/SYNC_PROTOCOL.md) — outbox, idempotency, versions, conflict rules, leases, security
- [`docs/DATABASE_AND_MIGRATION.md`](docs/DATABASE_AND_MIGRATION.md) — schema changes, MySQL migration, SQLite setup
- [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) — central/office setup, env reference, security checklist
- [`docs/INSTALLATION_WINDOWS.md`](docs/INSTALLATION_WINDOWS.md) — Windows installer behaviour and build instructions
- [`docs/BACKUP_AND_RECOVERY.md`](docs/BACKUP_AND_RECOVERY.md) — automatic/manual backups, restore safety, disaster recovery
- [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md) — day-to-day staff and admin guide
- [`docs/TESTING.md`](docs/TESTING.md) — test commands, 16-scenario matrix, known limits

## Development quickstart

### Backend

```bash
cd backend
python -m venv venv
./venv/bin/pip install -r requirements.txt
cp .env.example .env   # set a strong JWT_SECRET and DATABASE_URL
# Fresh SQLite install (office):
./venv/bin/python manage.py init-db
# Existing MySQL/MariaDB install:
./venv/bin/alembic upgrade head
./venv/bin/python manage.py create-user --email admin@example.com --role admin
./venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000
```

See [`backend/README.md`](backend/README.md) for sync/backup/CLI details.

### Frontend

```bash
cd frontend
npm install
cp .env.example .env   # VITE_API_URL=http://localhost:8000 for development
npm run dev
```

Production builds use `frontend/.env.production` (`VITE_API_URL=`), making
all API calls same-origin so one server serves both the UI and API without any
`localhost` dependency. See [`frontend/README.md`](frontend/README.md).

### Windows installers

On Windows 10/11 x64 with Python 3.12, Node.js 20+, and Inno Setup 6:

```powershell
powershell -ExecutionPolicy Bypass -File installer\build_windows.ps1
```

This produces `dist\installers\SiriSamadhi-Client-Setup-1.1.0.exe` and
`dist\installers\SiriSamadhi-Server-Setup-1.1.0.exe`. **These binaries could
not be compiled or executed in the Linux development environment**; the
build scripts/specs are provided and all non-GUI launcher logic is tested. See
[`docs/INSTALLATION_WINDOWS.md`](docs/INSTALLATION_WINDOWS.md) and
[`docs/TESTING.md`](docs/TESTING.md).

## Authentication and roles

- Browser sessions use an **httpOnly, SameSite=Lax** cookie set by
  `POST /login`; the frontend never stores the raw token.
- `POST /logout` clears the cookie and revokes every token issued for that
  account (`token_version`).
- Roles: `admin` (full access, deletes, duplicate override, sync/backup/site
  management) and `staff` (day-to-day records; no delete, no duplicate
  override, no backup/conflict management). Authorization is enforced on the
  backend for every operation; the UI mirrors it.
- Self-registration (`POST /register`) is disabled by default
  (`ALLOW_REGISTRATION=false`). The first account created bootstraps as
  `admin`; later accounts are `staff`.
- Central sync endpoints (`/api/sync/*`) exist only on the central server and
  require a hashed per-site Bearer token plus `X-Site-Id`.

## Tests

```bash
cd backend && ./venv/bin/python -m unittest discover -s tests -v
cd frontend && npm run build && npm run lint
```

See [`docs/TESTING.md`](docs/TESTING.md) for the scenario matrix and results.

## Production notes

- Run a **single** uvicorn worker/process per server: the login rate limiter,
  registration lock and background sync/backup workers are single-process.
- SQLite is the packaged office default (WAL, `busy_timeout=30000`,
  `BEGIN IMMEDIATE`); MySQL/MariaDB remains supported and uses Alembic.
- Terminate TLS in front of the central server (HTTPS required for sync
  except localhost), set `COOKIE_SECURE=true` behind HTTPS, restrict
  `CORS_ORIGINS`, and keep `ENABLE_API_DOCS=false` in production.
- `GET /health` returns `503` when the database is unreachable (readiness
  probe).
- Never commit `.env` or generated config files; keep site tokens, backups and
  `JWT_SECRET` secret. Generate secrets with
  `python -c "import secrets; print(secrets.token_urlsafe(64))"`.
- Backups live under the server data directory (`backups/`); copy them
  off-site regularly.
