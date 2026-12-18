# Siri Samadhi Dhamma School — Student Management System

A FastAPI + React application for managing student admissions and records
for Siri Samadhi Dhamma School, Kandy. Attendance, Settings and Help
sections exist in the UI as placeholders ("coming soon"); only student
management is implemented.

## Repository layout

| Path       | Contents                                            |
|------------|-----------------------------------------------------|
| `backend/` | FastAPI app, SQLAlchemy models, Alembic, tests      |
| `frontend/`| React 19 + TypeScript + Vite, Tailwind/shadcn UI    |

## Backend quickstart

See [`backend/README.md`](backend/README.md) for full details. In short:

```bash
cd backend
python -m venv venv
./venv/bin/pip install -r requirements.txt
cp .env.example .env   # then set a strong JWT_SECRET and DATABASE_URL
./venv/bin/alembic upgrade head
./venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000
```

## Frontend quickstart

See [`frontend/README.md`](frontend/README.md) for details. In short:

```bash
cd frontend
npm install
cp .env.example .env   # VITE_API_URL=http://localhost:8000
npm run dev
```

`VITE_API_URL` is baked in at **build** time, so set it before
`npm run build` for production.

## Authentication and roles

- Browser sessions use an **httpOnly, SameSite=Lax** cookie set by
  `POST /login`; the frontend never stores the raw token.
- `POST /logout` clears the cookie and revokes every token issued for
  that account (`token_version`).
- Roles: `admin` (full access, may delete students and override
  duplicate warnings) and `staff` (day-to-day records; no delete, no
  duplicate override). Authorization is enforced on the backend for
  every operation; the UI only mirrors it.
- Self-registration (`POST /register`) is disabled by default
  (`ALLOW_REGISTRATION=false`). The first account created bootstraps
  as `admin`; later accounts are `staff`.

## Tests

```bash
cd backend && ./venv/bin/python -m unittest discover -s tests -v
cd frontend && npm run build && npm run lint
```

## Production notes

- Run a **single** uvicorn worker/process: the login rate limiter and
  the registration lock are in-memory per process.
- Serve over HTTPS (terminate TLS at a reverse proxy) and set
  `COOKIE_SECURE=true`; use explicit `CORS_ORIGINS` (no wildcard).
- Set `ENABLE_API_DOCS=false` to disable `/docs`, `/redoc` and
  `/openapi.json`.
- `GET /health` returns `503` when the database is unreachable
  (readiness probe).
- Never commit `.env` files; use `JWT_SECRET` values generated with
  `python -c "import secrets; print(secrets.token_urlsafe(64))"`.
  Placeholder secrets from `.env.example` are rejected at startup.
