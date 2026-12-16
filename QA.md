# Directions for QA

## Where to test

The QA checkout never has a `.env`, so everything runs locally against SQLite with no Supabase:

- Backend: in `backend`, set `DEBUG=True`, `SECRET_KEY=qa-local`, and
  `CORS_ALLOWED_ORIGINS=http://localhost:<frontend port>`; run `python manage.py migrate`, then
  `python manage.py runserver <backend port>`, with `"$BACKEND_PYTHON"` as `python` under the
  factory (it has the requirements installed). Under the factory use `FACTORY_PORT` for the
  frontend and `FACTORY_PORT + 1` for the backend (other runs may be going at the same time).
- Frontend: in `frontend`, `npm ci`, then `VITE_API_BASE=http://localhost:<backend port> npx vite
  --port <frontend port> --strictPort`.
- Stop both when you are done.

Sign-in uses Clerk. With no `VITE_CLERK_PUBLISHABLE_KEY` (a development instance key, `pk_test_`)
in the environment the frontend cannot render signed-in screens: then test the backend API
directly, identifying the caller with the `X-Clerk-User-Id: qa_user_1` header (accepted while
`REQUIRE_CLERK_JWT` is off, as it is locally), and the screens through their Vitest tests, and
say so. With a development key, sign in only with Clerk test accounts (an email containing
`+clerk_test`, verification code 424242). Never a real account.

- Uploads and evidence need Supabase Storage, which QA does not have: an upload test stops at the
  backend's "SUPABASE_URL is not configured" answer; check the rest through the tests.
- Seed data through the API, or with `python manage.py shell` against the local SQLite database,
  and say so.
- Phone checks: 390 px wide; desktop: 1280 px.

## Tests

`python manage.py test apps` (backend) and `npx vitest run` and `npm run build` (frontend) must
pass, plus the worker's tests when it changed.

## Never

Production (Supabase, Render, Vercel, Clerk's production instance) is never touched from QA, and
no command runs with a production `DATABASE_URL` or service key.
