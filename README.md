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
- `SUPABASE_EVIDENCE_BUCKET` — private bucket for incident frames, crops and plate pictures,
  default `evidence`. Create it as **private** in Supabase; its objects are
  served only through 15-minute signed URLs, never a public link.
- `INCIDENT_ENCRYPTION_KEYS` — Fernet keys encrypting incident notes,
  other-party details and plates read from a clip, comma-separated, newest first. Generate one with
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
- `REQUIRE_COPY_APPROVAL` — visitors get a clip only after its owner approved the finished copy. **Defaults to on.**
  That hides every clip saved before it: read [Turning the rule on for a site that has clips](#turning-the-rule-on-for-a-site-that-has-clips)
  first. `false` turns it off, which shows visitors every finished copy, approved or not. Making copies then needs
  [a PC that can blur](#what-a-pc-needs-for-blurring).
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

A new public or unlisted clip shows "This video is being prepared.", without a video or a still, until its copy is there
and its owner approved it. **It keeps waiting while no worker is connected, or while the PC cannot blur.** A private clip
gets its copy when it is made public or unlisted. When a copy is accepted, the clip's original moves to the private
bucket and its old public files are deleted.

### Muted voices

The parts of a new clip where people talk are silent in the visitors' copy, and the clip's page lists their times.
Some talk may still be heard. The owner can mute or unmute single parts, add one or turn it off on the clip's page;
each save makes a new copy, and the old one is deleted when it is accepted. The original keeps its sound. Copies made
before this keep theirs until they are made again or the owner turns muting on.

With `REQUIRE_COPY_APPROVAL` on (see below), a new copy is a draft. Once it is made, the old one is removed and
visitors do not see the clip until its owner approves the new one.

**Update the PC first, then deploy:** install the packages
(`pip install -r desktop_worker/analyzer/requirements.txt`), check that `python visitor_copy.py --check` ends with exit
code 0, and start the new worker. The backend gives no copies to a worker that cannot mute voices, so new clips keep
waiting until the PC is updated.


### Showing a clip only after its owner approved it

`REQUIRE_COPY_APPROVAL` is on unless it is set to `false`. The worker looks for faces and plates, blurs them, and hands
in the copy as a draft in the private bucket. Faces and plates are blurred automatically; some may be missed, which is
why the owner looks before anyone else does.

The owner's clips that wait are listed at the top of the Feed under "Waiting for your check"
(`GET /api/videos/waiting-for-check/`). "Check the blurring", there or on the clip's page, opens the checking page
(`frontend/src/blurring/`). It plays the copy with a frame around each blurred area, adds and removes areas for a stretch
of time, and approves the copy. The button on the clip's page shows only for the owner, while there is a copy, one is
being made, or making it failed. The page uses these requests:

| Request (the clip's owner only, not the admins) | What it does |
|---|---|
| `GET /api/videos/<id>/copy-review/` | The state (`none`, `preparing`, `failed`, `to_approve`, `approved`), the areas to blur with their `version`, and the copy with its `copy_id` and links that expire |
| `PUT /api/videos/<id>/copy-review/` | Changes the areas (`version`, `width`, `height`, `areas`). Withdraws the approval, removes the copy and asks for a new one |
| `POST /api/videos/<id>/copy-review/approve/` | Approves the copy named by `copy_id`, and no other |

Uploading a new file for a clip clears its areas and its approval. Changing only who may see a clip keeps the approval.

### What a PC needs for blurring

Without all of this the worker makes no copies, so new clips stay hidden. It is set up once:

- Windows with an **NVIDIA GPU**, and several GB of free memory: finding faces and plates took 4 to 6.6 GB on large
  (1440p and up) clips.
- The [desktop worker](desktop_worker/README.md), built from this version, with `"Analyzer": "python"` and the
  analyzer's environment ([`desktop_worker/analyzer/README.md`](desktop_worker/analyzer/README.md#setup): Python 3.12 and
  `requirements.txt`, which brings ffmpeg).
- A **second** virtualenv for the blur tool: the `numpy` and `opencv-python` versions of `requirements.txt`, then
  `python -m pip install --no-deps -r requirements-blur.txt`.
- CUDA 13's libraries: on `PATH`, or the `torch/lib` folder of a CUDA 13 build of torch.
- Two model files downloaded by hand, with their checksums, as
  [The blur tool](desktop_worker/analyzer/README.md#the-blur-tool) lists them.
- `BlurPython`, `BlurModels` and `BlurCudaLibraries` in the worker's `appsettings.json`. Then restart it and connect.

`python visitor_copy.py --find-areas` on a test clip
([the second command there](desktop_worker/analyzer/README.md#the-visitors-copy)) shows whether the tool works.

### Turning the rule on for a site that has clips

**Releasing this to a site hides every clip until its owner approves it**, also clips that played before. Every command
below runs from `backend/`, in the backend's environment; without `--apply` it changes nothing.

1. Before the release: on the PC, build the new worker and [set it up for blurring](#what-a-pc-needs-for-blurring).
   While signed out, note the video and picture addresses of a few public clips.
2. Release. The backend must not have `REQUIRE_COPY_APPROVAL=false`. The site stops showing unapproved clips at once,
   but **their old addresses keep working until step 3 is done**.
3. Run `python manage.py move_private_media`, then again with `--apply`. It moves the files of every clip that is not
   approved to the private bucket. Repeat it until it names no failure.
4. Run `python manage.py queue_visitor_copies`. Compare the size it names with the free space in Supabase Storage: the
   originals stay, so the copies need about as much space again. Then run it with `--apply`. It queues clips that have no
   copy, replaces unapproved copies that nobody looked over for faces and plates, and deletes public files that are left
   over. Run it again without `--apply` until nothing is in progress; `--apply --retry-failed` queues failed clips again
   (`copy_error` on the video says why one failed).
5. Open the noted addresses. They must answer an error. Try again an hour later, because a cache may still hold a file
   for a while after it is deleted.
6. Connect the worker. Owners find their clips under "Waiting for your check".

To release without turning the rule on yet, set `REQUIRE_COPY_APPROVAL=false` in the backend's environment first.
Turning it off later, or going back to a release from before it was on by default without `REQUIRE_COPY_APPROVAL=true`,
shows visitors every finished copy, **also those still waiting for approval**. Make such clips private first.

With the rule off, a clip from before copies existed keeps playing from the uploaded file until
`queue_visitor_copies --apply` has given it a copy, and one whose copy keeps failing keeps doing so until
`--apply --hide-failed` takes it offline (its original is kept).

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
