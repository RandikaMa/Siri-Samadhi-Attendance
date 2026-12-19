# Frontend

React 19 + TypeScript + Vite frontend for the Student Management System.
Styling uses Tailwind CSS 4 with shadcn/ui (Radix) components in
`src/components/ui/`.

## Setup

```bash
npm install
cp .env.example .env
npm run dev
```

Copy `.env.example` to `.env` and set `VITE_API_URL` to the backend base
URL (default `http://localhost:8000`, no trailing slash) for development. The
value is read at dev-server/build start; restart after changing it.

For production (`npm run build`), `src/api.ts` uses `VITE_API_URL` when set,
otherwise the Dev-only localhost fallback, otherwise **same-origin** relative
URLs. `.env.production` sets `VITE_API_URL=` (empty) so packaged builds served
by the office/central backend call the same origin and never hardcode
`localhost`. The backend serves `dist/` at `/` with SPA fallback and CSP.

## Scripts

| Command           | Purpose                                             |
|-------------------|-----------------------------------------------------|
| `npm run dev`     | Start the Vite dev server with HMR                  |
| `npm run build`   | Type-check (`tsc -b`) and build for production      |
| `npm run preview` | Serve the production build locally                  |
| `npm run lint`    | Run oxlint                                          |

There is currently no frontend test runner configured.

## Routes

| Path | Page | Access |
|------|------|--------|
| `/` | Login | Guest only |
| `/dashboard` | Dashboard (totals, recent) | Authenticated |
| `/students` | Student list (search/filter/page) | Authenticated |
| `/students/new` | Register a student | Authenticated |
| `/students/:id` | Student details | Authenticated |
| `/students/:id/edit` | Edit student | Authenticated |
| `/system` | System & Sync status, conflicts, backups, central sites | Authenticated (admin actions restricted) |
| `/attendance`, `/settings`, `/help` | Coming-soon placeholders | Authenticated |

Unknown paths redirect to `/` (guests) or `/dashboard` (signed-in users).

## System & Sync

- `GET /api/system/status` is polled by `src/hooks/use-system-status.ts` and
  shown in the sidebar footer as a plain-language sync indicator
  (`src/lib/system-status.ts`).
- `src/pages/SystemStatus.tsx` shows server/role status, internet/local server
  reachability hints, sync state, pending/failed changes, last sync, app
  version/update guidance, open conflicts with side-by-side field comparison
  and confirmation dialogs for **local** vs **central** resolution, backup
  list/create/download/restore (with confirmation and pre-restore safety
  backup), and — on the central server — office-location registration with a
  one-time token display and enable/disable controls.
- Admin-only actions are hidden from staff and independently enforced by the
  backend.

## Authentication notes

- The session uses the httpOnly cookie set by the backend; the raw token is
  never stored in `localStorage`. Only the token expiry timestamp is kept
  (key `auth_expires_at`) to schedule automatic sign-out.
- Any `401` response from the API (except a failed login attempt) ends the
  local session via the axios interceptor in `src/api.ts`.
- Delete buttons, duplicate override, sync resolution and backup/site
  management are shown only to `admin` users; the backend enforces the same
  rules independently.

## Structure

- `src/api.ts` — axios client (`withCredentials`, same-origin production base
  URL), typed API functions (students, system/sync/conflicts/backups/sites)
  and `parseApiError`.
- `src/context/` — `AuthProvider` and `useAuth` hook.
- `src/components/` — layout, sidebar with status footer, route guards, error
  boundary, student form/import dialog, shadcn `ui/` primitives.
- `src/pages/` — route pages; student pages and System & Sync are lazy-loaded.
- `src/hooks/` — `use-student.ts`, `use-system-status.ts`.
- `src/lib/` — formatting and system-status helper functions.
