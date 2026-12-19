# Windows Installation and Building

The Windows installers are built from the repository with PyInstaller + Inno
Setup. **The Windows `.exe` files and installers cannot be compiled on Linux**
(they require Windows, PyInstaller + pywebview/WebView2 dependencies and Inno
Setup). The build scripts, PyInstaller specs, Inno Setup scripts and the
non-GUI launcher logic are in the repository; the launcher/config/setup-page
logic is tested on Linux (see [`TESTING.md`](TESTING.md)).

## Deliverables produced by the Windows build

- `SiriSamadhi-Client-Setup-1.1.0.exe` — per-PC desktop client installer.
- `SiriSamadhi-Server-Setup-1.1.0.exe` — office or central server installer.

Both copy a windowed PyInstaller application with no console window, a proper
application icon, Start Menu shortcut and an uninstaller.

## Build prerequisites (Windows 10/11 x64)

- Python 3.12 x64
- Node.js 20+ and npm
- [Inno Setup 6](https://jrsoftware.org/isinfo.php) (default path or set
  `ISCC_PATH`)
- Internet access for pip/npm packages
- Microsoft Edge WebView2 Runtime on client PCs (pre-installed on current
  Windows 10/11; the client uses the persistent WebView2 user-data folder
  under `%LOCALAPPDATA%\SiriSamadhi\webview`)

## Build

From the repository root in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File installer\build_windows.ps1
```

The script:

1. Generates `desktop/assets/icon.png` and `icon.ico`
   (`installer/make_icon.py`).
2. Runs `npm ci` + `npm run build` in `frontend/`, using
   `.env.production` (`VITE_API_URL=`) so production builds are same-origin
   and never call `localhost:8000`.
3. Creates `build/build-venv`, installs backend requirements plus PyInstaller
   and pywebview.
4. Builds `dist/SiriSamadhiClient/SiriSamadhiClient.exe` with
   `installer/client.spec` and `dist/SiriSamadhiServer/SiriSamadhiServer.exe`
   with `installer/server.spec` (the server spec bundles `frontend/dist` as
   `frontend_dist` and all backend modules).
5. Compiles `installer/client.iss` and `installer/server.iss` with Inno Setup,
   writing installers to `dist/installers/`.

You can also run PyInstaller/ISCC manually if you prefer; `build_windows.ps1`
is a convenience wrapper. Set `SIRI_BUILD_PYTHON` to choose a specific
Python executable.

## Client installer behaviour

- Installs to `Program Files\SiriSamadhiClient` (admin elevation required for
  the installer; the app itself runs as the signed-in user).
- Wizard page **Office Server** asks for the office server address
  (default `http://localhost:8000` for a single-computer setup, e.g.
  `http://OFFICE-PC:8000` or `http://192.168.1.20:8000` for LAN PCs).
- Runs `SiriSamadhiClient.exe --configure --server-url <address>` silently for
  the installing user, writing
  `%LOCALAPPDATA%\SiriSamadhi\config.json`.
- Creates Start Menu and desktop shortcuts (desktop shortcut optional task).
- Optional "Launch" checkbox opens the app.
- If config is missing or corrupted (e.g. a different Windows user logs in),
  the app shows a friendly **Connect to your office server** page inside the
  native window. If the server is unreachable, it shows a retry page that
  checks every 5 seconds, with "Try again now" and "Change server address".
- The office server address can also be changed at any time from the app:
  **Change server** at the bottom of the sidebar, or **Change server address**
  on the sign-in screen. Both open the same setup page with a Cancel option.
- Single-instance mutex prevents two client windows; closing the window exits
  the process cleanly.

Silent install example:

```powershell
SiriSamadhi-Client-Setup-1.1.0.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SERVERURL=http://OFFICE-PC:8000
```

## Server installer behaviour

Pages:

1. **Server Role** — *Office server (local school office)* or *Central sync
   server (online hub)*.
2. **Server Connection** — listening port (default `8000`).
3. **Office Synchronization** (office role only) — optional central URL,
   site ID, site token, lease size (default 100). Leave blank for standalone.
4. **Administrator Account** — first admin email and password (min 8 chars).

Actions:

- Installs to `Program Files\SiriSamadhiServer`.
- Writes `%PROGRAMDATA%\SiriSamadhi\server\config.json`, generates a strong
  JWT secret, initializes SQLite at
  `%PROGRAMDATA%\SiriSamadhi\server\data\siri_samadhi.db`, creates the admin
  account (queued for sync on an office).
- Registers scheduled task **SiriSamadhiServer** to start at boot as `SYSTEM`
  (restart-on-failure settings, highest privileges), starts it immediately,
  and waits for `/health`.
- Opens TCP port in Windows Firewall named **Siri Samadhi Server**.
- Finished page displays the LAN address for client computers
  (`http://<COMPUTERNAME>:<port>`) and the admin email.
- Data, backups and logs live in `C:\ProgramData\SiriSamadhi\server\data`
  (`backups\`, `logs\server.log`). They are **kept on uninstall**; remove the
  folder manually if you want a completely clean machine.
- Logs rotate (5 MB × 5). No console window is shown; startup errors go to
  `logs\server.log`.
- Opening **Siri Samadhi Server** from the Start Menu while the server is
  already running opens the dashboard at `http://localhost:<port>` in the
  default browser. If the server is not running, the shortcut starts the
  `SiriSamadhiServer` scheduled task (running as `SYSTEM`) and opens the
  dashboard once it is ready. If the task cannot be started by a standard
  user, Windows prompts for administrator permission (UAC). If startup fails,
  a dialog shows the path to `logs\server.log`.
- On startup (and during installer `--configure`), the server clears Windows
  read-only attributes and repairs write permissions for `SYSTEM` and
  `Administrators` on the config/data folders and SQLite files. This prevents
  writes (such as CSV imports) from failing with `attempt to write a readonly
  database` after an upgrade, restore, or permission change. The server
  launcher also detects a read-only database before starting and repairs it.

Silent install examples:

```powershell
# Standalone office server
SiriSamadhi-Server-Setup-1.1.0.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART `
  /ROLE=office /PORT=8000 /ADMINEMAIL=admin@kandy.example /ADMINPASSWORD=ChangeMeNow123

# Office server syncing to central
SiriSamadhi-Server-Setup-1.1.0.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART `
  /ROLE=office /PORT=8000 /ADMINEMAIL=admin@kandy.example /ADMINPASSWORD=ChangeMeNow123 `
  /CENTRALURL=https://sync.example.org /SITEID=kandy /SITETOKEN=<token> /LEASESIZE=100

# Central server
SiriSamadhi-Server-Setup-1.1.0.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART `
  /ROLE=central /PORT=8000 /ADMINEMAIL=admin@central.example /ADMINPASSWORD=ChangeMeNow123
```

The server installer generates a temporary parameters file, deletes it after
`SiriSamadhiServer.exe --configure` reads it, and never writes the password to
the config file or logs.

### Managing the server task

The scheduled task is managed by `installer/service.ps1` (installed next to
the server executable):

```powershell
# Stop/start/uninstall service registration (admin PowerShell)
powershell -ExecutionPolicy Bypass -File "C:\Program Files\SiriSamadhiServer\service.ps1" -Action stop    -ExePath "C:\Program Files\SiriSamadhiServer\SiriSamadhiServer.exe"
powershell -ExecutionPolicy Bypass -File "C:\Program Files\SiriSamadhiServer\service.ps1" -Action start   -ExePath "C:\Program Files\SiriSamadhiServer\SiriSamadhiServer.exe"
powershell -ExecutionPolicy Bypass -File "C:\Program Files\SiriSamadhiServer\service.ps1" -Action uninstall -ExePath "C:\Program Files\SiriSamadhiServer\SiriSamadhiServer.exe"
```

## Uninstall

- Use **Settings → Apps** (or the Start Menu uninstall shortcut).
- Client uninstall kills any running `SiriSamadhiClient.exe` and removes
  program files/shortcuts; user config under `%LOCALAPPDATA%\SiriSamadhi` is
  left in place.
- Server uninstall stops/unregisters the scheduled task, stops the server,
  removes the firewall rule and program files. **Data is preserved** in
  `%PROGRAMDATA%\SiriSamadhi\server`.

## Upgrades

1. On the office server, create a manual backup in **System & Sync** and
   download a copy (or copy `%PROGRAMDATA%\SiriSamadhi\server\data\backups`).
2. Run the newer server installer over the existing installation; the data
   folder is not replaced. The installer re-runs `--configure` with your
   chosen settings; existing admin email is kept if it already exists.
3. Run the newer client installer on each office PC.
4. Verify version and sync status on **System & Sync**.

On startup `init_database()` also upgrades older SQLite databases by creating
missing tables and adding/backfilling the `sync_id` and `version` columns on
existing `users`/`students` tables. Future changes to SQLite table definitions
still need an explicit migration path before release.

## Linux verification of non-GUI pieces

The following can be verified without Windows:

- `python installer/make_icon.py` produces PNG/ICO.
- `desktop/server_app.py --configure` + launch works on Linux (tested via HTTP
  login/status and serving the built frontend); it uses the same code path as
  the Windows launcher after environment setup.
- Client config/URL validation/CLI `--configure` and the setup/retry page
  server are tested; the pywebview window itself is not exercised on Linux.
- Inno Setup and PyInstaller Windows compilation are **not** executed here.
