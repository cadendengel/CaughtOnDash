# Directions for the factory's builders

CaughtOnDash: a dashcam upload and feed app. Django backend (`backend/`, served over ASGI by
daphne, Supabase PostgreSQL and Storage, Clerk sign-in), a React (Vite) frontend (`frontend/`),
and a Windows desktop worker (`desktop_worker/`: a .NET WPF host and a Python analyzer) that
analyzes uploads. Every merge to `main` deploys: the frontend to Vercel (Production), the backend
to Render, whose start command runs the migrations against the production database.

## Build and test

- Backend: `cd backend`, a virtualenv (`python -m venv .venv`, `.venv/Scripts/python -m pip install
  -r requirements.txt`), then `python manage.py test apps`. With no `DATABASE_URL` it runs on
  SQLite and needs no `.env`. Also: `DEBUG=True SECRET_KEY=local python manage.py check` and
  `python manage.py makemigrations --check --dry-run`. Under the factory `BACKEND_PYTHON` names a
  Python that already has the requirements installed: use it instead of making a virtualenv
  (`"$BACKEND_PYTHON" manage.py test apps`), unless you changed `requirements.txt`.
- Frontend: `cd frontend`, `npm ci`, `npx vitest run`, `npm run build`.
- Desktop worker: .NET 8 (`desktop_worker/src`, Windows only; `dotnet build` and `dotnet test`)
  and the analyzer (`cd desktop_worker/analyzer`, `python -m unittest discover -p "test_*.py"`; its
  tests need numpy, opencv-python-headless, pillow and pillow-heif, not torch or YOLO).
- CI (GitHub Actions "CI") runs all four jobs on every pull request.

## Pre-push checks

Run the tests of every part you changed; a model change needs its migration (the
`makemigrations --check` above must pass). A red check never merges.

## Conventions

- Commits: conventional (`feat(scope): ...`, `fix(scope): ...`, `test: ...`, `docs: ...`).
- Every behavior change gets a test: Django tests beside the app (`backend/apps/<app>/tests*.py`),
  Vitest tests in `frontend/src/__tests__/`.
- Settings fail closed: `DEBUG` defaults off and a missing secret refuses to start. Keep it so.
- Identity comes from the verified Clerk token; the `X-Clerk-User-Id` header is a development
  fallback only while `REQUIRE_CLERK_JWT` is off. Every query filters on the caller.
- Incident notes and other-party details are encrypted (`INCIDENT_ENCRYPTION_KEYS`); evidence is
  served only through short signed URLs from the private bucket, never a public link.
- Rows saved by older versions stay in the database: code that reads a field must handle it
  missing or null.

## High-risk areas (a person reviews these)

- Migrations (`backend/apps/*/migrations/`): Render applies them to production on deploy.
- `backend/caughtondash/settings.py`, `asgi.py`, and authentication (`apps/accounts/`,
  `apps/store.py` identity): security and production serving.
- Storage, signed URLs and encryption (`apps/storage.py`, incident encryption).
- The desktop worker API and its token.
- Never commit secrets; `.env` files stay local.
