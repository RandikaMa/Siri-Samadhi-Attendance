# Backend

FastAPI + SQLAlchemy + MySQL/MariaDB backend for the Student Management System.

## Stack

- FastAPI (uvicorn)
- SQLAlchemy 2.x (declarative models in `models.py`)
- Pydantic v2 schemas (`schemas.py`)
- Alembic for schema migrations (`alembic/`)
- JWT auth (`security.py`), bcrypt/argon2 password hashing via pwdlib

## Setup

```bash
python -m venv venv
./venv/bin/pip install -r requirements.txt
```

Create `backend/.env`:

```
DATABASE_URL=mysql+pymysql://user:pass@127.0.0.1:3306/siri_samadhi
JWT_SECRET=change-me-to-a-long-random-string
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=30
# Optional: ALLOW_REGISTRATION=false   (default)
# Optional: COOKIE_SECURE=true          (set when serving over HTTPS)
# Optional: ENABLE_API_DOCS=false       (set in production)
```

Generate a strong `JWT_SECRET` with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

## Database migrations

The schema is managed exclusively by Alembic. The existing database was
baselined with `alembic stamp` at the initial revision, and all later schema
changes land as new revisions.

```bash
cd backend

# Apply all pending migrations (required once on a fresh database)
./venv/bin/alembic upgrade head

# Create a new migration after editing models.py
./venv/bin/alembic revision --autogenerate -m "describe the change"

./venv/bin/alembic current    # show the applied revision
./venv/bin/alembic history    # show all revisions
```

Do **not** re-create tables by hand and do not rely on `create_all` -
it is intentionally not called at application startup.

## Running

```bash
cd backend
./venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000
```

Run a single worker/process: the login rate limiter and the
registration lock are in-memory and per-process, so multiple workers
would weaken both. `GET /health` returns `503` when the database is
unreachable (use it as a readiness probe).

## Accounts and roles

| Role  | Meaning                                             |
|-------|-----------------------------------------------------|
| admin | Full access, including overriding duplicate warnings |
| staff | Day-to-day records management, no duplicate override |

- Accounts created before the role system was added are `admin`.
- Self-registered accounts are `staff` (the first account on a fresh setup
  becomes `admin`; see below).
- Only `admin` may submit with `confirm_duplicate=true`; staff receive
  `403 Forbidden`. In the UI, the "Proceed anyway" button is shown only to
  admins.

## Self-registration

`POST /register` is **disabled by default**. Set `ALLOW_REGISTRATION=true`
in the environment to create accounts. The **first** account created becomes
an `admin` (this bootstraps a fresh installation); every later account is
`staff`. Remove the variable again once the accounts you need exist.

## Dashboard summary

`GET /api/students/summary?year=2026` returns `total_students`,
`admitted_this_year`, `latest_admission_number`, and the five most recent
active students. The dashboard uses this single endpoint instead of issuing
several full list queries.

## Configuration reference

| Variable | Default | Purpose |
|----------|---------|---------|
| `DATABASE_URL` | – (required) | SQLAlchemy database URL |
| `JWT_SECRET` | – (required) | Secret used to sign JWTs |
| `JWT_ALGORITHM` | `HS256` | JWT signing algorithm |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `30` | Session lifetime in minutes |
| `ACCESS_TOKEN_EXPIRE_SECONDS` | unset | Overrides the minutes setting (handy for short test sessions) |
| `ALLOW_REGISTRATION` | `false` | Enable `POST /register` |
| `COOKIE_SECURE` | `false` | Mark the auth cookie `Secure` (HTTPS) |
| `CORS_ORIGINS` | `http://localhost:5173` | Comma-separated allowed browser origins |
| `TRUST_PROXY_HEADERS` | `false` | Trust `X-Forwarded-For` (only behind a proxy you control) |
| `ENABLE_API_DOCS` | `true` | Set `false` in production to disable `/docs`, `/redoc`, `/openapi.json` |

## Tests

```bash
cd backend
./venv/bin/python -m unittest discover -s tests -v
```

## Bulk import

`POST /api/students/import` (multipart `file`, optional form field
`allow_duplicates=true`) imports students from a `.csv` or `.xlsx` file.
Each valid row creates a student with an automatically generated admission
number; invalid rows are reported (with row numbers and reasons) and
skipped. Rows whose normalised name + date of birth match an existing
student (or another row in the same file) are skipped as potential
duplicates unless `allow_duplicates=true`.

- Required headers: `full_name`, `admission_date`, `date_of_birth`
- Optional headers: `address`, `telephone_number`, `email`, `gender`,
  `guardian_name`, `guardian_contact`, `additional_information`
- Dates: `YYYY-MM-DD` (ISO), also accepts `DD/MM/YYYY`, `DD-MM-YYYY`,
  `DD.MM.YYYY`, `MM/DD/YYYY`, or real Excel date cells.
- Limits: 5 MB, max 1000 rows per file, UTF-8 CSV recommended.
- `GET /api/students/import-template` downloads a sample CSV template.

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
  (cookie or Bearer) is rejected immediately.
- Accounts with `is_active = false` cannot sign in and existing tokens for
  them are rejected with `401`.
- Only `admin` accounts may delete student records (`DELETE /api/students/{id}`);
  staff receive `403 Forbidden` and the delete buttons are hidden in the UI.
- The API sends security headers: `X-Content-Type-Options`, `X-Frame-Options: DENY`,
  `Referrer-Policy`, `Permissions-Policy`, `Strict-Transport-Security`,
  `Cross-Origin-Opener-Policy`, and `Content-Security-Policy`.
  Auth responses (`/login`, `/logout`, `/register`, `/me`) are `Cache-Control: no-store`.
- `COOKIE_SECURE=true` marks the auth cookie `Secure` (enable behind HTTPS).
  For TLS, terminate at a reverse proxy (nginx/Caddy/Traefik) in front of
  uvicorn; HSTS is already emitted by the app and will take effect there.
- CSRF: cookie is `SameSite=Lax`, and state-changing requests authenticated
  only by cookie are rejected when the `Origin` header does not match the app
  or an allowed origin in `CORS_ORIGINS`.
- Validation errors (`422`) return structured `loc`/`field`/`msg`/`type`
  entries without echoing submitted values (such as passwords).
- Bulk import caps uploads at 5 MB, rows at 1000, and guards `.xlsx` archives
  against excessive decompression.
- Placeholder `JWT_SECRET` values copied from `.env.example` are rejected
  at startup. Set `ENABLE_API_DOCS=false` in production to hide the API
  docs/schema endpoints.

