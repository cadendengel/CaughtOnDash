# CaughtOnDash Django backend

The API and live-status server for CaughtOnDash: Django served over ASGI by daphne, with Supabase
PostgreSQL and Storage and Clerk sign-in.

## Layout

- `caughtondash/` - project settings, the fail-closed environment helpers (`env.py`), root URLs,
  the ASGI (and WSGI) entry points and the health check (`health.py`).
- `apps/accounts/` - Clerk JWT verification (`jwt_auth.py`), user profiles and admin accounts.
  Management commands: `create_admin` and `sync_profiles_from_clerk`.
- `apps/videos/` - upload, the video data the feed shows, comments, likes, admin moderation, and the
  desktop worker's job API and WebSocket consumers. Management command: `reset_stale_jobs`.
- `apps/feed/` - `GET /api/feed/`.
- `apps/incidents/` - encrypted incident details, evidence artifacts and the export package.
  Management command: `export_moment_labels`. The package's `report.pdf` is made by `report_pdf.py`
  and the template `report.typ` with [Typst](https://typst.app) (Apache-2.0), in a process of its own.
  It holds only the values named in `report_pdf.py`; the place and plates need
  `?include=place,plates`. Without Typst the package comes without the PDF and says so.
  `plate_readings.py` keeps the plates read from a clip when its owner asks:
  `POST /api/videos/<id>/incident/plates/` asks (owner only), `DELETE` removes the result (owner and
  admins), and `GET /api/videos/<id>/incident/` shows it as `plate_reading`. The text is encrypted, so it
  needs `INCIDENT_ENCRYPTION_KEYS`. It is never in the evidence package, a public answer or a log. The
  desktop worker claims and answers at `/api/videos/worker/plates/`. A release from before it cannot
  purge a clip that has a row in `incidents_platereading`: delete those rows before going back to one.
- `apps/store.py` - caller identity (`get_identity`, `current_clerk_user_id`) and request helpers.
- `apps/storage.py` - Supabase Storage uploads and signed URLs.
- `scripts/smoke.sh` - post-deploy check of the health endpoint and the WebSocket upgrade.

## Local setup

No `.env` file is needed. The backend uses Python 3.13, set in `backend/.python-version`, which CI
reads. From the repository root, in PowerShell:

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:DEBUG = "True"   # DEBUG defaults to False
python manage.py migrate
python manage.py runserver
```

In bash, activate with `source .venv/bin/activate` (`source .venv/Scripts/activate` in Git Bash on
Windows) and use `export DEBUG=True`.

`runserver` serves ASGI through daphne, so WebSockets work locally. With `DATABASE_URL` unset the
database is SQLite, in `backend/db.sqlite3`. Storing uploaded files needs the Supabase variables.

## Dependencies

`requirements.in` holds the version ranges and is the file to edit. `requirements.txt` is generated
from it, pins every direct and transitive package, and is not edited by hand. To update the pins, run
these in `backend/` with Python 3.13:

```powershell
pip install pip-tools
pip-compile --strip-extras --output-file=requirements.txt requirements.in
```

pip-compile keeps the current pins that still fit the ranges; add `--upgrade` to move to the newest
versions.

## Tests and checks

Run these from `backend/`, with `DEBUG=True` still set:

```powershell
python manage.py test apps
python manage.py check
python manage.py makemigrations --check --dry-run
```

Tests always use an in-memory SQLite database.

## Configuration

An optional `backend/.env` file is read by python-dotenv. The variables are listed under
"Environment Variables" in the [root README](../README.md#environment-variables). If `DATABASE_URL`
is set there, `migrate` and `runserver` use that database instead of SQLite.

## Production

See these sections of the root README: [Serving](../README.md#serving),
[Health check](../README.md#health-check) and [Deployment Notes](../README.md#deployment-notes).
