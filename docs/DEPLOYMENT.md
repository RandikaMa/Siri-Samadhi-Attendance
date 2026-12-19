# Deployment Guide

Three supported topologies:

1. **Single computer / standalone** — one Windows server install; office
   server and browser UI on the same PC (optionally desktop client pointing
   at `http://localhost:8000`).
2. **One office on a LAN** — one office server + desktop clients on other
   office PCs. Works entirely without internet.
3. **Multiple locations with central sync** — one office server per location
   plus one online central server (HTTPS) for shared data and conflict
   coordination.

## 1. Central server (online hub)

The central server runs the same backend with `APP_ROLE=central`. It can use
SQLite (Windows installer default) or MySQL/MariaDB (`DATABASE_URL`).

### Windows installer path

1. Run `SiriSamadhi-Server-Setup-1.1.0.exe`.
2. On **Server Role**, choose **Central sync server (online hub)**.
3. Set the listening port (default `8000`; place a reverse proxy in front for
   HTTPS on the internet).
4. Create the central administrator login (use a distinct email such as
   `admin@central.example.org`).
5. Finish. The installer registers the `SiriSamadhiServer` scheduled task
   (auto-start at boot as `SYSTEM`), starts it, and opens the firewall port.
6. Open `http://<server>:8000` (or the HTTPS reverse-proxy URL) and sign in.
   Go to **System & Sync → Office locations** to register each office. Copy
   the site ID and the token (shown only once).

### Linux / manual server path

```bash
cd backend
python -m venv venv && ./venv/bin/pip install -r requirements.txt
cp .env.example .env   # edit
# Required for central:
# APP_ROLE=central
# DATABASE_URL=sqlite:////var/lib/siri/siri_samadhi.db   (or mysql+pymysql://...)
# JWT_SECRET=... (long random; never use the example value)
# ENABLE_API_DOCS=false
# COOKIE_SECURE=true          (when served over HTTPS)
./venv/bin/python manage.py init-db            # SQLite only; for MySQL run alembic upgrade head
ALLOW_REGISTRATION=false ./venv/bin/python manage.py create-user --email admin@example.org --role admin
./venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000 --proxy-headers
```

Use **one** uvicorn worker. Expose the service over HTTPS (Caddy/nginx/IIS
with a valid certificate) and set `COOKIE_SECURE=true`. The office sync
client requires a trusted HTTPS certificate; for a private CA distribute the
CA file and set `SYNC_CA_FILE` on offices (or use a publicly trusted
certificate such as Let's Encrypt). Do not enable
`SYNC_ALLOW_INSECURE_HTTP` on the internet.

### Provisioning office sites

From the central UI: **System & Sync → Office locations → Add location**
(site ID: lowercase letters/digits/`-`/`_`, 2–63 chars). Copy the site ID and
token immediately; the token is stored only as a hash and is never shown
again.

Or with the CLI:

```bash
./venv/bin/python manage.py create-site --site-id kandy --name "Kandy Office"
./venv/bin/python manage.py list-sites
./venv/bin/python manage.py disable-site --site-id kandy   # / enable-site
```

### Central database backups

Central backups follow the same backup service: automatic `BackupWorker` for
on-disk SQLite (default every 24h, retention 30 in packaged config) and
manual backups from **System & Sync** (admin), including download and
restore with a pre-restore safety backup. For MySQL, ensure `mysqldump` and
`mysql` are installed (or set `MYSQLDUMP_PATH`/`MYSQL_PATH`). Back up the
central database regularly and copy backups off-site.

## 2. Office server

### Windows installer path

1. Start from the central server details: HTTPS central URL, site ID, site
   token. (If the office will be offline-only, leave those fields blank.)
2. Run `SiriSamadhi-Server-Setup-1.1.0.exe` on the office PC that will act as
   the local server.
3. Choose **Office server (local school office)**.
4. Keep port `8000` unless it conflicts.
5. On **Office Synchronization**, enter the central URL, site ID, site token
   and lease size (default 100). Leave all four blank for a standalone server
   (sync can be configured later via `config.json`).
6. Create the office administrator login. Use a different email from the
   central administrator (or use the central account later) so user sync does
   not collide with an existing central email.
7. Finish. The server data lives in `C:\ProgramData\SiriSamadhi\server\data`.
8. On other office computers, install the **client** installer
   (`SiriSamadhi-Client-Setup-1.1.0.exe`) and enter the office server address
   shown on the finished page, e.g. `http://OFFICE-PC:8000`. The client
   installer saves it for the installing Windows user; the app also has a
   setup page if the address is missing or unreachable. Allow TCP port 8000
   through Windows Firewall on the office server (the server installer does
   this automatically).

### Linux / existing MariaDB path

```bash
cd backend
# .env example for an office:
# APP_ROLE=office
# DATABASE_URL=mysql+pymysql://user:pass@127.0.0.1:3306/siri_samadhi
# JWT_SECRET=...
# SYNC_ENABLED=true
# SYNC_SITE_ID=kandy
# SYNC_SITE_TOKEN=<token from central>
# SYNC_CENTRAL_URL=https://sync.example.org
# SYNC_INTERVAL_SECONDS=15
# ADMISSION_LEASE_SIZE=100
# BACKUP_ENABLED=true
# BACKUP_DIR=/var/lib/siri/backups
./venv/bin/alembic upgrade head            # for MySQL; SQLite fresh installs use init-database
./venv/bin/python manage.py seed-outbox    # only when enabling sync on pre-existing data
./venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000
```

Build the frontend with production mode (`npm run build` with
`frontend/.env.production`, `VITE_API_URL=`) and point `FRONTEND_DIST` at
`frontend/dist` (the backend finds `../frontend/dist` automatically in a repo
checkout; the packaged server bundles it).

### Office computers and LAN access

- Office computers only need a modern browser or the Windows client and
  network access to `http://OFFICE-PC:8000`.
- All business data stays on the office server; disconnecting the office
  internet does not affect LAN use. The sync status on the sidebar will show
  "Offline — changes saved"; local writes continue and sync resumes
  automatically when the internet returns.
- The office server should have a static LAN IP or reserved DHCP lease, and be
  excluded from sleep/auto-shutdown.

## 3. Office topology summary

```
Office PCs (Windows client or browser)
        │  HTTP LAN :8000
        ▼
Office server (SQLite, WAL, single uvicorn process, SyncWorker, BackupWorker)
        │  HTTPS outbound (SYNC_CENTRAL_URL)
        ▼
Central server (APP_ROLE=central, /api/sync/*, SQLite or MariaDB)
```

## Configuration reference

### Core backend

| Variable | Default | Purpose |
|----------|---------|---------|
| `DATABASE_URL` | required (packaged server generates SQLite path) | SQLAlchemy URL |
| `JWT_SECRET` | required (packaged server generates) | JWT signing secret (≥32 chars, not a placeholder) |
| `JWT_ALGORITHM` | `HS256` | JWT algorithm |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `30` (`480` in packaged server) | Session lifetime |
| `ACCESS_TOKEN_EXPIRE_SECONDS` | unset | Override for short test sessions |
| `ALLOW_REGISTRATION` | `false` | Enable `POST /register` (first user becomes admin) |
| `COOKIE_SECURE` | `false` | Set `true` behind HTTPS |
| `CORS_ORIGINS` | `http://localhost:5173` | Allowed browser origins (no wildcard) |
| `TRUST_PROXY_HEADERS` | `false` | Trust `X-Forwarded-For` behind your proxy |
| `ENABLE_API_DOCS` | `true` (`false` packaged) | Enable `/docs`, `/redoc`, `/openapi.json` |
| `FRONTEND_DIST` | auto-detected | Directory containing built React `index.html` |

### Sync

| Variable | Default | Purpose |
|----------|---------|---------|
| `APP_ROLE` | `office` | `office` or `central` |
| `SYNC_ENABLED` | `false` | Enable background sync on an office |
| `SYNC_SITE_ID` | – | Office site id registered on central |
| `SYNC_SITE_TOKEN` | – | Site bearer token (stored hashed on central) |
| `SYNC_CENTRAL_URL` | – | Central base URL (HTTPS except localhost) |
| `SYNC_INTERVAL_SECONDS` | `15` | Normal sync interval; failures back off up to 60s |
| `SYNC_BATCH_SIZE` | `50` | Outbox push batch size |
| `SYNC_TIMEOUT_SECONDS` | `10` | Per-request network timeout |
| `SYNC_TLS_VERIFY` | `true` | Verify TLS certificates |
| `SYNC_CA_FILE` | unset | Optional CA bundle path |
| `SYNC_ALLOW_INSECURE_HTTP` | `false` | Allow non-localhost HTTP (testing/lab only) |
| `ADMISSION_LEASE_SIZE` | `100` | Admission numbers reserved per lease block |

### Backups

| Variable | Default | Purpose |
|----------|---------|---------|
| `BACKUP_ENABLED` | `true` | Start background backup worker for on-disk DBs |
| `BACKUP_DIR` | `<backend>/backups` or server data `backups` | Backup folder |
| `BACKUP_INTERVAL_HOURS` | `24` | Automatic backup interval |
| `BACKUP_RETENTION` | `14` (`30` packaged) | Number of backup files kept |
| `MYSQLDUMP_PATH` / `MYSQL_PATH` | `mysqldump` / `mysql` | MySQL tools paths |

### Packaged server config file

`C:\ProgramData\SiriSamadhi\server\config.json` stores role, host/port,
JWT secret, SQLite/MySQL URL, sync settings and backup settings. The installer
`--configure` flags write it; `desktop/server_app.py` translates it into the
environment variables above. Back up this file with the data folder.

Useful server command-line operations (administrator tasks; no terminal is
needed for normal client use):

```powershell
# Reconfigure role/settings without deleting data
SiriSamadhiServer.exe --configure --config "C:\ProgramData\SiriSamadhi\server\config.json" --role office --sync-enabled --central-url https://sync.example.org --site-id kandy --site-token <token>

# Create a user on the server's database via the repository management CLI
cd backend
./venv/bin/python manage.py create-user --email staff@example.com --role staff
```

## Security checklist

- Use a strong generated `JWT_SECRET` (the packaged server does this
  automatically; never use the example value).
- Terminate TLS for the central server and use HTTPS; restrict access to the
  central port to office egress IPs if possible.
- Keep central site tokens secret; disable a site immediately if its office
  server is compromised (`disable-site` / System & Sync).
- Change the initial administrator password after first login; remove
  `initial-login.txt` if one was generated.
- Set `COOKIE_SECURE=true` and `ENABLE_API_DOCS=false` on an internet-facing
  central server (installer sets docs off; set `COOKIE_SECURE=true` in the
  reverse proxy/production environment).
- Restrict Windows file permissions on the server data folder; keep regular
  off-site copies of backups.
- Do not run multiple uvicorn workers per server process.
