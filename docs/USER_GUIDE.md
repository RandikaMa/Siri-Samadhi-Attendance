# User Guide (Office Staff and Administrators)

## Opening the app

- **Desktop client:** double-click **Siri Samadhi Dhamma School** on the
  desktop or Start Menu. The app opens in its own native window (no browser,
  no console). You only need to enter the office server address once if your
  installer did not already save it; if the server is temporarily
  unreachable, the app shows a waiting screen and reconnects automatically.
  To point the desktop client at a different office server later, click
  **Change server** at the bottom of the sidebar (or **Change server address**
  on the sign-in screen).
- **Browser (optional):** open `http://<office-server>:8000` on the school
  network.

Sign in with your email and password. Sessions expire after the configured
timeout; signing out ends the session for that computer.

## Student records

- **Students** lists all active students with search, sorting, admission-year
  filter, pagination and totals.
- **Register Student** (`/students/new`) creates a new admission with the
  next admission number. Required fields and formats are validated. If a
  student with the same name and date of birth already exists, a warning is
  shown; only an administrator can choose to proceed anyway.
- **View / Edit / Delete:** click a student to view details and edit. Only
  administrators can delete (soft delete; the record is hidden and the delete
  is synchronized to other locations).
- **Import:** admins/staff can upload a CSV or XLSX file (max 5 MB, 1000
  rows). Use the template download for the expected columns (required:
  `full_name`, `admission_date`, `date_of_birth`). Duplicate rows are skipped
  unless the admin overrides; invalid rows are reported with row numbers and
  reasons. Imported students receive admission numbers like normal
  registrations.

## Working without internet

Everything on the school network keeps working when the internet goes down:
login, search, add/edit/delete, imports and reports. Look at the status
indicator at the bottom of the sidebar (or **System & Sync**):

- **All changes synced** (green) — up to date.
- **Offline — changes saved** (amber) — the central server is unreachable;
  your work is stored on the office server and will be sent automatically
  when the connection returns. No action needed.
- **Sync needs attention** (red) — open **System & Sync** to see the message;
  local data is safe. If the problem persists, contact your administrator.
- **Pending changes** — number of local changes waiting to be sent.

Admission numbers work offline using a leased block of numbers. If the block
runs out while offline, adding a student shows a clear message that no record
was saved and to connect to the internet; try again after reconnecting.

## Conflicts (administrators)

If the same record was edited at two locations at the same time, the system
does **not** silently overwrite anything. In **System & Sync → Conflicts
requiring review** you see each conflicting record with a side-by-side
comparison of the field values on *this computer* and *the central server*.
Choose:

- **Keep this computer's version** — your local values will be sent to the
  central server.
- **Use central version** — the central values replace the local record.

A confirmation dialog explains the effect before applying. Resolved conflict
history remains available to the server for audit.

Unrelated edits to different fields on the same record are merged
automatically; they do not appear as conflicts.

## Backups (administrators)

**System & Sync → Backups** shows automatic backups with size and time.

- **Back up now** creates an immediate snapshot.
- **Download** saves a copy to your computer — keep regular copies off-site
  (e.g. a USB drive stored separately or cloud storage).
- **Restore** replaces the active database with the chosen backup after
  confirmation. A safety backup of the current database is created first. If
  the backup file is damaged or invalid, the restore is refused and current
  data is untouched. If you are unsure, download the latest backup before
  restoring.

## Central hub (administrators, `APP_ROLE=central`)

On the central server, **System & Sync → Office locations** lists every
office with its active/disabled state and last contact. Use **Add location**
to register a new office (site ID and name). The site token is displayed
**once**; copy it immediately and enter it with the site ID and HTTPS central
address in that office's server configuration. **Disable** stops a site from
synchronizing without deleting its local data; **Enable** restores access.

## Passwords and accounts

- Change the initial administrator password after installation.
- Create additional staff/admin accounts on the server with
  `manage.py create-user --email ... --role staff` (or via
  `ALLOW_REGISTRATION=true` temporarily on first setup; self-registration is
  disabled by default). The first self-registered account on a fresh database
  becomes an administrator; later ones become staff.
- Use distinct admin emails per location if each location is installed
  independently; the central server is authoritative for user accounts and
  passwords sync to offices. User password changes invalidate existing
  sessions where applied.

## Help and placeholders

**Attendance**, **Settings** and **Help & Support** remain placeholder pages
in this version; student management and system/sync/backup tools are the
functional areas. For technical help, contact your system administrator and
see `docs/DEPLOYMENT.md` and `docs/BACKUP_AND_RECOVERY.md`.
