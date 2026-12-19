# Testing Report

Testing was performed on Linux (development environment) against the real
FastAPI/uvicorn server with temporary SQLite databases and real HTTP/process
boundaries. Windows `.exe` files and Inno Setup installers **were not built or
executed here** (they require Windows, PyInstaller + WebView2/pywebview and
Inno Setup); see [Known limitations and unverified items](#known-limitations-and-unverified-items).

## Last run results

| Check | Command | Result |
|-------|---------|--------|
| Backend test suite | `cd backend && ./venv/bin/python -m unittest discover -s tests` | **75 tests passed**, 0 failures (~52s) |
| Frontend production build | `cd frontend && npm run build` | Success (TypeScript + Vite build) |
| Frontend lint | `cd frontend && npm run lint` | Exit 0; 3 non-blocking `react(set-state-in-effect)` warnings |
| MariaDB 10.11 migration smoke | `alembic upgrade head` on a test MariaDB 10.11 instance (development environment) | Revision `c3d4e5f6a7b8` applied successfully |
| Icon generator | `python3 installer/make_icon.py` | Recreated `desktop/assets/icon.png` (256×256) and `icon.ico` (16–256 px frames) |
| Desktop launcher smoke | `desktop/server_app.py --configure` / start / login / serve SPA; `desktop/client_app.py --configure`; setup/retry pages | Passed (non-GUI) |

> The frontend lint warnings are advisory `set-state-in-effect` notices in
> status polling/loading effects; lint exits successfully.

## Automated test inventory

| Test file | Coverage |
|-----------|----------|
| `backend/tests/test_api_auth.py` (existing) | Login/me/logout/token revocation, registration disabled, role rules, student route auth, admin delete |
| `backend/tests/test_authorization.py` (existing) | Role authorization and duplicate override restrictions |
| `backend/tests/test_schemas.py` (existing) | Request/response schema validation |
| `backend/tests/test_security.py` (existing) | Password hashing/JWT/security helpers |
| `backend/tests/test_student_import.py` (existing) | CSV/XLSX import parsing, duplicates, limits, invalid rows |
| `backend/tests/test_student_service.py` (existing) | Student business logic, admission numbers, duplicate detection, search/sort |
| `backend/tests/test_sync_unit.py` | Outbox coalescing, disjoint merge/rebase, overlapping conflicts, conflict resolution, delete-vs-update/revival, central idempotency/direct edits/user `token_version` exclusion, admission lease allocation/exhaustion |
| `backend/tests/test_sync_e2e.py` | Real uvicorn processes: central + two offices; online/offline/reconnect, conflicts, delete propagation, lost-response retry, auth/site disabling, automatic worker reconnect, lease exhaustion 503, automatic/manual backups, corrupt/path-traversal rejection, restore with pre-restore backup, 40 concurrent LAN clients, CSV multipart import, restart |
| `backend/tests/test_sites_e2e.py` | Central site provisioning API: admin-only, one-time token, no token/hash in listing, normalization/validation, disable/enable credential lifecycle, 404 on office |
| `backend/tests/test_desktop_launchers.py` | URL normalization and config roundtrip, setup/retry/unreachable pages, redirect on health, `client_app --configure`, server `--configure`/`--params-file` (BOM), launch/login/status/SPA CSP, duplicate launch, initial admin file on fresh manual run, reconfigure preserving secret/admin/data |
| `backend/tests/test_recovery_e2e.py` | `SIGKILL` hard crash + SQLite WAL recovery on restart; unreachable database `/health` returns 503 `degraded` |

## Scenario matrix

Each scenario below was exercised by automated tests unless marked as not
verifiable on Linux.

| # | Scenario | Status | Evidence / notes |
|---|----------|--------|------------------|
| 1 | Fresh install on a clean machine | Partially verified | `server_app --configure` creates config, JWT secret, SQLite DB/admin; fresh manual launch with no accounts creates `admin@school.local` and private `initial-login.txt`; SPA served same-origin with CSP; `test_desktop_launchers`, `test_sites_e2e`. Windows installer build/run and scheduled-task installation not executed on Linux. |
| 2 | Online operation (normal use) | Verified | `SyncFlowE2ETests`: student creation creates outbox op and propagates to central and second office; central/office user logins; staff/admin 403 boundaries; site token auth. |
| 3 | Offline operation on one computer / LAN | Verified | `SyncFlowE2ETests`: office creates offline with leased admission numbers while central unreachable; local login/search/delete work; `BackupRestoreAndLanE2ETests`: LAN use with sync disabled. |
| 4 | Multiple office computers on LAN | Verified | `BackupRestoreAndLanE2ETests`: 40 students created concurrently via 8 threads/5 requests each; unique admission numbers; list/search/summary; CSV multipart import; delete; restart. |
| 5 | Internet drop and automatic reconnect | Verified | `AutomaticReconnectAndLeaseE2ETests`: office starts while central is down, queues changes, background worker retries with short interval, central starts, changes synchronize automatically without manual action. |
| 6 | Simultaneous edits and conflict resolution | Verified | Disjoint field edits merge/rebase without loss; overlapping edits create `SyncConflict` without overwriting either side; admin resolves `local` or `remote`; delete-vs-update conflicts and revival; conflict audit rows retained. API verified; UI page built/linted (not browser-clicked). |
| 7 | Duplicate prevention and idempotency | Verified | Existing duplicate student rules (name + DOB) and admin-only override; duplicate apply returns 409 without duplicate row; repeated push with same `op_id` returns stored result; lost-response retry reconciles without false conflict or double-apply. |
| 8 | Restart persistence | Verified | Office server stopped/started and data + sync state persist (`test_sync_e2e`); LAN data survives restart; duplicate server launch exits safely rather than fighting for the port. |
| 9 | Crash, database failure, server failure | Verified (Linux process-level) | Hard `SIGKILL` server crash followed by restart recovers committed SQLite WAL data (`test_recovery_e2e`); unreachable DB causes `/health` 503 `degraded`; corrupt backup restore rejected leaving active data intact; Windows scheduled-task restart-on-failure configured but not executed on Windows. |
| 10 | Backup and restore | Verified | Automatic startup backup, manual API backup, download bytes, CLI backup/list while server runs, backup timestamp/count status; corrupted file and path traversal/name injection rejected; restore returns older snapshot and creates a `pre-restore` safety backup; staff gets 403; admin-only endpoints. SQLite path fully tested; MySQL `mysqldump`/`mysql` path not automated-tested here. |
| 11 | Upgrade / schema migration | Partially verified | Re-running `server_app --configure` over an existing config/database (as a newer installer does) preserves the JWT secret, administrator account and student data while applying new settings (`ServerReconfigureTests`). Alembic migration `c3d4e5f6a7b8` verified on MariaDB 10.11 in the development environment; SQLite 1.1.0 is the initial baseline. Windows installer-over-existing install is documented but not executed on Windows. |
| 12 | Integrity verification | Verified | Payload validation on office and central rejects invalid types/dates/email/normalized name; invalid push op rejected; wrong/missing site token 401; disabled site 401; central sync API 404 on office; token never written to server logs; SQLite backup `integrity_check` and core-table check; CSP applied to HTML. |
| 13 | Existing functionality preserved | Verified | All existing API/auth/authorization/schema/security/student import/service tests pass inside the 75-test suite; frontend builds and lints; student number allocation, duplicate rules, import, soft delete, roles, JWT/cookie behavior unchanged in standalone mode. |
| 14 | Admission-number lease exhaustion | Verified | `AutomaticReconnectAndLeaseE2ETests`: lease size 2 allows two offline creations, third returns 503 with clear message and no row saved/number consumed; reconnect refills lease and third student saves; unit tests cover central block allocation above existing suffix and site mismatch. |
| 15 | Central site provisioning / security | Verified | `SitesProvisioningE2ETests`: admin-only central endpoint, one-time raw token, hashed storage, list hides token/hash, invalid/duplicate IDs rejected, disable rejects auth 401, enable restores ping, 404 on office servers. |
| 16 | Desktop client setup / retry / CLI | Verified (non-GUI) / Windows build unverified | Config normalization/rejection, corrupted config fallback, setup/retry/unreachable HTML pages, `/save` validation and health redirect, `/check` polling redirect, `client_app --configure` exit codes, server launcher login/status/SPA/log redaction. The pywebview window itself (WebView2, single-instance mutex, GUI close) and Windows installers were not run on Linux. |

## What was verified manually during development

- Signup/login and student CRUD against a real server process over HTTP.
- Two-site sync flow with central down/up, conflict resolution, delete
  revival, and admission lease exhaustion.
- Backup/restore through API and `manage.py` CLI while the server was running.
- Frontend production build served by the backend on `/` with `/assets`
  static files and same-origin API calls.
- Desktop server launcher `--configure` and startup on Linux, including
  generated admin, logs file, `/health`, login, `/api/system/status`, SPA HTML
  and CSP header.
- MariaDB 10.11 migration of the sync/lease tables.

## Known limitations and unverified items

- **Windows artifacts are unbuilt.** PyInstaller (`client.spec`, `server.spec`)
  and Inno Setup (`client.iss`, `server.iss`) scripts are provided and expected
  to be built with `installer/build_windows.ps1` on Windows. They could not be
  compiled on Linux, so the following are unverified on Windows: `.exe`
  generation, icons in Windows shell, installer wizard pages/silent flags,
  scheduled task creation/auto-start under `SYSTEM`, firewall rule creation,
  WebView2 rendering/persistence, client single-instance mutex, Windows
  `service.ps1`, and upgrade-in-place/uninstall behavior.
- **GUI interaction tests** for the System & Sync page (conflict compare/resolve
  dialogs, backup restore confirmation, central site token copy banner) are not
  browser-automated; they are covered by API tests, TypeScript build and lint.
- **MySQL/MariaDB backup path** (`mysqldump`/`mysql`) is implemented but not
  covered by automated tests in this environment; SQLite backup/restore is
  thoroughly tested.
- **Scale/load testing** was limited to 40 concurrent creations from 8 HTTP
  clients; larger multi-location volumes were not benchmarked.
- **Power-loss durability** is exercised via `SIGKILL` on the server process
  (SQLite WAL recovery); actual sudden machine power loss/disk failure on
  Windows was not simulated.

## How to reproduce

```bash
# Backend (all tests, including real-process e2e)
cd backend
./venv/bin/python -m unittest discover -s tests -v

# Frontend
cd frontend
npm install
npm run build
npm run lint

# Icons
python3 installer/make_icon.py

# Windows build (only on Windows 10/11 x64 with Python 3.12, Node 20+,
# Inno Setup 6 installed)
powershell -ExecutionPolicy Bypass -File installer\build_windows.ps1
```
