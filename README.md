# CaughtOnDash

Dashcam upload and feed app with a Django backend, Supabase PostgreSQL, and a Vite frontend.

## Local Setup

Backend:

```powershell
cd backend
$env:DEBUG = "True"   # DEBUG defaults to False; required for local development
python manage.py migrate
python manage.py runserver
```

Frontend:

```powershell
cd frontend
npm install
npm run dev
```

## Environment Variables

Backend:
- `SECRET_KEY` — required whenever `DEBUG` is off. The server refuses to start
  without it, or if it is still the development placeholder.
- `DEBUG` — defaults to `False`. Set `DEBUG=True` for local development;
  an unrecognised value is rejected rather than guessed at.
- `DJANGO_ALLOWED_HOSTS` — comma separated. Defaults to loopback only, so a
  deployment that omits it answers 400 rather than serving any host.
- `CORS_ALLOWED_ORIGINS`
- `DATABASE_URL` for the Supabase PostgreSQL pooler URL (the Transaction Pooler on port 6543, see
  Deployment Notes)
- `SUPABASE_URL`
- `SUPABASE_SERVICE_KEY`
- `SUPABASE_BUCKET`
- `SUPABASE_EVIDENCE_BUCKET` — private bucket for incident frames and crops,
  default `evidence`. Create it as **private** in Supabase; its objects are
  served only through 15-minute signed URLs, never a public link.
- `INCIDENT_ENCRYPTION_KEYS` — Fernet keys encrypting incident notes and
  other-party details, comma-separated, newest first. Generate one with
  `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
  Unset, the site runs but refuses to store or read those fields rather than
  write them in plaintext. Rotate by prepending a new key; **never remove a
  key while rows encrypted with it remain** — they become unreadable.
- `WORKER_API_TOKEN` — shared bearer token for the desktop worker API.
  **Required whenever `DEBUG` is off**: a non-debug server refuses to start
  without it. With it unset (DEBUG on), worker requests answer 503.
- `CLERK_ISSUER` — e.g. `https://<slug>.clerk.accounts.dev`. Required for
  session-token verification; without it no token can be verified. **Required
  whenever `DEBUG` is off**: a non-debug server refuses to start without it.
- `CLERK_SECRET_KEY` — used by `sync_profiles_from_clerk`.
- `REQUIRE_CLERK_JWT` — when true, a verified token is the only accepted
  identity and the `X-Clerk-User-Id` header is ignored. **Defaults to on when
  `DEBUG` is off** and to off when `DEBUG` is on. A non-debug server refuses to
  start with it off or with `CLERK_ISSUER` empty, so the unverified
  `X-Clerk-User-Id` header fallback exists only with `DEBUG` on (local
  development and QA). Accepted values are `1/true/yes/on` and `0/false/no/off`;
  anything else (a typo such as `ture`) refuses to start. `manage.py test` keeps
  it off by default and is exempt from the startup check.
- `DB_CONN_MAX_AGE` — seconds to keep a database connection open, default `0`
  (close after each request). Leave it at 0 behind a connection pooler: the
  pooler is the pool, and under ASGI every thread that touches the ORM holds
  its own connection, so a non-zero value can exhaust the pooler's client
  limit and fail every request with EMAXCONNSESSION. Raise it only on a direct
  connection.
- `DB_CONNECT_TIMEOUT` — seconds to wait for a Postgres connection before giving up, default `5`; a failed connection answers a JSON 503.
- `MAX_UPLOAD_BYTES` — largest video file `POST /api/videos/upload/` accepts,
  in bytes, default `52428800` (50 MiB), the Supabase free plan's object limit.
  A larger file gets a 413 before it is read. Raise it only if the storage
  bucket's file size limit is raised too. A request whose Content-Length is
  more than 5 MiB over it is refused before its body is parsed.
- `REQUIRE_COPY_APPROVAL` — when on, visitors get a clip only after its owner
  approved the finished copy. Default off. Turning it on hides every existing
  clip: read [Showing a clip only after its owner approved it](#showing-a-clip-only-after-its-owner-approved-it) first.
- `ASGI_THREADS` — size of the thread pool running synchronous ORM calls,
  default `8`. Each busy thread can hold a database connection, so this
  effectively caps concurrent connections.

Optional transport security (applied only when `DEBUG` is off):
- `SECURE_SSL_REDIRECT` — defaults to `False`.
- `SECURE_HSTS_SECONDS` — defaults to `0` (off). Enable once https is known
  good; browsers cache the policy, so a mistake outlives the deploy.

Frontend:
- `VITE_API_BASE`
- `VITE_CLERK_PUBLISHABLE_KEY`
- `VITE_MAX_UPLOAD_BYTES` (optional): the largest video the upload form accepts, in bytes, default
  `52428800` (50 MB). It is read at build time and must match the backend's `MAX_UPLOAD_BYTES`.
- `VITE_DEV_AUTH_USER_ID` (optional, local development only): signs the app in as this id without
  Clerk. It works only under the Vite dev server (`npm run dev`); `vite build` ignores it. It needs
  the local backend with `REQUIRE_CLERK_JWT` off, and the backend's `CORS_ALLOWED_ORIGINS` must
  include the dev server's origin when that is not `http://localhost:5173`. See `frontend/README.md`.

## Tests

```powershell
cd backend
python manage.py test apps
python manage.py check
```

## Serving

The backend must be served over **ASGI**, not WSGI, or WebSockets will not
connect. Live analysis status depends on it.

```
daphne -b 0.0.0.0 -p $PORT caughtondash.asgi:application
```

On Render, both commands are dashboard settings -- Render ignores Procfiles, so
**the dashboard is the source of truth** and this section can only describe it.
With the service's root directory set to `backend`:

```
# Build Command
pip install -r requirements.txt

# Start Command
python manage.py migrate && daphne -b 0.0.0.0 -p $PORT caughtondash.asgi:application
```

`backend/.python-version` sets the Python version for Render and CI. It sits in
`backend/` because that is the service's root directory. A `PYTHON_VERSION`
environment variable in the Render dashboard overrides it, so leave that unset.
The Render build log shows the version actually used.

**Migrations run at start, not at build, and this matters.** With `migrate` in
the build command, a build cannot succeed while the database is unreachable --
which is precisely when a deploy is most needed. During the 8 August outage the
pooler was exhausted, so the deploy carrying the fix could not build, so the
pooler stayed exhausted; recovery meant suspending the service by hand. Running
migrations at start keeps them enforced -- a failed migration still stops the
release -- without making the build depend on the database.

One consequence: if two instances briefly overlap during a deploy they will run
`migrate` concurrently. Django locks per migration, so the second waits rather
than corrupting anything, but a slow migration will delay the new instance's
start.

Production is on daphne; confirm with `x-render-origin-server` on any response.

Reverting to gunicorn, or any other WSGI server, keeps HTTP working and
silently disables live updates. Nothing errors: the frontend treats a socket
that will not open as "no push" and the worker falls back to its HTTP
heartbeat, so the only symptom is that live status stops being live.

To check the endpoint itself, force HTTP/1.1 -- WebSocket upgrade headers are
meaningless over HTTP/2, so a default curl reports 404 whatever the server is:

```
curl -i -N --http1.1 -H "Connection: Upgrade" -H "Upgrade: websocket" \
  -H "Sec-WebSocket-Version: 13" -H "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==" \
  https://caughtondash.onrender.com/ws/analysis/
```

`101 Switching Protocols` means live.

The worker also heartbeats over `/ws/worker/`, authenticated with
`WORKER_API_TOKEN`. It falls back to the HTTP heartbeat automatically, so a
WSGI deployment or a proxy blocking WebSockets costs slower liveness detection
rather than a broken worker.

**Single process only.** The channel layer is in-memory, so it works because
one instance runs one worker. Two workers and the layer stops carrying messages
between them, with no error -- browsers connected to one process simply never
hear about changes made in the other. Scaling past one worker means moving
CHANNEL_LAYERS to Redis first.

## Health check

`GET /api/health/`, unauthenticated and uncached:

```json
{"status": "ok", "database": "ok", "migrations": "applied"}
```

It answers **503**, not 200-with-a-field, when the database is unreachable or
migrations are unapplied. Monitors act on status codes and nothing else.

It executes `SELECT 1`, not merely `connection.ensure_connection()`. Under a
pooler the connection object exists while the pooler refuses to hand out a
backend -- the shape of `EMAXCONNSESSION` -- so a check short of a real
statement would have reported "ok" for the whole of the 8 August outage.
Unapplied migrations fail it for the same reason: production once ran a day
against a schema its code did not match, and every video endpoint 500d.

**`.github/workflows/uptime.yml` polls it every 10 minutes**, which also keeps
the free Render instance and Supabase project awake. The "Uptime" workflow can
be run by hand too, with the "Run workflow" button in the Actions tab. Anything
but a 200, after three attempts, fails the run, and GitHub emails the person who
last changed the cron line (their Actions notification setting must be on).
GitHub may delay scheduled runs, and disables scheduled workflows after 60 days
without repository activity, so also set up UptimeRobot (free tier: polls every
five minutes, emails on a non-2xx) as the backup monitor.

For a post-deploy check by hand, `backend/scripts/smoke.sh [base-url]` hits
health and the WebSocket upgrade and exits non-zero if either fails. It
defaults to production.

## What visitors get to see

The uploaded video is never changed and always sits in the private bucket (`SUPABASE_PRIVATE_VIDEO_BUCKET`,
or `SUPABASE_EVIDENCE_BUCKET` when that is unset). Only its owner and the admins can open it, through a link that
expires (`GET /api/videos/<id>/original/`, "Open original" on the clip). Visitors get a copy that holds only the
picture, the sound and what a player needs, and a still taken from that copy. The desktop worker makes both; see
[desktop_worker/README.md](desktop_worker/README.md#the-visitors-copy).

A new public or unlisted clip shows "This video is being prepared." until its copy is there. **It keeps waiting while
no worker is connected, or while the PC runs a worker from before this change.** A private clip gets its copy when it
is made public or unlisted.

### Muted voices

The parts of a new clip where people talk are silent in the visitors' copy, and the clip's page lists their times.
Some talk may still be heard. The owner can mute or unmute single parts, add one or turn it off on the clip's page;
each save makes a new copy, and the old one is deleted when it is accepted. The original keeps its sound. Copies made
before this keep theirs until the owner turns muting on.

**Update the PC first, then deploy:** install the packages
(`pip install -r desktop_worker/analyzer/requirements.txt`), check that `python visitor_copy.py --check` ends with exit
code 0, and start the new worker. The backend gives no copies to a worker that cannot mute voices, so new clips keep
waiting until the PC is updated.

### Clips that were online before copies existed

They keep playing from the uploaded file until their copy is made. A person queues them once:

1. On the PC, install the copy tool in the analyzer's environment
   (`pip install -r desktop_worker/analyzer/requirements.txt`) and check it: `python visitor_copy.py --check` in
   `desktop_worker/analyzer` ends with exit code 0. Build the new worker.
2. Deploy, then start the new worker and press **Connect**. Upload a short test clip and wait until it plays signed out.
3. In the backend's environment, from `backend/`, count the clips. This changes nothing:
   `python manage.py queue_visitor_copies`. Compare the size it names with the free space in Supabase Storage: the
   originals stay, so the copies need about as much space again.
4. Note the video and picture addresses of a few old clips while signed out. Queue one clip with
   `python manage.py queue_visitor_copies --apply --limit 1`, check it on the site, then queue the rest with `--apply`.
5. Run the command without `--apply` again until nothing is in progress. `--apply --retry-failed` queues failed clips
   again. If old public files are still to be removed, `--apply` tries those again too; this
   includes files left over when an owner replaced the file of a clip.
6. A clip whose copy keeps failing still gives visitors its original. The count names how many there are. Look at why
   (`copy_error` on the video), and if it cannot be solved, run `--apply --hide-failed`: the original is kept in the
   private bucket only, and visitors see "This video is being prepared." until a later `--retry-failed` succeeds.
7. Open the noted addresses. They must answer an error. Try again an hour later, because a cache may still hold a file
   for a while after it is deleted.

When a copy is accepted, the clip's original moves to the private bucket and its old public files are deleted.

### Showing a clip only after its owner approved it

`REQUIRE_COPY_APPROVAL` is off, and **must stay off until the site has a page where owners look at the copy and approve
it**: there are only the requests below so far. With it on, a finished copy is a draft in the private bucket. Visitors
see "This video is being prepared.", without a video or a still, until the clip's owner approves that copy.

| Request (the clip's owner only, not the admins) | What it does |
|---|---|
| `GET /api/videos/<id>/copy-review/` | The state (`none`, `preparing`, `failed`, `to_approve`, `approved`), the areas to blur with their `version`, and the copy with its `copy_id` and links that expire |
| `PUT /api/videos/<id>/copy-review/` | Changes the areas (`version`, `width`, `height`, `areas`). Withdraws the approval, removes the copy and asks for a new one |
| `POST /api/videos/<id>/copy-review/approve/` | Approves the copy named by `copy_id`, and no other |

Uploading a new file for a clip clears its areas and its approval. Changing only who may see a clip keeps the approval.

**Turning it on hides every existing clip until its owner approves it**, also clips that play today. The steps:

1. Set `REQUIRE_COPY_APPROVAL=true` in the backend's environment and restart it. Note the video and picture addresses of
   a few public clips first. The site no longer shows them, but the addresses themselves work until step 2 is done.
2. From `backend/`, run `python manage.py move_private_media` to see what would move, then again with `--apply`. It
   moves the files of every clip that is not approved to the private bucket. Repeat it if it names failures.
3. Run `python manage.py queue_visitor_copies --apply`, so that clips from before copies existed get one to approve. It
   also deletes public files that are left over.
4. Open the noted addresses. They must answer an error; a cache may still hold a file for about an hour.

Turning it off again shows visitors every finished copy, **also those still waiting for approval**. Make such clips
private first.

## Purging deleted videos

Deleting a video as its owner only hides it. Run
`python manage.py purge_deleted_videos` (from `backend/`) to permanently remove
videos deleted more than 30 days ago: their stored files, then their rows with
the comments, likes, evidence and incident records. It cannot be undone. It is
meant to run daily as a Render cron job, which needs the same environment
variables as the backend service. `--dry-run` only counts what would be purged,
and `--older-than-days N` changes the 30 days (minimum 1). A video whose files
storage will not delete is kept and tried again on the next run.

## Deployment Notes

- Use the Supabase **Transaction Pooler** URL for `DATABASE_URL` (port 6543).
  The Session Pooler on 5432 caps clients at 15 — shared between the web app,
  the desktop worker and every browser — and exceeding it fails every request
  with `EMAXCONNSESSION`. The transaction pooler has no such cap. Prepared statements and server-side cursors are disabled in
  settings to suit it; both are harmless on the session pooler, so the same
  settings work with either URL.
- Keep `SUPABASE_SERVICE_KEY` server-side only.
- Set `CLERK_ISSUER`, and leave `REQUIRE_CLERK_JWT` unset or true: with `DEBUG`
  off it defaults to on, and the server refuses to start with it off or with
  `CLERK_ISSUER` empty rather than accept the unverified `X-Clerk-User-Id`
  header.
- Set `CORS_ALLOWED_ORIGINS` to the deployed frontend origin.
- Migrations run from the start command (see Serving), so a deploy applies them
  before daphne binds the port. Nothing manual is needed on a normal deploy.
- When a release breaks the site or the backend, follow
  [docs/ROLLBACK.md](docs/ROLLBACK.md) to put the last good version back.
- Vercel's Ignored Build Step (`frontend/vercel.json`, `frontend/scripts/vercel-ignore.mjs`)
  never skips a Production build: a release fast-forwards `main` over many
  commits, so the last commit alone says nothing about `frontend/`. A Preview
  build is skipped only when its last commit leaves `frontend/` unchanged (a git
  error builds), and `card-*` branches get no previews.
