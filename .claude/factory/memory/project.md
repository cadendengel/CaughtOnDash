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

## In frontend/src/App.jsx, useAppUser (dev mode) returns a new user object on every rende...

In frontend/src/App.jsx, useAppUser (dev mode) returns a new user object on every render, and several Vitest Clerk mocks return a new getToken on every render, which makes authFetch new too. An effect that lists user, authFetch or a loader as a dependency can therefore rerun on every render: depend on user?.id and call the loaders through useEffectEvent.

*2026-12-18, from FAC-286, approved in the Inbox.*

## QA can test uploads end to end without Supabase: point SUPABASE_URL at a small local HT...

QA can test uploads end to end without Supabase: point SUPABASE_URL at a small local HTTP server with any SUPABASE_SERVICE_KEY, and set VITE_DEV_AUTH_USER_ID=qa_user_1 under the Vite dev server to use signed-in screens without Clerk. QA.md says neither is possible.

*2026-12-18, from FAC-263, approved in the Inbox.*

## QA's host guard denies the Clerk development host even though a pk_test_ key is set. To...

QA's host guard denies the Clerk development host even though a pk_test_ key is set. To test signed-in screens in a browser, unset VITE_CLERK_PUBLISHABLE_KEY and start Vite with VITE_DEV_AUTH_USER_ID=qa_user_1 and VITE_API_BASE pointing at the local backend: the dev sign-in stub renders the app without Clerk. Other names and emails can be tested by rewriting the served /src/devAuth.js with a Playwright route, without touching the checkout.

*2026-12-18, from FAC-260, approved in the Inbox.*

## App.jsx tests whose @clerk/react mock returns a new getToken on every render loop forev...

App.jsx tests whose @clerk/react mock returns a new getToken on every render loop forever on the Admin page, because useAdminQueues refetches whenever authFetch changes; keep getToken stable or leave /api/videos/admin/* unanswered.

*2026-12-18, from FAC-286, approved in the Inbox.*

## QA can drive signed-in screens in a browser without Clerk: start Vite with VITE_DEV_AUT...

QA can drive signed-in screens in a browser without Clerk: start Vite with VITE_DEV_AUTH_USER_ID=qa_user_1 and VITE_API_BASE set to the local backend, and put the Vite origin in the backend's CORS_ALLOWED_ORIGINS. Live analysis updates also work under runserver: set a local WORKER_API_TOKEN and call /api/videos/worker/jobs/<id>/claim/ and /progress/.

*2026-12-18, from FAC-292, approved in the Inbox.*

## Uploads, deletes and visibility moves can be tested end to end without Supabase: run a...

Uploads, deletes and visibility moves can be tested end to end without Supabase: run a small local HTTP server that answers /storage/v1/object/* and start the backend with SUPABASE_URL=http://localhost:<port>, a fake SUPABASE_SERVICE_KEY and SUPABASE_PRIVATE_VIDEO_BUCKET set. Identify callers with X-Clerk-User-Id and add an AdminUser row for admin routes.

*2026-12-18, from FAC-299, approved in the Inbox.*

## Clerk sign-up on the development instance shows a Cloudflare human check, so QA cannot...

Clerk sign-up on the development instance shows a Cloudflare human check, so QA cannot create +clerk_test accounts unattended. To test signed-in screens with Clerk's real hooks, start Vite with the made-up key pk_test_Y2xlcmsucWEudGVzdCQ= (host clerk.qa.test) and answer that host with Playwright routes: the real clerk-js bundle plus a small mocked client/sessions API. Map the JWT sub to X-Clerk-User-Id for the local backend. Vite also refuses a second dev server for the same folder unless you pass --bypass-lock.

*2026-12-18, from FAC-286, approved in the Inbox.*

## Signed-in screens can be driven in a real browser without Clerk: start Vite with VITE_D...

Signed-in screens can be driven in a real browser without Clerk: start Vite with VITE_DEV_AUTH_USER_ID=<id> (frontend/src/devAuth.js) against the local backend. Uploads work end to end if SUPABASE_URL points at a small local HTTP server that answers 200 to /storage/v1/object/* and SUPABASE_SERVICE_KEY is any dummy value. Public uploads appear in every user's feed at once, so use a private upload on a database with no visible videos to get a really empty feed.

*2026-12-18, from FAC-304, approved in the Inbox.*

## Signed-in screens can be tested in a browser without a Clerk key: start the Vite dev se...

Signed-in screens can be tested in a browser without a Clerk key: start the Vite dev server with VITE_DEV_AUTH_USER_ID=qa_user_1 and VITE_API_BASE set to the local backend, and create an AdminUser row with that clerk_user_id in SQLite to open the Admin page. Vite allows only one dev server per checkout, so switch roles through the database instead of starting a second server. On Windows, stopping the background task leaves the Vite node process listening, so end it by PID.

*2026-12-18, from FAC-306, approved in the Inbox.*

## To QA signed-in screens without a Clerk key, start Vite from frontend/ with VITE_DEV_AU...

To QA signed-in screens without a Clerk key, start Vite from frontend/ with VITE_DEV_AUTH_USER_ID=qa_admin_1 and VITE_API_BASE set to the local backend, and add an AdminUser row for qa_admin_1 in the local SQLite database. The whole app, including Admin, then works in a browser, although QA.md says signed-in screens cannot be rendered.

*2026-12-18, from FAC-303, approved in the Inbox.*

## To QA a management command such as sync_profiles_from_clerk without Clerk, run a driver...

To QA a management command such as sync_profiles_from_clerk without Clerk, run a driver from backend/ that sets DEBUG=True and SECRET_KEY, points DATABASES NAME at a sqlite file in the run folder, migrates, and patches the module's requests.get. To compare with the base, load `git show origin/dev:<path>` from the run folder with importlib. A script outside manage.py needs DEBUG=True SECRET_KEY=... or settings refuse to start.

*2026-12-18, from FAC-318, approved in the Inbox.*

## To test CaughtOnDash uploads in a real browser locally, run a tiny HTTP stub as SUPABAS...

To test CaughtOnDash uploads in a real browser locally, run a tiny HTTP stub as SUPABASE_URL (it accepts any upload and answers sign requests with paths), together with VITE_DEV_AUTH_USER_ID on the Vite dev server: real uploads then succeed against SQLite with no Supabase or Clerk.

*2026-12-18, from FAC-307, approved in the Inbox.*

## To test signed-in screens with account switching in a real browser without Clerk, copy...

To test signed-in screens with account switching in a real browser without Clerk, copy frontend/ to the run folder, junction node_modules, and run Vite with a config that aliases '@clerk/react' to a small stand-in (useSyncExternalStore user, fetch wrapper adding X-Clerk-User-Id); the local backend accepts that header while REQUIRE_CLERK_JWT is off. The Clerk dev host itself is denied by the QA host guard.

*2026-12-18, from FAC-319, approved in the Inbox.*

## The frontend's signed-in screens can be driven in a real browser without a Clerk key: s...

The frontend's signed-in screens can be driven in a real browser without a Clerk key: start Vite with VITE_DEV_AUTH_USER_ID=qa_user_1 (works on the dev server only, see frontend/src/devAuth.js) alongside the local runserver. Videos can be seeded via POST /api/videos/upload-url/ (works without Supabase) and then set to status='ready' in manage.py shell so they appear in search and the feed.

*2026-12-18, from FAC-320, approved in the Inbox.*

## With no saved Clerk credential, signed-in screens can still be driven in a browser: sta...

With no saved Clerk credential, signed-in screens can still be driven in a browser: start Vite with VITE_DEV_AUTH_USER_ID=qa_user_1 (frontend/src/devAuth.js, dev server only) and the local backend with REQUIRE_CLERK_JWT off. Seed public, ready Video rows with manage.py shell; db.sqlite3 and .playwright-mcp are gitignored, so the checkout stays clean.

*2026-12-18, from FAC-321, approved in the Inbox.*

## In the factory worktree the shell can already be inside frontend/ after an earlier cd....

In the factory worktree the shell can already be inside frontend/ after an earlier cd. Run npm and vitest from the current folder, and run `npm ci` first because a fresh worktree has no node_modules.

*2026-12-18, from FAC-324, approved in the Inbox.*

## Local QA without Clerk: start Vite with VITE_DEV_AUTH_USER_ID=qa_user_1 to sign in, and...

Local QA without Clerk: start Vite with VITE_DEV_AUTH_USER_ID=qa_user_1 to sign in, and add public videos with manage.py shell (Video with status='ready', visibility='public', approval_status='approved'). Give playback_url a localhost address: the autoqa host guard blocks example.invalid. Playwright MCP saves screenshots only under the checkout, in the ignored .playwright-mcp/ folder; move them to the run folder afterwards. Stopping the vite background task leaves node listening on the port, so kill it by port.

*2026-12-18, from FAC-325, approved in the Inbox.*

## Local QA of live analysis updates: InMemoryChannelLayer means only requests to the runn...

Local QA of live analysis updates: InMemoryChannelLayer means only requests to the running server broadcast. Use the worker API (/api/videos/worker/jobs/<id>/approval, claim, progress, fail) with WORKER_API_TOKEN set in the backend's environment, not manage.py shell. Seed with a thumbnail_url on localhost, because the host guard blocks other hosts such as example.invalid.

*2026-12-18, from FAC-367, approved in the Inbox.*

## The app's own soft delete is DELETE /api/videos/<id>/manage/ (csrf_exempt). DELETE /api...

The app's own soft delete is DELETE /api/videos/<id>/manage/ (csrf_exempt). DELETE /api/videos/<id>/ hits the CSRF-protected detail route and answers a 403 HTML page. The host guard also rejects non-local URLs even in mock return values: use http://localhost/... placeholders in probe scripts.

*2026-12-18, from FAC-369, approved in the Inbox.*

## To QA the video upload endpoint locally without Supabase, start runserver from a script...

To QA the video upload endpoint locally without Supabase, start runserver from a script outside the repo that runs django.setup() and replaces apps.videos.views.upload_bytes_to_supabase with a stub returning a URL. Public-visibility uploads then answer 200 and the rest of upload_file_view (evidence record, claim reset, analysis run) runs for real.

*2026-12-18, from FAC-366, approved in the Inbox.*

## Playwright MCP may only write screenshots inside the checkout's .playwright-mcp folder...

Playwright MCP may only write screenshots inside the checkout's .playwright-mcp folder (which is gitignored); save shots there and move them to the run folder afterwards, or the screenshot is refused.

*2026-12-18, from FAC-372, approved in the Inbox.*

## To test admin-only card actions locally, run `AdminUser.objects.get_or_create(clerk_use...

To test admin-only card actions locally, run `AdminUser.objects.get_or_create(clerk_user_id='<dev auth id>')` in the backend's manage.py shell, then reload the app: /api/auth/me/ then reports is_admin and cards show Start analysis/Skip for pending_review videos.

*2026-12-18, from FAC-368, approved in the Inbox.*

## `git diff origin/dev` on a card branch can list unrelated frontend files when dev moved...

`git diff origin/dev` on a card branch can list unrelated frontend files when dev moved on after the branch's base (for example, dd45608 FAC-368). Use `git diff HEAD~1` or `git diff $(git merge-base HEAD origin/dev)` to see the card's real change. Worker-socket checks can run against the local SQLite through `manage.py shell -c "exec(open(path).read())"` with channels' WebsocketCommunicator; piping a script into `manage.py shell` breaks on multi-line functions.

*2026-12-18, from FAC-376, approved in the Inbox.*

## Vite holds a per-project command lock, so a second dev server from the same checkout fa...

Vite holds a per-project command lock, so a second dev server from the same checkout fails to start. To get a real 401 from upload-url, run a second backend with DEBUG=True REQUIRE_CLERK_JWT=True (allowed with an empty CLERK_ISSUER under DEBUG) and forward the request to it with Playwright route.fetch. Also, the Vite child process can outlive TaskStop: kill whatever is listening on the port.

*2026-12-18, from FAC-377, approved in the Inbox.*

## The autoqa host guard refuses any command containing the literal Clerk dev hostname (e....

The autoqa host guard refuses any command containing the literal Clerk dev hostname (e.g. CLERK_ISSUER=https://example.clerk.accounts.dev in AC text); for manage.py check use a local placeholder issuer (it is never contacted), and pass matrix init/set-many JSON from a file in the run folder rather than a heredoc.

*2026-12-18, from FAC-374, approved in the Inbox.*

## Local seeded videos have no media (no Supabase), so a feed-card play that would fire PO...

Local seeded videos have no media (no Supabase), so a feed-card play that would fire POST /api/videos/<id>/view/ cannot be driven in the browser; test /view/ through the API and the detail page through /?video=<id> with VITE_DEV_AUTH_USER_ID set.

*2026-12-18, from FAC-375, approved in the Inbox.*

## Production HTTP runs through Django's ASGI handler under daphne (daphne is also in INST...

Production HTTP runs through Django's ASGI handler under daphne (daphne is also in INSTALLED_APPS, so runserver is ASGI). In Django 5.2 a streaming response with a sync iterator, including FileResponse, is read whole with sync_to_async(list), so file downloads need an async iterator, and tests for them should use django.test.AsyncClient.

*2026-12-18, from FAC-426, approved in the Inbox.*

## The report screen can be driven locally without Clerk: run Vite with VITE_DEV_AUTH_USER...

The report screen can be driven locally without Clerk: run Vite with VITE_DEV_AUTH_USER_ID=qa_user_1 and VITE_API_BASE pointing at the local backend, seed EvidenceArtifact rows with `manage.py shell -c "exec(open(path).read())"` (piping a script into `manage.py shell` fails on indentation), and open /?video=<id> then 'Incident report'. Playwright MCP file uploads only accept files under the checkout's git-ignored .playwright-mcp/ folder.

*2026-12-18, from FAC-413, approved in the Inbox.*

## Locally, evidence export and photo upload can be exercised end to end through the UI by...

Locally, evidence export and photo upload can be exercised end to end through the UI by pointing SUPABASE_URL at a small local HTTP stand-in for /storage/v1/object/... (multipart POST, GET, sign); without it every artifact lands under '## Not included'.

*2026-12-18, from FAC-412, approved in the Inbox.*

## Neither FACTORY_PYTHON nor BACKEND_PYTHON has the analyzer's test dependencies (numpy,...

Neither FACTORY_PYTHON nor BACKEND_PYTHON has the analyzer's test dependencies (numpy, opencv-python-headless, pillow, pillow-heif), so `python -m unittest discover` in desktop_worker/analyzer shows 6 ModuleNotFoundError errors; make a throwaway venv outside the worktree, pip install those four, run the tests there (138 tests, OK on 2026-12-18), then delete it.

*2026-12-18, from FAC-424, approved in the Inbox.*

## Setting DATABASE_URL to a sqlite:/// URL makes settings treat it as Postgres and fail o...

Setting DATABASE_URL to a sqlite:/// URL makes settings treat it as Postgres and fail on the 63-character name limit; for a local QA database leave DATABASE_URL unset (it uses backend/db.sqlite3, which git ignores). Run `manage.py shell -c "exec(open(path).read())"`, because piping a script into `manage.py shell` does not run it on Windows.

*2026-12-18, from FAC-410, approved in the Inbox.*

## In Django 5.2 tests, AsyncClient(headers={'X-Clerk-User-Id': ...}) stores constructor h...

In Django 5.2 tests, AsyncClient(headers={'X-Clerk-User-Id': ...}) stores constructor headers as WSGI names (HTTP_...) that ASGIRequest never reads, so the view sees no identity and answers 401; pass headers per request (await client.get(url, headers={...})). Also, AsyncClient replaces streaming_content, so to exercise StreamingHttpResponse.__aiter__ (and its 'must consume' warnings) iterate the response itself with 'async for chunk in response'.

*2026-12-18, from FAC-426, approved in the Inbox.*

## No Python on the factory machine has the analyzer's packages, including BACKEND_PYTHON;...

No Python on the factory machine has the analyzer's packages, including BACKEND_PYTHON; make a venv outside the checkout with numpy, opencv-python-headless, pillow and pillow-heif. There is no ffmpeg on PATH either: pip install imageio-ffmpeg, copy its binary to a folder as ffmpeg.exe and put that folder on PATH in POSIX form (/c/...) under Git Bash so moments.read_audio can decode real clips.

*2026-12-18, from FAC-420, approved in the Inbox.*

## QA's Playwright cannot open file:// URLs and only saves screenshots under the checkout'...

QA's Playwright cannot open file:// URLs and only saves screenshots under the checkout's .playwright-mcp folder: to view rendered Markdown, serve HTML from the run folder with python -m http.server on FACTORY_PORT, save shots to .playwright-mcp, then move them to the run folder and delete .playwright-mcp so the checkout stays clean.

*2026-12-18, from FAC-425, approved in the Inbox.*

## Analyzer tests need numpy, opencv-python-headless, pillow and pillow-heif, which neithe...

Analyzer tests need numpy, opencv-python-headless, pillow and pillow-heif, which neither the default python nor BACKEND_PYTHON has; make a throwaway venv outside the checkout (for example in the run folder) and run python -m unittest discover -p "test_*.py" from desktop_worker/analyzer: 138 tests.

*2026-12-18, from FAC-424, approved in the Inbox.*

## To QA the analyzer without YOLO weights, write a small script outside the repo that rep...

To QA the analyzer without YOLO weights, write a small script outside the repo that replaces detection.load_model with a stub returning (fake model, 'cpu') and then calls analyze.main([video]). A cv2 VideoWriter clip cut to a fraction of its bytes (avi/MJPG or webm) gives real undecodable frames. Truncated mp4s will not open at all (moov atom missing).

*2026-12-18, from FAC-421, approved in the Inbox.*

## The QA machine has no ffmpeg, so moments.read_audio returns None and moments.find can n...

The QA machine has no ffmpeg, so moments.read_audio returns None and moments.find can never score a full moment (single-signal max 0.7). To exercise find() end to end, patch moments.read_audio to return a numpy float32 waveform and use a cv2-written mp4 with a sudden frame shift for the jolt.

*2026-12-18, from FAC-423, approved in the Inbox.*

## To test downloads against a real local daphne without Supabase, run the app's own caugh...

To test downloads against a real local daphne without Supabase, run the app's own caughtondash.asgi application from a wrapper module outside the repo that replaces apps.incidents.views.download_private_bytes with local file reads, and run it with python -m daphne. manage.py shell prints a '20 objects imported automatically' banner on stdout, so take only the last line when capturing ids. The local db.sqlite3 runs in WAL mode, so copy it with sqlite3's backup() rather than cp.

*2026-12-18, from FAC-426, approved in the Inbox.*

## To show that a Node script does not run a child process, preload a spy with `node --imp...

To show that a Node script does not run a child process, preload a spy with `node --import=file:///<spy.mjs>` that wraps child_process.spawnSync and calls module.syncBuiltinESMExports(); ESM `import { spawnSync }` then goes through the wrapper. A PATH-based fake git does not work on Windows, because spawnSync only finds .exe files, not .cmd wrappers.

*2026-12-18, from FAC-428, approved in the Inbox.*

## The desktop worker has a Mac host (desktop_worker/src/CaughtOnDash.Worker.Mac) as well...

The desktop worker has a Mac host (desktop_worker/src/CaughtOnDash.Worker.Mac) as well as the Windows one, and the backend has no notion of worker capability: claimable_jobs() hands any approved pending video to any worker, so routing work by host has to be done in the worker or with a new backend field and migration.

*2026-12-18, from FAC-432, approved in the Inbox.*

## The analyzer's egomotion threshold EGOMOTION_MIN_PIXELS (2.5) is in full-size pixels pe...

The analyzer's egomotion threshold EGOMOTION_MIN_PIXELS (2.5) is in full-size pixels per frame, so any change that downscales frames before detection.frame_pair_radiality silently changes the dashcam verdict; eval/nexar.py and eval/dota.py call moments.measure_shifts and detection.content_box directly.

*2026-12-18, from FAC-436, approved in the Inbox.*

## Neither the factory's PATH python nor BACKEND_PYTHON has numpy or opencv, so the analyz...

Neither the factory's PATH python nor BACKEND_PYTHON has numpy or opencv, so the analyzer tests cannot run with them; create a throwaway venv in the worktree root (.venv is gitignored) with numpy, opencv-python-headless, pillow and pillow-heif, run the tests with .venv/Scripts/python -m unittest discover -p "test_*.py" from desktop_worker/analyzer, and delete the venv afterwards.

*2026-12-18, from FAC-447, approved in the Inbox.*

## On the factory machine neither the system Python nor BACKEND_PYTHON has numpy, so `pyth...

On the factory machine neither the system Python nor BACKEND_PYTHON has numpy, so `python -m unittest discover -p "test_*.py"` in desktop_worker/analyzer shows 6 import errors; create a venv in %TEMP% with numpy opencv-python-headless pillow pillow-heif (as CI's Analyzer job has) to run it fully.

*2026-12-18, from FAC-444, approved in the Inbox.*

## To seed EvidenceRecord.moments for report-page QA, run the script with `manage.py shell...

To seed EvidenceRecord.moments for report-page QA, run the script with `manage.py shell -c "exec(open(path).read())"`; piping a script with a for loop into `manage.py shell` via stdin silently runs nothing.

*2026-12-18, from FAC-451, approved in the Inbox.*

## To test the desktop analyzer end to end without torch, patch only detection.load_model...

To test the desktop analyzer end to end without torch, patch only detection.load_model to return a fake model with predict(frame, **kw) returning objects with .boxes (cls, conf, xyxy) and .names. detect() calls the module-level load_model, so the real detect, tracking and moments steps all run on the fake.

*2026-12-18, from FAC-437, approved in the Inbox.*

## To check that analyzer output is unchanged, load the base moments.py (git show <base>:d...

To check that analyzer output is unchanged, load the base moments.py (git show <base>:desktop_worker/analyzer/moments.py) with importlib beside the new one and compare them on seeded random audio/jolt events; the card's own tests only compare the new code with itself.

*2026-12-18, from FAC-448, approved in the Inbox.*

## Real badas behaviour can be checked without torch or gated weights: `pip download badas...

Real badas behaviour can be checked without torch or gated weights: `pip download badas==1.1.3 --no-deps` into the run folder and read the wheel's source; a pip --dry-run with `-r requirements-risk.txt -c requirements.txt` resolves the install from package metadata only, without downloading the torch wheel.

*2026-12-18, from FAC-447, approved in the Inbox.*

## To run the analyzer unit suite (numpy/cv2 tests) on the factory machine, use C:/Users/c...

To run the analyzer unit suite (numpy/cv2 tests) on the factory machine, use C:/Users/caden/Desktop/factory/.work/analyzer-venv/Scripts/python.exe; neither BACKEND_PYTHON nor the system Python has numpy. That venv has no torch, so real analyze.py runs need --no-detect.

*2026-12-18, from FAC-452, approved in the Inbox.*

## The analyzer's test dependencies (numpy, opencv, pillow) are in C:/Users/caden/Desktop/...

The analyzer's test dependencies (numpy, opencv, pillow) are in C:/Users/caden/Desktop/factory/.work/analyzer-venv, not in BACKEND_PYTHON or the system Python; use that venv for `python -m unittest discover` in desktop_worker/analyzer. It has no torch, so end-to-end analyze.py runs need --no-detect.

*2026-12-18, from FAC-452, approved in the Inbox.*

## The incident report's moments section can be checked in the browser without the worker:...

The incident report's moments section can be checked in the browser without the worker: run analyze.main to get a result JSON, save its private dict with apps.incidents.services.record_private_evidence from `manage.py shell -c "exec(open(path).read())"` (piping a script into shell breaks on for-loops), then open the video with Vite started with VITE_DEV_AUTH_USER_ID set to the owner id.

*2026-12-18, from FAC-449, approved in the Inbox.*

## The incident report's moments section can be checked in the browser without the worker:...

The incident report's moments section can be checked in the browser without the worker: run analyze.main to get a result JSON, save its private dict with apps.incidents.services.record_private_evidence via `manage.py shell -c "exec(open(path).read())"` (piping a script into shell breaks on for-loops), then open the video with Vite started with VITE_DEV_AUTH_USER_ID set to the owner id.

*2026-12-18, from FAC-449, approved in the Inbox.*

## The analyzer QA machine has no H.264 encoder in OpenCV and no ffmpeg; pip install image...

The analyzer QA machine has no H.264 encoder in OpenCV and no ffmpeg; pip install imageio-ffmpeg in a scratch venv gives an ffmpeg binary (libx264/libx265) for H.264/HEVC/VFR test clips and, copied to ffmpeg.exe on PATH, lets moments.read_audio measure audio so moments write bursts and key frames.

*2026-12-18, from FAC-453, approved in the Inbox.*

## The analyzer tests need numpy and opencv, which neither the system Python nor BACKEND_P...

The analyzer tests need numpy and opencv, which neither the system Python nor BACKEND_PYTHON has on the factory machine (6 test modules fail to import). Use C:/Users/caden/Desktop/factory/.work/analyzer-venv/Scripts/python.exe -m unittest discover -p "test_*.py" from desktop_worker/analyzer (295 tests OK at 80e18c3, no torch).

*2026-12-18, from FAC-454, approved in the Inbox.*

## Analyzer tests that import numpy or cv2 fail with plain `python` and with BACKEND_PYTHO...

Analyzer tests that import numpy or cv2 fail with plain `python` and with BACKEND_PYTHON on the factory machine; C:/Users/caden/Desktop/factory/.work/analyzer-venv/Scripts/python.exe has the analyzer requirements and runs `python -m unittest discover -p "test_*.py"` green.

*2026-12-18, from FAC-446, approved in the Inbox.*

## Since FAC-449 the analyzer has two version strings: `analyze.py --version` prints detec...

Since FAC-449 the analyzer has two version strings: `analyze.py --version` prints detect-4.7+badas-open, but results made without BADAS-Open (--no-detect, no CUDA, no badas package) carry metadata.analyzer_version detect-4.7; any cache keyed on --version mislabels them.

*2026-12-18, from FAC-445, approved in the Inbox.*

## The analyzer test venv at C:\v438 (numpy, opencv, pillow) runs the analyzer suite and a...

The analyzer test venv at C:\v438 (numpy, opencv, pillow) runs the analyzer suite and analyze.py --no-detect, but it has no ultralytics, so analyze.py without --no-detect exits 3 ('No module named ultralytics').

*2026-12-18, from FAC-438, approved in the Inbox.*

## To QA analyzer eval CLIs (eval/golden.py), run them with the shared analyzer venv (.wor...

To QA analyzer eval CLIs (eval/golden.py), run them with the shared analyzer venv (.work/analyzer-venv/Scripts/python.exe) and always pass --results to a copy in the run folder: the default --results rewrites the checkout's eval/RESULTS.md and dirties the QA checkout.

*2026-12-18, from FAC-446, approved in the Inbox.*

## Since FAC-449, desktop_worker/analyzer/analyze.py has two version strings: `--version`...

Since FAC-449, desktop_worker/analyzer/analyze.py has two version strings: `--version` prints ANALYZER_VERSION (detect-4.7+badas-open), but any result made without the BADAS-Open risk model (--no-detect, no CUDA, or no badas package) reports metadata.analyzer_version = BASE_VERSION (detect-4.7). Criteria about a result's version must name the version that result reports, not ANALYZER_VERSION.

*2026-12-18, from FAC-445, approved in the Inbox.*

## QA cannot run the real detector: huggingface.co (the weights) is denied by the autoqa h...

QA cannot run the real detector: huggingface.co (the weights) is denied by the autoqa host guard and no venv has torch or ultralytics, so a real-GPU check in a QA run ends as a real-third-party BLOCKED cell that a person has to decide.

*2026-12-18, from FAC-454, approved in the Inbox.*

## QA cannot run the real detector: the autoqa host guard denies huggingface.co (the weigh...

QA cannot run the real detector: the autoqa host guard denies huggingface.co (the weights) and no venv has torch or ultralytics, so a real-GPU check in a QA run ends as a BLOCKED cell coded real-third-party that a person has to accept.

*2026-12-18, from FAC-454, approved in the Inbox.*

## For analyzer refactors that must keep the same output, run the merge-base module (git s...

For analyzer refactors that must keep the same output, run the merge-base module (git show <base>:desktop_worker/analyzer/X.py into the run folder) and the head side by side on the same clips with OCR or models faked by an image hash. That proves the same pixels and the same dict without Tesseract or torch, and analyze.main can be driven the same way with detection mocked (see test_tracking.AnalyzeTrackingTests).

*2026-12-18, from FAC-455, approved in the Inbox.*

## To run analyze.py end to end with no torch or YOLO, import it from a wrapper that repla...

To run analyze.py end to end with no torch or YOLO, import it from a wrapper that replaces detection.load_model with a fake model exposing predict(frame, **kw) -> [obj with .names and .boxes (cls, conf, xyxy)]. The analyzer prints one JSON line per event, ending with a 'result' event.

*2026-12-18, from FAC-462, approved in the Inbox.*

## To run the analyzer tests on the factory Windows machine, use C:/Users/caden/Desktop/fa...

To run the analyzer tests on the factory Windows machine, use C:/Users/caden/Desktop/factory/.work/analyzer-venv/Scripts/python.exe (python 3.13 with opencv, numpy, pillow). The default python and BACKEND_PYTHON have no cv2, so `unittest discover` shows 10 import errors there; the baseline on dev is 380 tests OK.

*2026-12-18, from FAC-465, approved in the Inbox.*

## The analyzer opens a VideoCapture only in frames.scan (overlay, detection and tracking...

The analyzer opens a VideoCapture only in frames.scan (overlay, detection and tracking read through it), so a 'make X seek once' probe belongs in frames.scan right after cv2.VideoCapture(path); in this commit it fails 7 tests in test_overlay and test_frames.

*2026-12-18, from FAC-465, approved in the Inbox.*

## The QA host guard denies download.pytorch.org and huggingface.co, so QA cannot install...

The QA host guard denies download.pytorch.org and huggingface.co, so QA cannot install CUDA torch or fetch detect-2.0.pt. Real-ultralytics behaviour can still be checked on CPU: pip install the analyzer requirements.txt from PyPI into a short-path venv, plus onnx, onnxslim and onnxruntime, and build a model with YOLO('yolo26n.yaml') (no download).

*2026-12-18, from FAC-457, approved in the Inbox.*

## The desktop analyzer's full-detection path can be QA'd on the factory CPU host: pip ins...

The desktop analyzer's full-detection path can be QA'd on the factory CPU host: pip install -r desktop_worker/analyzer/requirements.txt into a short-path venv (e.g. C:/qa445) with Python 3.13, git archive HEAD desktop_worker/analyzer into the run folder, run its fetch-weights.sh there (20 MB, checksum-checked), and point golden.py --analyzer/--python at them; a 5 s clip takes about 6 s.

*2026-12-18, from FAC-445, approved in the Inbox.*

## To time or compare analyzer versions without git worktrees, extract a version with `git...

To time or compare analyzer versions without git worktrees, extract a version with `git archive <ref> desktop_worker/analyzer | tar -x -C DIR`, copy detect-2.0.pt into it, and run eval/speed.py --analyzer DIR/desktop_worker/analyzer; a CUDA venv at a short path (C:/v456) with cu130 torch installed first, then requirements.txt, works on the RTX 5070 Ti host.

*2026-12-18, from FAC-456, approved in the Inbox.*

## Analyzer unit tests (cd desktop_worker/analyzer && python -m unittest discover -p "test...

Analyzer unit tests (cd desktop_worker/analyzer && python -m unittest discover -p "test_*.py") need opencv-python-headless, numpy, pillow and pillow-heif, which BACKEND_PYTHON lacks; create a short-path venv outside the repo (e.g. C:/tmp<card>v) and pip install them there. The full suite of 412 tests then runs in about 13 s.

*2026-12-18, from FAC-477, approved in the Inbox.*

## For real-detector QA of the analyzer, C:/v456 has CUDA torch and ultralytics 8.4.116 bu...

For real-detector QA of the analyzer, C:/v456 has CUDA torch and ultralytics 8.4.116 but no valid detect-2.0 weights (C:/qa457/w/detect-2.0.pt is an untrained stand-in that fails the pinned hash); public COCO yolo11n.pt (auto-downloaded by YOLO('yolo11n.pt') into the cwd) gives real car boxes on card-453/gopro/hero6.mp4.

*2026-12-18, from FAC-477, approved in the Inbox.*

## On the factory's RTX 5070 Ti, sending 16 full-size 1080p frames per model.predict call...

On the factory's RTX 5070 Ti, sending 16 full-size 1080p frames per model.predict call is faster on CUDA but slower on CPU (tracking: 108.6 s batched vs 80.3 s per frame on the eval/speed.py clip), so batch the detector only when device == 'cuda'.

*2026-12-18, from FAC-456, approved in the Inbox.*

## To compare analyzer versions without touching the QA checkout, git archive each ref's d...

To compare analyzer versions without touching the QA checkout, git archive each ref's desktop_worker/analyzer into the run folder, copy detect-2.0.pt into each copy, and diff the result lines minus analysis_seconds and artifact paths; ultralytics prints a 'half is deprecated' WARNING line on stdout, which the worker's AnalyzerProtocol.Parse ignores, so parse only the last line.

*2026-12-19, from FAC-456, approved in the Inbox.*

## Since FAC-454/456 the analyzer calls model.predict with a list of frames (batched, BATC...

Since FAC-454/456 the analyzer calls model.predict with a list of frames (batched, BATCH_SIZE) from both DetectionSampler and TrackSampler; a fake YOLO model in a QA harness must accept a list and return one prediction per frame, or the run fails with 'The detector returned N results for M frames'.

*2026-12-20, from FAC-439, approved in the Inbox.*

## desktop_worker/analyzer/test_eval_golden_score.py pins eval/RESULTS.md to end with the...

desktop_worker/analyzer/test_eval_golden_score.py pins eval/RESULTS.md to end with the empty golden section; any card that commits golden numbers or changes render_section's empty output must update that test in the same PR.

*2026-12-20, from FAC-492, approved in the Inbox.*

## Analyzer QA can run new tests against the base code without touching the checkout: `git...

Analyzer QA can run new tests against the base code without touching the checkout: `git archive origin/dev desktop_worker/analyzer | tar -x -C <run>/base`, copy the new test file in, and run it with .work/analyzer-venv's python. On Windows, `icacls <dir> /deny %USERNAME%:(WD,AD)` produces a real, unmocked OSError on file creation.

*2026-12-20, from FAC-491, approved in the Inbox.*

## The system python on the factory host has no numpy, so the analyzer suite fails to impo...

The system python on the factory host has no numpy, so the analyzer suite fails to import there; run `python -m unittest discover -p "test_*.py"` in desktop_worker/analyzer with .work/analyzer-venv/Scripts/python.exe instead (all 471 tests pass).

*2026-12-20, from FAC-502, approved in the Inbox.*

## Analyzer eval CLIs (eval/nexar.py, eval/golden.py) can be QA'd end to end without huggi...

Analyzer eval CLIs (eval/nexar.py, eval/golden.py) can be QA'd end to end without huggingface_hub by putting a stand-in huggingface_hub package on PYTHONPATH for a subprocess run of the real CLI; the factory analyzer venv lacks huggingface_hub, so the unfaked splits/fetch commands fail there with ModuleNotFoundError.

*2026-12-20, from FAC-502, approved in the Inbox.*

## To run the real analyzer offline in QA, copy desktop_worker/analyzer out of the checkou...

To run the real analyzer offline in QA, copy desktop_worker/analyzer out of the checkout, drop in the pinned detect-2.0.pt from C:\tmp\fac456\base\desktop_worker\analyzer (sha256 matches fetch-weights.sh), and run it with C:\v456\Scripts\python.exe (torch+ultralytics); the factory analyzer venv cannot and huggingface.co is host-guarded.

*2026-12-20, from FAC-503, approved in the Inbox.*

## golden.py draft tags Nexar rows by comparing the --nexar-split string literally (split...

golden.py draft tags Nexar rows by comparing the --nexar-split string literally (split == 'train'), so on Windows 'Train' or 'train/' reads the train folder but tags it nexar-heldout. Check spellings of train when testing anything that relies on that tag.

*2026-12-20, from FAC-502, approved in the Inbox.*

## Run the analyzer tests (python -m unittest discover -p "test_*.py" in desktop_worker/an...

Run the analyzer tests (python -m unittest discover -p "test_*.py" in desktop_worker/analyzer) with the factory venv at .work/analyzer-venv/Scripts/python.exe. The default python has no numpy or cv2, so about 12 test modules fail to import. That is the wrong interpreter, not missing torch.

*2026-12-20, from FAC-504, approved in the Inbox.*
