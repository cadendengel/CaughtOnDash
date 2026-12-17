# Project knowledge

Durable facts about this codebase: build and test quirks, environment, conventions. Kept by the factory: entries are approved by a person in the Inbox.

## Backend tests run with DEBUG unset (off) and exempt themselves from production checks t...

Backend tests run with DEBUG unset (off) and exempt themselves from production checks through RUNNING_TESTS = 'test' in sys.argv in settings.py; any new fail-closed setting must reuse that exemption or the suite cannot start.

*2026-12-17, from FAC-45, approved in the Inbox.*

## Under `manage.py test`, settings.py replaces DATABASES with in-memory SQLite, so any ch...

Under `manage.py test`, settings.py replaces DATABASES with in-memory SQLite, so any check of Postgres OPTIONS must resolve settings in a subprocess with DATABASE_URL set, as apps/videos/tests_db_pool.py EffectiveConnMaxAgeTests does.

*2026-12-17, from FAC-55, approved in the Inbox.*

## frontend tests mock '@clerk/react' with vi.mock and render <App /> bare; any auth refac...

frontend tests mock '@clerk/react' with vi.mock and render <App /> bare; any auth refactor must keep App working without a wrapping provider or every App-level suite fails.

*2026-12-17, from FAC-57, approved in the Inbox.*

## In backend/apps/videos/views.py the serializers use getattr(obj, 'likes_count', obj.lik...

In backend/apps/videos/views.py the serializers use getattr(obj, 'likes_count', obj.likes.count()), whose default runs a COUNT query even when the annotation exists; check for eager getattr defaults when hunting N+1 queries.

*2026-12-17, from FAC-58, approved in the Inbox.*

## frontend/.npmrc has legacy-peer-deps=true, so peer-dependency mismatches (e.g. @testing...

frontend/.npmrc has legacy-peer-deps=true, so peer-dependency mismatches (e.g. @testing-library/react 14 against React 19) install silently and required peers are not auto-installed; list them explicitly in devDependencies.

*2026-12-17, from FAC-68, approved in the Inbox.*

## frontend/src/App.jsx is one App() component where pages are render* closures over ~45 u...

frontend/src/App.jsx is one App() component where pages are render* closures over ~45 useState maps; the module-level admin helpers at lines ~1937-2028 are unindented but sit inside App's file between closures, so line indentation does not show where App ends (it ends at the final export).

*2026-12-17, from FAC-69, approved in the Inbox.*

## In backend/, `manage.py makemigrations --check --dry-run` (and `manage.py check`) refus...

In backend/, `manage.py makemigrations --check --dry-run` (and `manage.py check`) refuse to start without `DEBUG=True SECRET_KEY=local` in the environment; only `manage.py test` gets a default key. Card verification commands that omit them fail for that reason, not because of a missing migration.

*2026-12-17, from FAC-46, approved in the Inbox.*

## makemigrations --check --dry-run fails locally with 'SECRET_KEY must be set' unless run...

makemigrations --check --dry-run fails locally with 'SECRET_KEY must be set' unless run as DEBUG=True SECRET_KEY=local; manage.py test needs neither.

*2026-12-17, from FAC-46, approved in the Inbox.*

## In caughtondash, `manage.py makemigrations --check --dry-run` (and runserver) need DEBU...

In caughtondash, `manage.py makemigrations --check --dry-run` (and runserver) need DEBUG=True and SECRET_KEY set or settings raise ImproperlyConfigured; card verification commands that omit them fail at that step.

*2026-12-17, from FAC-46, approved in the Inbox.*

## Without VITE_CLERK_PUBLISHABLE_KEY the whole SPA, including the anonymous feed, stays o...

Without VITE_CLERK_PUBLISHABLE_KEY the whole SPA, including the anonymous feed, stays on 'Loading authentication...', so no screen can be checked; test the /ws/analysis/ stream with a WebSocket client (or JS inside a headless Edge page via --remote-debugging-port), since Playwright's bundled Chromium is blocked by Windows Application Control on this machine.

*2026-12-17, from FAC-48, approved in the Inbox.*

## Cards are branched off main while sibling FAC cards keep merging; run `git merge-tree -...

Cards are branched off main while sibling FAC cards keep merging; run `git merge-tree --write-tree origin/main HEAD`, then `git archive <tree> backend` into the run folder and `manage.py test apps` there, because a sibling's test can contradict this card (FAC-46's test expected the Clerk id on the public profile that FAC-50 removes).

*2026-12-17, from FAC-50, approved in the Inbox.*

## QA can show the REQUIRE_CLERK_JWT 401 path live: start a second runserver with REQUIRE_...

QA can show the REQUIRE_CLERK_JWT 401 path live: start a second runserver with REQUIRE_CLERK_JWT=true in the environment (settings.py:254 reads it from os.getenv) next to the dev-fallback server. backend/db.sqlite3 is gitignored, so migrate/runserver keep the QA checkout clean.

*2026-12-17, from FAC-60, approved in the Inbox.*

## With no backend/.env, manage.py migrate and runserver refuse to start (SECRET_KEY must...

With no backend/.env, manage.py migrate and runserver refuse to start (SECRET_KEY must be set when DEBUG is off); set DEBUG=true in the environment for local QA servers.

*2026-12-17, from FAC-57, approved in the Inbox.*

## Running manage.py commands other than test (such as makemigrations --check) in a worktr...

Running manage.py commands other than test (such as makemigrations --check) in a worktree with no .env fails with 'SECRET_KEY must be set'; prefix them with DEBUG=True SECRET_KEY=local.

*2026-12-17, from FAC-62, approved in the Inbox.*

## Under the factory, a worktree has no git identity, so git commit fails with 'Author ide...

Under the factory, a worktree has no git identity, so git commit fails with 'Author identity unknown'. Earlier commits use the owner's GitHub no-reply address (see git log); pass it with git -c user.name/-c user.email for that commit instead of changing config. Also, makemigrations --check and manage.py check need DEBUG=True SECRET_KEY=local (only manage.py test runs without them).

*2026-12-17, from FAC-63, approved in the Inbox.*

## makemigrations --check --dry-run in backend exits 1 on the SECRET_KEY fail-closed guard...

makemigrations --check --dry-run in backend exits 1 on the SECRET_KEY fail-closed guard unless DEBUG=True SECRET_KEY=<local> is set; manage.py test works without them. A local admin for /api/videos/admin/* can be seeded with AdminUser.objects.get_or_create(clerk_user_id=...) in manage.py shell, then called with the X-Clerk-User-Id header.

*2026-12-17, from FAC-61, approved in the Inbox.*

## makemigrations --check --dry-run (and manage.py check) refuse to start without SECRET_K...

makemigrations --check --dry-run (and manage.py check) refuse to start without SECRET_KEY when DEBUG is off (caughtondash/env.py); acceptance criteria that cite the bare command need DEBUG=True SECRET_KEY=local, while manage.py test runs without them.

*2026-12-17, from FAC-63, approved in the Inbox.*

## Every backend manage.py command except `test` (check, makemigrations, runserver, shell)...

Every backend manage.py command except `test` (check, makemigrations, runserver, shell) refuses to start without DEBUG=True and SECRET_KEY set in that command's own environment; put the env vars on each command, since prefixing only the first command of an && chain doesn't carry over.

*2026-12-17, from FAC-162, approved in the Inbox.*

## `manage.py makemigrations --check --dry-run` fails with 'SECRET_KEY must be set' when t...

`manage.py makemigrations --check --dry-run` fails with 'SECRET_KEY must be set' when there is no .env; prefix it with DEBUG=True SECRET_KEY=local (the test command needs neither). Card Verify lines should include the prefix.

*2026-12-17, from FAC-164, approved in the Inbox.*

## On this machine Playwright's bundled Chromium is blocked by Windows Application Control...

On this machine Playwright's bundled Chromium is blocked by Windows Application Control (chrome.dll, 0x11C7), so browser checks can't run. For backend identity cards, replay authFetch's request shape with curl: the dev stub sends the X-Clerk-User-Id header plus the identityPayload body.

*2026-12-17, from FAC-162, approved in the Inbox.*

## Outside `manage.py test`, management commands (including `makemigrations --check --dry-...

Outside `manage.py test`, management commands (including `makemigrations --check --dry-run`) need `DEBUG=True SECRET_KEY=local` or they fail with 'SECRET_KEY must be set'. The worktree also has no git identity: commit with GIT_AUTHOR_*/GIT_COMMITTER_* set to the author on the repo's history.

*2026-12-17, from FAC-166, approved in the Inbox.*

## Signed-in token mode can be tested locally without a Clerk key: generate an RSA key, se...

Signed-in token mode can be tested locally without a Clerk key: generate an RSA key, serve its JWKS at <issuer>/.well-known/jwks.json with python -m http.server, start the backend with CLERK_ISSUER=<that origin> (and REQUIRE_CLERK_JWT=True), then send RS256 tokens with sub/iss/iat/exp and a matching kid; jwt_auth.py accepts plain http.

*2026-12-17, from FAC-163, approved in the Inbox.*

## Signed-in screens can be tested in a real browser without a Clerk key: start Vite with...

Signed-in screens can be tested in a real browser without a Clerk key: start Vite with VITE_DEV_AUTH_USER_ID=qa_user_1 (dev-only stub in frontend/src/devAuth.js) against the local backend with REQUIRE_CLERK_JWT off; QA.md's 'test signed-in screens through Vitest only' is out of date.

*2026-12-17, from FAC-165, approved in the Inbox.*

## Signed-in screens do not need a Clerk key locally: start the Vite dev server with VITE_...

Signed-in screens do not need a Clerk key locally: start the Vite dev server with VITE_DEV_AUTH_USER_ID=dev-qa (see frontend/README.md). QA.md and the workspace card still say these screens can only be tested through the API and Vitest.

*2026-12-17, from FAC-167, approved in the Inbox.*

## Playwright's Chromium is blocked by an Application Control policy on this QA host, so b...

Playwright's Chromium is blocked by an Application Control policy on this QA host, so browser checks can't run; use curl with an Origin header for CORS checks and say so. Also, the card's makemigrations --check command needs DEBUG=True SECRET_KEY=local with no .env.

*2026-12-17, from FAC-166, approved in the Inbox.*

## The card verification line 'DEBUG=True SECRET_KEY=local manage.py check && manage.py ma...

The card verification line 'DEBUG=True SECRET_KEY=local manage.py check && manage.py makemigrations --check --dry-run' fails on makemigrations because the env vars only reach check and settings refuse to start without SECRET_KEY; run makemigrations with DEBUG=True SECRET_KEY=local too.

*2026-12-17, from FAC-168, approved in the Inbox.*

## This worktree has no git user configured; commits fail with 'Author identity unknown' u...

This worktree has no git user configured; commits fail with 'Author identity unknown' unless you pass -c user.name/-c user.email (the repo history uses Caden Dengel <133811430+cadendengel@users.noreply.github.com>).

*2026-12-17, from FAC-169, approved in the Inbox.*

## backend/db.sqlite3 runs in WAL mode: to clone the local DB (e.g. for a base-commit comp...

backend/db.sqlite3 runs in WAL mode: to clone the local DB (e.g. for a base-commit comparison server) use sqlite3's Connection.backup, not cp, or the copy is missing recent rows.

*2026-12-17, from FAC-173, approved in the Inbox.*

## Signed-in screens can be driven in a browser without a Clerk key: run Vite with VITE_DE...

Signed-in screens can be driven in a browser without a Clerk key: run Vite with VITE_DEV_AUTH_USER_ID=<id> (dev-only stub in frontend/src/devAuth.js), and the local backend accepts that id through the X-Clerk-User-Id fallback. The dev server runs under StrictMode, so the sign-in effect, and with it loadFeed, runs twice on start.

*2026-12-17, from FAC-169, approved in the Inbox.*

## manage.py makemigrations --check (and check) refuse to start without SECRET_KEY unless...

manage.py makemigrations --check (and check) refuse to start without SECRET_KEY unless DEBUG is on; only the test runner is exempt. Run them as DEBUG=True SECRET_KEY=local "$BACKEND_PYTHON" manage.py makemigrations --check --dry-run.

*2026-12-17, from FAC-175, approved in the Inbox.*

## CaughtOnDash QA without a Clerk key: the Vite dev server signs in as VITE_DEV_AUTH_USER...

CaughtOnDash QA without a Clerk key: the Vite dev server signs in as VITE_DEV_AUTH_USER_ID (frontend/src/devAuth.js). The local SQLite DB runs in WAL mode, so copy it to another worktree with sqlite3's backup() rather than cp, or the copy misses recent rows. Django test Client in manage.py shell needs HTTP_HOST='localhost' under DEBUG ALLOWED_HOSTS.

*2026-12-17, from FAC-174, approved in the Inbox.*

## Public video URLs in playback_url are not percent-encoded (storage.public_object_url),...

Public video URLs in playback_url are not percent-encoded (storage.public_object_url), so do not parse them with urlsplit/unquote to recover object paths: filenames containing ?, # or %XX come out wrong.

*2026-12-17, from FAC-175, approved in the Inbox.*

## In frontend Vitest tests that render App, mock Clerk's useAuth with one stable getToken...

In frontend Vitest tests that render App, mock Clerk's useAuth with one stable getToken function. allVideos.test.jsx returns a new one each render, which makes the Admin page reload its moderation queue in a loop (the source of its act() warnings).

*2026-12-17, from FAC-177, approved in the Inbox.*

## `manage.py makemigrations --check --dry-run` and `manage.py check` refuse to start with...

`manage.py makemigrations --check --dry-run` and `manage.py check` refuse to start without a .env unless run with `DEBUG=True SECRET_KEY=local`; `manage.py test` needs neither.

*2026-12-17, from FAC-176, approved in the Inbox.*

## Signed-in screens can be driven in a browser locally without a Clerk key: start Vite wi...

Signed-in screens can be driven in a browser locally without a Clerk key: start Vite with VITE_DEV_AUTH_USER_ID=<id> (src/devAuth.js), and the local backend accepts it through X-Clerk-User-Id; make the id an admin with AdminUser.objects.create(clerk_user_id=<id>) in manage.py shell.

*2026-12-17, from FAC-177, approved in the Inbox.*

## In caughtondash QA, `manage.py shell < script.py` breaks on blank lines inside blocks;...

In caughtondash QA, `manage.py shell < script.py` breaks on blank lines inside blocks; use `manage.py shell -c "$(cat script.py)"`. Writing incident rows (IncidentReport/OtherParty) locally needs a throwaway INCIDENT_ENCRYPTION_KEYS (a Fernet key), and makemigrations/runserver need DEBUG=True SECRET_KEY=<any>; only `manage.py test` runs without them.

*2026-12-17, from FAC-176, approved in the Inbox.*

## In a factory worktree (no .env), `manage.py makemigrations --check --dry-run` and `mana...

In a factory worktree (no .env), `manage.py makemigrations --check --dry-run` and `manage.py check` fail with 'SECRET_KEY must be set when DEBUG is off' although `manage.py test` passes; prefix them with DEBUG=True SECRET_KEY=local.

*2026-12-17, from FAC-179, approved in the Inbox.*

## main's branch protection requires CI jobs by their display names (for example 'Frontend...

main's branch protection requires CI jobs by their display names (for example 'Frontend (tests and build)'). Renaming a job's `name:` in .github/workflows/ci.yml blocks merges to main until a person updates the required checks, so keep job names or list that update as a production step.

*2026-12-17, from FAC-178, approved in the Inbox.*

## QA can drive signed-in and admin screens locally without a Clerk key: start the fronten...

QA can drive signed-in and admin screens locally without a Clerk key: start the frontend with VITE_DEV_AUTH_USER_ID=qa_admin_1 (a dev-server-only stub in src/devAuth.js) and create AdminUser(clerk_user_id='qa_admin_1') in the SQLite database; the backend accepts the X-Clerk-User-Id fallback while REQUIRE_CLERK_JWT is off.

*2026-12-17, from FAC-178, approved in the Inbox.*

## Factory worktrees for caughtondash have no git user.name/email configured, so git commi...

Factory worktrees for caughtondash have no git user.name/email configured, so git commit fails with 'Author identity unknown'. Set GIT_AUTHOR_NAME/EMAIL and GIT_COMMITTER_NAME/EMAIL per command to the identity on existing commits (git log -1 --format='%an <%ae>') instead of editing git config.

*2026-12-17, from FAC-180, approved in the Inbox.*

## In a worktree with no .env, `manage.py makemigrations --check --dry-run` fails with 'SE...

In a worktree with no .env, `manage.py makemigrations --check --dry-run` fails with 'SECRET_KEY must be set' unless it too gets `DEBUG=True SECRET_KEY=local`; the chained command in cards and FACTORY.md sets them only for `check`.

*2026-12-17, from FAC-181, approved in the Inbox.*

## With no .env, `manage.py makemigrations --check --dry-run` refuses to start (SECRET_KEY...

With no .env, `manage.py makemigrations --check --dry-run` refuses to start (SECRET_KEY must be set when DEBUG is off). Prefix it with `DEBUG=True SECRET_KEY=local`, as for `manage.py check`; in a `&&` chain the prefix on `check` does not carry over. Card Verify commands and FACTORY.md should include the prefix.

*2026-12-17, from FAC-181, approved in the Inbox.*

## Without a .env, `manage.py makemigrations --check --dry-run` (and other non-test manage...

Without a .env, `manage.py makemigrations --check --dry-run` (and other non-test manage.py commands) fails with 'SECRET_KEY must be set'; prefix it with DEBUG=True SECRET_KEY=local, including in card Verify commands.

*2026-12-17, from FAC-179, approved in the Inbox.*

## For QA without a Clerk key, start Vite with VITE_DEV_AUTH_USER_ID=qa_user_1 (dev server...

For QA without a Clerk key, start Vite with VITE_DEV_AUTH_USER_ID=qa_user_1 (dev server only, see README) to see signed-in screens such as the Feed page in a browser; without it the app stays on 'Loading authentication…'.

*2026-12-17, from FAC-179, approved in the Inbox.*

## QA can drive signed-in screens without a Clerk key: start Vite with VITE_DEV_AUTH_USER_...

QA can drive signed-in screens without a Clerk key: start Vite with VITE_DEV_AUTH_USER_ID=<some id> (dev server only, see frontend/src/devAuth.js); the backend accepts it through the X-Clerk-User-Id fallback. Use an id that owns no seeded videos, because sign-in bootstraps a profile for it. Also, the autoqa host guard rejects any command that contains example.com, even in seed data; use a .test domain.

*2026-12-17, from FAC-182, approved in the Inbox.*

## Factory cards for caughtondash may be written against main while worktrees branch from...

Factory cards for caughtondash may be written against main while worktrees branch from origin/dev, which is well ahead (e.g. formatTimestamp already moved to src/time.js, App.jsx 3032 vs 2861 lines); re-check line numbers and any `git diff main...HEAD` acceptance commands against origin/dev.

*2026-12-17, from FAC-186, approved in the Inbox.*

## Builder worktrees may have no git user configured, so `git commit` fails with 'Author i...

Builder worktrees may have no git user configured, so `git commit` fails with 'Author identity unknown'. Commit with `git -c user.name=... -c user.email=... commit` using the author on recent `git log` entries; do not change git config.

*2026-12-17, from FAC-185, approved in the Inbox.*

## Factory worktrees for caughtondash have no git user.name/email configured, so git commi...

Factory worktrees for caughtondash have no git user.name/email configured, so git commit fails with 'Author identity unknown'; set GIT_AUTHOR_NAME/EMAIL and GIT_COMMITTER_NAME/EMAIL per command to the author used in git log rather than changing git config.

*2026-12-17, from FAC-187, approved in the Inbox.*

## The factory worktree has no git user.name/user.email, so git commit fails with 'Author...

The factory worktree has no git user.name/user.email, so git commit fails with 'Author identity unknown'; commit with git -c user.name=... -c user.email=<the repo's existing author noreply address> instead of changing the git config.

*2026-12-17, from FAC-186, approved in the Inbox.*

## Locally, `main` lags `origin/dev`, so the card's `git diff main...HEAD -- src/__tests__...

Locally, `main` lags `origin/dev`, so the card's `git diff main...HEAD -- src/__tests__` check lists dev's test changes; compare against `origin/dev...HEAD` to see only this branch. Also, in the frontend, `npx eslint` fails with ERR_MODULE_NOT_FOUND @eslint/js until `npm ci` has run in the worktree.

*2026-12-17, from FAC-192, approved in the Inbox.*

## In frontend tests, App's sign-in effect (syncProfile -> loadCurrentUserSummary -> loadF...

In frontend tests, App's sign-in effect (syncProfile -> loadCurrentUserSummary -> loadFeed) cannot be cancelled. An App left mounted after a test keeps calling the next test's globalThis.fetch mock, and authFetch reads getDevAuthUserId() at call time, so leaked calls take the next test's env. To check for leaks, insert a probe test that installs a fresh fetch mock, waits about 150ms and asserts no calls arrived.

*2026-12-17, from FAC-241, approved in the Inbox.*

## Tailwind v4 in frontend/ finds its sources through .gitignore: a `git archive` copy out...

Tailwind v4 in frontend/ finds its sources through .gitignore: a `git archive` copy outside a git repo builds CSS of 74.6 kB instead of 41.5 kB. Before comparing build sizes across copies, git init the copy and add a .gitignore with node_modules/ and dist/.

*2026-12-17, from FAC-185, approved in the Inbox.*

## Signed-in screens can be tested in a real browser without a Clerk key: start Vite with...

Signed-in screens can be tested in a real browser without a Clerk key: start Vite with VITE_DEV_AUTH_USER_ID=<id> (dev sign-in stub, main.jsx skips ClerkProvider). Live /ws/analysis/ broadcasts can be triggered locally by starting runserver with WORKER_API_TOKEN set and POSTing to /api/videos/worker/jobs/<id>/claim|progress|complete/ with that Bearer token; incident saves need a local INCIDENT_ENCRYPTION_KEYS (any Fernet key).

*2026-12-17, from FAC-187, approved in the Inbox.*

## Signed-in screens can be driven in the browser without Clerk: start Vite with VITE_DEV_...

Signed-in screens can be driven in the browser without Clerk: start Vite with VITE_DEV_AUTH_USER_ID=<id> (dev stub, FAC-57) and add an AdminUser row for an admin id. Playwright's Chromium is blocked by Application Control, so drive system Chrome over CDP. When comparing Tailwind CSS between builds, build both from the same kind of folder (git checkout vs extracted archive): outside git, Tailwind v4 scans extra files and the CSS bloats.

*2026-12-17, from FAC-186, approved in the Inbox.*

## In factory QA checkouts the local 'main' ref can be stale; card criteria written as 'ma...

In factory QA checkouts the local 'main' ref can be stale; card criteria written as 'main...HEAD' should be checked against origin/dev, which is the card's real base, or merged cards show up as this card's changes.

*2026-12-17, from FAC-186, approved in the Inbox.*

## Factory worktrees have no git user identity configured; commit with -c user.name="Caden...

Factory worktrees have no git user identity configured; commit with -c user.name="Caden Dengel" -c user.email=<the noreply address used on existing commits> rather than changing git config. Local main is stale, so compare against origin/dev (the card base) instead of main.

*2026-12-17, from FAC-188, approved in the Inbox.*

## In factory worktrees the local main ref can be behind, so a Verify command using main.....

In factory worktrees the local main ref can be behind, so a Verify command using main...HEAD lists files the card never changed; compare against the card's real base (origin/dev) instead.

*2026-12-17, from FAC-189, approved in the Inbox.*

## QA can drive signed-in CaughtOnDash screens in a real browser without a Clerk key: run...

QA can drive signed-in CaughtOnDash screens in a real browser without a Clerk key: run the Vite dev server with VITE_DEV_AUTH_USER_ID=qa_user_1 against the local backend (REQUIRE_CLERK_JWT off). QA.md still says to fall back to Vitest only. On Windows, stopping the npx vite shell leaves node vite.js listening, so free the port by stopping that process.

*2026-12-17, from FAC-188, approved in the Inbox.*

## QA can drive signed-in CaughtOnDash screens without a Clerk key: run the Vite dev serve...

QA can drive signed-in CaughtOnDash screens without a Clerk key: run the Vite dev server with VITE_DEV_AUTH_USER_ID=<id> (src/devAuth.js) against the local backend (REQUIRE_CLERK_JWT off) and add AdminUser(clerk_user_id=<id>) in manage.py shell for admin screens. The autoqa host guard rejects even fake non-local URLs, such as example.invalid in seed data; use localhost URLs for playback_url.

*2026-12-17, from FAC-190, approved in the Inbox.*

## Signed-in screens can be driven in a browser without a Clerk key: start Vite with VITE_...

Signed-in screens can be driven in a browser without a Clerk key: start Vite with VITE_DEV_AUTH_USER_ID=qa_user_1 (dev server only, src/devAuth.js); make that user admin locally with AdminUser.objects.get_or_create(clerk_user_id='qa_user_1'). A dead backend shows the 'unavailable' reconnecting card, not 'Couldn’t load the feed'; that needs a non-503 error response such as a 500.

*2026-12-17, from FAC-189, approved in the Inbox.*

## QA can test CaughtOnDash's signed-in and admin screens in a real browser without a Cler...

QA can test CaughtOnDash's signed-in and admin screens in a real browser without a Clerk key: start Vite dev with VITE_DEV_AUTH_USER_ID=<id> (backend DEBUG=True with REQUIRE_CLERK_JWT off and CORS_ALLOWED_ORIGINS set to the Vite origin), and make that id an admin with AdminUser.objects.create(clerk_user_id=<id>, is_active=True) in manage.py shell. QA.md's 'API and Vitest only' fallback is not needed.

*2026-12-17, from FAC-192, approved in the Inbox.*

## In caughtondash, run the seed script with `manage.py shell -c "exec(open(path).read())"...

In caughtondash, run the seed script with `manage.py shell -c "exec(open(path).read())"`; piping a file into `manage.py shell` runs it line by line and a for loop followed by another statement fails with SyntaxError. Playwright MCP can only save screenshots under the checkout's ignored .playwright-mcp folder, so save them there, move them to the run folder, then delete the folder.

*2026-12-17, from FAC-189, approved in the Inbox.*

## QA can drive signed-in CaughtOnDash screens without a Clerk key: start Vite with VITE_D...

QA can drive signed-in CaughtOnDash screens without a Clerk key: start Vite with VITE_DEV_AUTH_USER_ID=<id> (dev server only, see frontend/src/devAuth.js), and add an AdminUser row through manage.py shell for admin screens. Requests reach the backend through the X-Clerk-User-Id fallback.

*2026-12-17, from FAC-190, approved in the Inbox.*

## Frontend: run `npm ci` before `npx eslint`, otherwise eslint fails with 'Cannot find pa...

Frontend: run `npm ci` before `npx eslint`, otherwise eslint fails with 'Cannot find package @eslint/js'. `npx eslint src/App.jsx` already reports one error on dev (an unused GHOST_BTN_ACTIVE import), so lint only the files you changed.

*2026-12-17, from FAC-191, approved in the Inbox.*

## Signed-in screens can be driven locally without Clerk: start Vite with VITE_DEV_AUTH_US...

Signed-in screens can be driven locally without Clerk: start Vite with VITE_DEV_AUTH_USER_ID=qa_user_1 (dev server only), the backend with REQUIRE_CLERK_JWT off, and add an AdminUser row in SQLite for admin screens. Live socket updates need the backend under daphne (python -m daphne caughtondash.asgi:application), not runserver; a local WORKER_API_TOKEN lets a worker claim call push one.

*2026-12-17, from FAC-191, approved in the Inbox.*

## In CaughtOnDash QA, a non-GET to a live runserver without a CSRF cookie and header pair...

In CaughtOnDash QA, a non-GET to a live runserver without a CSRF cookie and header pair answers 403 before the view's 405; send Cookie csrftoken=X with X-CSRFToken: X and a same-origin Referer to see the view's real method answer.

*2026-12-17, from FAC-50, approved in the Inbox.*

## The QA checkout uses core.autocrlf=true, so backend text files are checked out with Win...

The QA checkout uses core.autocrlf=true, so backend text files are checked out with Windows line endings. A card's Verify that diffs `git show` output against a working file fails on line endings alone: compare git blobs, or strip the carriage returns first.

*2026-12-17, from FAC-184, approved in the Inbox.*

## manage.py makemigrations (not only check) needs DEBUG=True SECRET_KEY=local outside tes...

manage.py makemigrations (not only check) needs DEBUG=True SECRET_KEY=local outside tests, or settings raise ImproperlyConfigured; the factory worktree also has no git user.name/email, so commits need -c user.name/user.email taken from the repo history.

*2026-12-17, from FAC-170, approved in the Inbox.*

## QA's only signed-in browser mode is Vite with VITE_DEV_AUTH_USER_ID=<id> (no Clerk key...

QA's only signed-in browser mode is Vite with VITE_DEV_AUTH_USER_ID=<id> (no Clerk key needed). Since dev's store.py change the backend ignores a body clerk_user_id, so that dev stub's X-Clerk-User-Id header (api.js) is the only thing identifying a dev sign-in locally. Make the user an admin with manage.py create_admin --clerk-user-id <id>. Video.tags is NOT NULL.

*2026-12-17, from FAC-163, approved in the Inbox.*

## In QA the app's sign-in can be stubbed: start Vite with VITE_DEV_AUTH_USER_ID=<id> (fro...

In QA the app's sign-in can be stubbed: start Vite with VITE_DEV_AUTH_USER_ID=<id> (frontend/src/devAuth.js, dev server only) and the backend accepts that id through its X-Clerk-User-Id fallback, so signed-in screens can be driven in a browser without a Clerk key. Card Verify lines that run makemigrations need DEBUG=True SECRET_KEY=local, or the settings refuse to start.

*2026-12-17, from FAC-170, approved in the Inbox.*

## QA can drive signed-in screens locally without a Clerk key: start Vite dev with VITE_DE...

QA can drive signed-in screens locally without a Clerk key: start Vite dev with VITE_DEV_AUTH_USER_ID=<id> (dev server only) and create AdminUser(clerk_user_id=<id>) via manage.py shell for admin screens; the backend accepts the X-Clerk-User-Id fallback while REQUIRE_CLERK_JWT is off.

*2026-12-17, from FAC-192, approved in the Inbox.*

## In factory worktrees local main can be far behind origin/dev, so a criterion using `git...

In factory worktrees local main can be far behind origin/dev, so a criterion using `git diff main...HEAD` lists files the branch never changed; compare against origin/dev instead.

*2026-12-17, from FAC-193, approved in the Inbox.*

## Signed-in screens can be tested in a browser without a Clerk key: run the Vite dev serv...

Signed-in screens can be tested in a browser without a Clerk key: run the Vite dev server with VITE_DEV_AUTH_USER_ID=<id>, make that id an admin with AdminUser.objects.get_or_create(clerk_user_id=<id>) in manage.py shell, and add http://localhost:<frontend port> to the backend's CORS_ALLOWED_ORIGINS. Vite refuses a second dev server from the same checkout (vite:command-lock), so serve another user from a `git archive` copy that links to the checkout's node_modules.

*2026-12-17, from FAC-193, approved in the Inbox.*

## Card file:line references in caughtondash can lag behind refactors (e.g. _serialize_vid...

Card file:line references in caughtondash can lag behind refactors (e.g. _serialize_video_row was replaced by apps/videos/serializers.serialize_video, which goes through Video.to_dict); grep for the function before planning against cited lines.

*2026-12-17, from FAC-171, approved in the Inbox.*

## makemigrations --check --dry-run must run with DEBUG=True SECRET_KEY=local, as manage.p...

makemigrations --check --dry-run must run with DEBUG=True SECRET_KEY=local, as manage.py check does: without them settings refuse to start (SECRET_KEY must be set when DEBUG is off), although manage.py test runs fine without them.

*2026-12-17, from FAC-171, approved in the Inbox.*

## Uploads and signed links can be tested end to end locally: run a tiny HTTP stand-in for...

Uploads and signed links can be tested end to end locally: run a tiny HTTP stand-in for Supabase Storage (upload POST /storage/v1/object/{bucket}/{path}, batch sign POST /storage/v1/object/sign/{bucket}, delete DELETE /storage/v1/object/{bucket}) and start the backend with SUPABASE_URL pointing at it and any SUPABASE_SERVICE_KEY; storage.py reads these once at import, so restart the server after changing them. The anonymous /ws/analysis/ socket can be opened from the Playwright page even though the app itself cannot render without a Clerk key.

*2026-12-17, from FAC-171, approved in the Inbox.*

## Local tests run on SQLite, which ignores CharField and URLField max_length, while produ...

Local tests run on SQLite, which ignores CharField and URLField max_length, while production PostgreSQL enforces it; Video.playback_url and thumbnail_url hold only 200 characters, so code that builds storage URLs from user file names needs an explicit length check and test.

*2026-12-17, from FAC-172, approved in the Inbox.*

## QA has no saved credential and no Clerk dev key for caughtondash, so video access check...

QA has no saved credential and no Clerk dev key for caughtondash, so video access checks run through the API with X-Clerk-User-Id; seed ready videos and AdminUser rows with manage.py shell, because upload needs Supabase. Locally the 8 apps.incidents.tests_photos tests fail because Windows Application Control blocks _pillow_heif; CI runs them fine.

*2026-12-17, from FAC-208, approved in the Inbox.*

## Signed-in screens can be driven locally without a Clerk key: start Vite with VITE_DEV_A...

Signed-in screens can be driven locally without a Clerk key: start Vite with VITE_DEV_AUTH_USER_ID=<id> (dev server only) against a backend with REQUIRE_CLERK_JWT off; only one Vite dev server can run per frontend folder, so switch identities by restarting it.

*2026-12-17, from FAC-207, approved in the Inbox.*

## Local and QA tests run on SQLite, which does not enforce CharField max_length, while pr...

Local and QA tests run on SQLite, which does not enforce CharField max_length, while production is PostgreSQL: views that save request strings need an explicit length limit, and their tests must assert the stored length.

*2026-12-17, from FAC-234, approved in the Inbox.*

## QA here has no PostgreSQL and no Clerk key: to test the length limits, run Video.clean_...

QA here has no PostgreSQL and no Clerk key: to test the length limits, run Video.clean_fields on the saved rows against a 256-character control row. To check a signed-in screen in a real browser, dynamic-import the component from the Vite dev server (/src/...jsx with /node_modules/.vite/deps/react-dom_client.js) and render it into the page. The Playwright MCP writes .playwright-mcp/ into the checkout root (gitignored): move it out, and delete backend/db.sqlite3 along with its -wal and -shm files before finishing.

*2026-12-17, from FAC-234, approved in the Inbox.*

## Local runserver on this machine answers each request in about 6 seconds, so a 20-reques...

Local runserver on this machine answers each request in about 6 seconds, so a 20-request API probe takes over 2 minutes: run probe scripts in the background or with a longer timeout.

*2026-12-17, from FAC-237, approved in the Inbox.*
