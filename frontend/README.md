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
URL (default `http://localhost:8000`, no trailing slash). The value is
read at build/dev-server start; restart after changing it. For
production builds (`npm run build`) it is baked into the bundle, so set
it before building.

## Scripts

| Command           | Purpose                                             |
|-------------------|-----------------------------------------------------|
| `npm run dev`     | Start the Vite dev server with HMR                  |
| `npm run build`   | Type-check (`tsc -b`) and build for production      |
| `npm run preview` | Serve the production build locally                  |
| `npm run lint`    | Run oxlint                                          |

There is currently no frontend test runner configured.

## Routes

| Path              | Page                              | Access        |
|-------------------|-----------------------------------|---------------|
| `/`               | Login                             | Guest only    |
| `/dashboard`      | Dashboard (totals, recent)        | Authenticated |
| `/students`       | Student list (search/filter/page) | Authenticated |
| `/students/new`   | Register a student                | Authenticated |
| `/students/:id`   | Student details                   | Authenticated |
| `/students/:id/edit` | Edit student                   | Authenticated |
| `/attendance`, `/settings`, `/help` | Coming-soon placeholders | Authenticated |

Unknown paths redirect to `/` (guests) or `/dashboard` (signed-in users).

## Authentication notes

- The session uses the httpOnly cookie set by the backend; the raw token
  is never stored in `localStorage`. Only the token expiry timestamp is
  kept (key `auth_expires_at`) to schedule automatic sign-out.
- Any `401` response from the API (except a failed login attempt) ends
  the local session via the axios interceptor in `src/api.ts`.
- Delete buttons and the duplicate-override action are shown only to
  `admin` users; the backend enforces the same rules independently.

## Structure

- `src/api.ts` — axios client (`withCredentials`), typed API functions,
  and `parseApiError` for consistent error messages.
- `src/context/` — `AuthProvider` and `useAuth` hook.
- `src/components/` — layout, route guards, error boundary, student
  form/import dialog, and shadcn `ui/` primitives.
- `src/pages/` — route pages; student pages are lazy-loaded.
- `src/hooks/use-student.ts` — loads one student with abort/stale guards.
- `src/lib/format.ts` — date/avatar formatting helpers.
