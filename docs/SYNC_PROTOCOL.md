# Synchronization Protocol and Conflict Rules

The office server synchronizes with the central server over HTTPS using
per-site credentials. The sync worker runs in the background (`SYNC_INTERVAL_SECONDS`,
default 15s; failures use exponential backoff capped at 60s) and can be
triggered by an admin from **System & Sync** (`POST /api/system/sync/run`).

## Identity, versions and change detection

- `students` and `users` have:
  - `sync_id`: a stable UUID (never reused for another record, even if the
    database integer `id` changes or a record is restored into another DB).
  - `version`: integer. `0` means never confirmed by the central server;
    the central server assigns/bumps versions (`+1` on every accepted change).
- Change detection is **not** timestamp-based. Each office write
  (create/update/delete, including CSV/XLSX imports and user provisioning)
  writes an outbox row to `sync_changes` in the **same SQLite transaction**
  as the business change. `changed_fields` lists exactly the fields touched.
- Deletes are soft deletes (`deleted_at` set on the student/user); a deleted
  record is synchronized as a `delete` operation so it disappears from other
  locations while the tombstone remains for conflict detection.
- Local SQLite `id` values are never sent to the central server as identity;
  responses and lookups use `sync_id`.

## Office outbox (`sync_changes`)

| Column | Meaning |
|--------|---------|
| `op_id` | UUID idempotency key for this operation |
| `entity_type` / `entity_sync_id` | `student` or `user` and its stable sync id |
| `operation` | `create`, `update`, `delete` |
| `payload` | Full JSON-serializable snapshot of the entity fields (dates as ISO strings) |
| `changed_fields` | Fields modified since the last confirmed base version |
| `base_version` | Entity version the change is based on |
| `status` | `pending`, `in_flight`, `done`, `conflicted`, `failed`, `cancelled` |
| `attempts`, `error`, timestamps | Retry/diagnostics |

- **Coalescing:** while an operation is `pending` or `failed`, subsequent local
  edits to the same entity merge into it (union of changed fields, latest
  payload, upgraded operation e.g. create+update stays create; create+delete
  cancels the unsent create). This bounds outbox growth while offline.
- Once an operation is `in_flight` or `done`, new edits create a new operation
  with `base_version` equal to the latest known central version.
- `sync_changes` and `sync_state` are local only.

## Central stream (`sync_change_log` and `sync_processed_ops`)

- Every accepted central change appends a row to `sync_change_log` with a
  monotonically increasing `seq` cursor and the changed fields.
- **Direct central edits** (API or `manage.py`) also append to the log through
  `record_change` when `APP_ROLE=central`, so offices pull them.
- **Idempotency:** the central server records each processed `op_id` in
  `sync_processed_ops` with the exact result. Reposting the same `op_id`
  returns the stored result and performs no second mutation, so network
  retries and lost responses cannot duplicate records or double-apply edits.
- `SyncState.last_pull_seq` stores the cursor; it is only advanced after the
  pulled batch has been validated and applied locally.

## One sync cycle (office)

1. **Pull** central changes after the stored cursor (`POST /api/sync/pull`,
   limited batches, `has_more` loop).
2. Validate each change payload, then apply locally with conflict checks
   (below). A cursor is committed only with its applied batch.
3. **Push** pending operations (`POST /api/sync/push`, max 200/batch, default
   batch size 50). Results are processed per operation:
   - `accepted`: canonical payload/version applied locally, operation marked
     done; any newer pending edit on that entity is rebased to the accepted
     version.
   - `conflict`: a local `SyncConflict` row is opened and the operation is
     marked `conflicted`; it is not retried automatically and is not
     silently overwritten.
   - retryable errors (network/5xx) leave the operation pending for backoff;
     permanent validation errors mark it failed with a clear message.
4. **Pull again** so the office sees changes broadcast while it was pushing.
5. Refresh admission-number leases for the current and next year.
6. Record status in `sync_state` (`last_result` success/offline/failed,
   `last_success_at`, `last_attempt_at`, `last_error`, `consecutive_failures`)
   for the UI.

If a request is interrupted mid-cycle, `in_flight` rows are reset to pending
on the next cycle. If the network is unavailable, the result is `offline`:
local work continues normally and all pending changes stay safely queued.

### Lost-response reconciliation

If the central server committed a push but the response never reached the
office, the office still has the pending operation. The next pull receives
its own change (matched via the outbox operation/`op_id` relationship in
`sync_service._reconcile_own_change`): the office applies the canonical
central version and marks the operation done instead of raising a false
conflict. If the office made newer local edits while the response was lost,
those pending fields are rebased on the new central version.

## Field-level conflict rules

Conflicts are detected per entity and per field, not with blanket
last-write-wins and not by clock comparison.

- **Disjoint fields** (e.g. office A edits `telephone_number` while office B
  edits `address`, both based on the same version): the central server
  merges the incoming fields into the current record, bumps the version, and
  logs the merged change. Other offices pull it and rebase their own pending
  edits. No conflict is created and no field is lost.
- **Overlapping field or delete-vs-update**:
  - On **push** to the central server: if the same field was changed on the
    central record since the office's `base_version`, the push result is a
    `conflict` containing both payloads; the central record is **not**
    overwritten.
  - On **pull** at the office: if a remote change touches fields the office
    has un-pushed local changes for (or one side deleted while the other
    edited), a local `SyncConflict` is opened and the local record is kept
    intact until an admin decides.
- An open `SyncConflict` preserves:
  - `local_operation`, `local_changed_fields`, `local_payload`,
    `base_version`;
  - `remote_operation`, `remote_changed_fields`, `remote_payload`,
    `remote_version`;
  - timestamps, resolution (`local`/`remote`/`merged`) and resolver email.
  - Sensitive user fields (`hashed_password`) are removed from API responses
    shown in the UI.
- **Resolution** (`POST /api/system/conflicts/{id}/resolve` by an admin, or
  the System & Sync UI with a confirmation dialog):
  - `local`: the computer's version is queued as a new comparison-based
    operation; the next sync sends it. A local create becomes an update when
    the remote record exists; reviving a remotely deleted student re-sends
    the fields with `deleted_at` cleared.
  - `remote`: the central version is applied locally and the pending local
    operation is cancelled. For deleted records the local entity is removed
    (or revived when the remote is an update).
- Conflict history is retained: superseded conflicted operations are marked
  `cancelled` with an explanatory error; resolved conflict rows remain in
  the database for audit.

## Entity-specific rules

Only `student` and `user` entities synchronize.

### Students

- Synchronized fields: `full_name`, `normalized_name`, `admission_number`,
  `admission_date`, `date_of_birth`, `address`, `telephone_number`, `email`,
  `gender`, `guardian_name`, `guardian_contact`, `additional_information`,
  `deleted_at`, plus timestamps.
- Payloads are validated on both the office and the central server before
  applying (types, required fields, dates, email format, normalized name
  consistency). Invalid payloads are rejected without partial writes.
- Admission-number uniqueness: see the leasing section below.

### Users

- Synchronized fields: `email`, `hashed_password`, `role`, `is_active`.
- `token_version` is **never** synchronized (it is a per-server session
  revocation counter). A remote change to a user's password/role/active flag
  invalidates local sessions by bumping `token_version` locally.
- The central server is authoritative for user conflicts. When a new office
  starts, its bootstrap admin is queued to the central server; use a distinct
  admin email per site (or the central account) to avoid clashing with an
  existing central email — the central server rejects duplicate emails
  without overwriting. Subsequent accounts created on the central server sync
  to offices.

## Admission numbers across locations

Admission numbers are `YYYYNNN` (for example `2026001`).

- When sync is **not** enabled (standalone/local mode), the existing local
  `admission_sequences` counter is used exactly as before.
- When sync **is** enabled (`APP_ROLE=office`, `SYNC_ENABLED=true` and
  configured), offices allocate numbers from **leased blocks**:
  - The office stores a lease per year in `admission_leases` (site id, start,
    end, next value).
  - When it needs a block (or during sync cycle prefetch for the current and
    next year), it calls the central server
    `POST /api/sync/admission-blocks` with the year, block size (default 100,
    configurable via `ADMISSION_LEASE_SIZE`) and its current maximum existing
    suffix as `min_suffix`.
  - The central server allocates the next range from its own
    `admission_sequences`, respecting `min_suffix`, so two offices can never
    receive overlapping ranges even when both are offline.
  - Offline use continues within the current lease. If a lease is exhausted
    while the central server cannot be reached, the create/import request
    returns **HTTP 503** with a clear message that no student record was
    saved and the office must connect to the internet for more numbers. The
    business transaction rolls back completely. The UI displays this error;
    it never consumes a number or creates a partial row.
  - Leases are recorded with the owning `site_id`; running the office with a
    different site id re-leases rather than reusing the old block.
- The central server also allocates numbers from its own sequence when
  students are created directly on it.

## Authentication and transport security

- Central sync endpoints (`/api/sync/*`) exist **only** when
  `APP_ROLE=central`; on office/standalone servers they return 404.
- Requests must carry `X-Site-Id` and `Authorization: Bearer <site-token>`.
  Only a SHA-256 hash of the token is stored on the central server
  (`sync_sites.token_hash`). Tokens are shown once when a site is created
  (central System & Sync UI or `manage.py create-site`).
- Disabled sites (`is_active=false`) and unknown/invalid tokens get HTTP 401.
- Central URL must be HTTPS, except localhost/127.0.0.1/::1 for local testing
  or when `SYNC_ALLOW_INSECURE_HTTP=true` is explicitly set by an admin.
  TLS certificates are verified (`SYNC_TLS_VERIFY=true`); a private CA can be
  supplied with `SYNC_CA_FILE`.
- Tokens are never logged and are not returned by listing APIs.
- Site tokens can be rotated by disabling a site and creating/configuring a
  replacement or new token through provisioning. (Tokens are shown only at
  creation.)

## Status and visibility

`GET /api/system/status` (any authenticated user) returns:
- `mode`: `office`, `central`, or `standalone`;
- sync `state`: `disabled`, `not_configured`, `starting`, `syncing`,
  `synchronized`, `offline`, `failed`;
- `last_result`, `last_success_at`, `last_attempt_at`, `last_error`,
  `pending_changes`, `failed_changes`, `open_conflicts`;
- backup `last_backup_at`, `last_backup_file`, `last_error`, `count`;
- application `version` and server time.

The UI turns these into plain-language messages (e.g. "Offline — changes
saved", "All changes synced", "Sync needs attention").
