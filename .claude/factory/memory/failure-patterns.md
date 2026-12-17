# Failure patterns

Failures seen here before: the symptom, the cause, and the fix that worked. Kept by the factory: entries are approved by a person in the Inbox.

## Symptom: git commit in a factory worktree fails with 'Author identity unknown'. Cause:...

Symptom: git commit in a factory worktree fails with 'Author identity unknown'. Cause: no user.name or user.email is configured. Fix: commit with git -c user.name=... -c user.email=... using the owner's author identity from git log, without changing git config.

*2026-12-17, from FAC-47, approved in the Inbox.*

## Symptom: git commit in a factory worktree fails with 'Author identity unknown'. Cause:...

Symptom: git commit in a factory worktree fails with 'Author identity unknown'. Cause: no git user.name/user.email is configured. Fix: take the author from git log and pass it for that commit only with git -c user.name=... -c user.email=..., without editing git config.

*2026-12-17, from FAC-48, approved in the Inbox.*

## On this Windows checkout, Git Bash `sed -i` silently rewrites CRLF working files (e.g....

On this Windows checkout, Git Bash `sed -i` silently rewrites CRLF working files (e.g. backend/apps/videos/views.py) as LF, and appended heredoc text is LF too. Cause: MSYS text handling. Fix: prefer the Edit tool, or run `sed -i 's/\r*$/\r/' <file>` afterwards and confirm with `file <file>`.

*2026-12-17, from FAC-49, approved in the Inbox.*

## Symptom: `manage.py makemigrations --check` (or `check`) fails with 'ImproperlyConfigur...

Symptom: `manage.py makemigrations --check` (or `check`) fails with 'ImproperlyConfigured: SECRET_KEY must be set when DEBUG is off'. Cause: only `manage.py test` runs without a key, and worktrees have no .env. Fix: prefix the command with DEBUG=True SECRET_KEY=local.

*2026-12-17, from FAC-50, approved in the Inbox.*

## A requests timeout=(connect, read) applies the connect value while the request body is...

A requests timeout=(connect, read) applies the connect value while the request body is sent: over HTTPS, a bytes or files= body must be fully sent within it, so large uploads abort with 'The write operation timed out'. Send the body as a file object (data=BytesIO) so the limit applies per block. Mocked tests do not catch this.

*2026-12-17, from FAC-53, approved in the Inbox.*

## In factory worktrees of this repo git commit can fail with 'Author identity unknown' be...

In factory worktrees of this repo git commit can fail with 'Author identity unknown' because no user.name or user.email is configured. Set GIT_AUTHOR_NAME, GIT_AUTHOR_EMAIL, GIT_COMMITTER_NAME and GIT_COMMITTER_EMAIL for that one command to the owner's noreply identity shown in git log; do not edit git config.

*2026-12-17, from FAC-56, approved in the Inbox.*

## Symptom: `manage.py runserver` with no .env fails with 'SECRET_KEY must be set when DEB...

Symptom: `manage.py runserver` with no .env fails with 'SECRET_KEY must be set when DEBUG is off'. Cause: DEBUG defaults off and only `manage.py test` gets the placeholder key. Fix: set DEBUG=True when serving the backend locally, and include it in card Verify commands.

*2026-12-17, from FAC-57, approved in the Inbox.*

## Symptom: git commit in a factory worktree of caughtondash fails with 'Author identity u...

Symptom: git commit in a factory worktree of caughtondash fails with 'Author identity unknown'. Cause: no user.name or user.email is configured. Fix: pass the author shown by `git log -1 --format='%an <%ae>'` for that one command with `git -c user.name=... -c user.email=... commit`, without writing git config.

*2026-12-17, from FAC-60, approved in the Inbox.*

## Symptom: a card passes on its branch but CI fails on the pull request because CI tests...

Symptom: a card passes on its branch but CI fails on the pull request because CI tests the merge with main. Cause: a PR merged to main after the branch was cut added a test that depends on the behavior the card changes (here, #71's test expected the Clerk id in the public profile). Fix: before handoff, run git fetch and rebase onto origin/main, then rerun manage.py test apps.

*2026-12-17, from FAC-50, approved in the Inbox.*

## Symptom: a card that is green on its own branch fails CI on the pull request, because C...

Symptom: a card that is green on its own branch fails CI on the pull request, because CI tests the merge with main. Cause: a card merged after this branch was cut added a test that asserts the very field this card removes (here, #71's test expected the Clerk id in the public profile). Fix: before handing off, rebase onto origin/main and run the full suite there; grep newly merged tests for any field or route the card changes.

*2026-12-17, from FAC-50, approved in the Inbox.*

## A card that changes an API response can pass on its branch and fail CI, because CI test...

A card that changes an API response can pass on its branch and fail CI, because CI tests the merge with main and a newer main test may assert the old field (here tests_username.py expected the Clerk id in the public profile). Before handing off, fetch origin/main, rebase, and grep the tests for the removed fields.

*2026-12-17, from FAC-50, approved in the Inbox.*

## On this machine, Playwright MCP browser calls fail with 'chrome.dll: An Application Con...

On this machine, Playwright MCP browser calls fail with 'chrome.dll: An Application Control policy has blocked this file'. Launch 'C:/Program Files/Google/Chrome/Application/chrome.exe --headless=new --remote-debugging-port=<FACTORY_PORT+9>' and drive it over CDP with Node's built-in WebSocket instead.

*2026-12-17, from FAC-57, approved in the Inbox.*

## `manage.py makemigrations --check --dry-run` and `manage.py check` fail with 'SECRET_KE...

`manage.py makemigrations --check --dry-run` and `manage.py check` fail with 'SECRET_KEY must be set when DEBUG is off' in a clean shell (only `manage.py test` works without it). Prefix them with `DEBUG=True SECRET_KEY=local`.

*2026-12-17, from FAC-61, approved in the Inbox.*

## Symptom: git commit in a factory worktree fails with 'Author identity unknown'. Cause:...

Symptom: git commit in a factory worktree fails with 'Author identity unknown'. Cause: no user.name or user.email is visible to git in the session. Fix: pass the identity from the owner's recent commits (git log --format='%an <%ae>') for that one commit with git -c user.name=... -c user.email=..., without writing git config and with no co-author trailers.

*2026-12-17, from FAC-62, approved in the Inbox.*

## Symptom: `manage.py makemigrations --check --dry-run` exits 1 with ImproperlyConfigured...

Symptom: `manage.py makemigrations --check --dry-run` exits 1 with ImproperlyConfigured 'SECRET_KEY must be set when DEBUG is off' in a factory worktree. Cause: there is no .env, and only test runs get a default key. Fix: prefix it with `DEBUG=True SECRET_KEY=local`, and write card Verify commands that way.

*2026-12-17, from FAC-61, approved in the Inbox.*

## A QA run that starts runserver in backend/ must stop it and delete backend/db.sqlite3 (...

A QA run that starts runserver in backend/ must stop it and delete backend/db.sqlite3 (with -shm/-wal) before finishing; otherwise the next attempt's `git clean -fdx` fails with 'failed to remove backend/db.sqlite3: Invalid argument' because the file is still open on Windows.

*2026-12-17, from FAC-56, approved in the Inbox.*

## Symptom: `manage.py makemigrations --check --dry-run` exits 1 with 'SECRET_KEY must be...

Symptom: `manage.py makemigrations --check --dry-run` exits 1 with 'SECRET_KEY must be set when DEBUG is off', including when a card's Verify command runs it bare. Cause: no .env locally, and only test runs are exempt from the key requirement. Fix: prefix it with `DEBUG=True SECRET_KEY=local`, and write Verify commands that way.

*2026-12-17, from FAC-63, approved in the Inbox.*

## In factory worktrees for this repo, git commit can fail with 'Author identity unknown'...

In factory worktrees for this repo, git commit can fail with 'Author identity unknown' because no user.name or user.email is configured. Read the owner's author identity from git log and pass it for that one commit with git -c user.name=... -c user.email=..., without changing git config.

*2026-12-17, from FAC-67, approved in the Inbox.*

## In factory worktrees on this machine `git commit` can fail with 'Author identity unknow...

In factory worktrees on this machine `git commit` can fail with 'Author identity unknown' (no user.name or user.email configured). Fix without editing config: `git -c user.name=... -c user.email=... commit`, using the author already on the repo's recent commits (`git log --format='%an <%ae>'`).

*2026-12-17, from FAC-163, approved in the Inbox.*

## On this Windows host a freshly created venv's pip.exe is blocked by Application Control...

On this Windows host a freshly created venv's pip.exe is blocked by Application Control ('An Application Control policy has blocked this file'); use '.venv/Scripts/python -m pip install -r requirements.txt' to exercise the README's install step. Also: tokenize-comparing a CRLF checkout against a git-show LF blob reports spurious NEWLINE diffs; compare two git-show blobs instead.

*2026-12-17, from FAC-67, approved in the Inbox.*

## Symptom: `manage.py makemigrations --check --dry-run` (or `check`) fails with 'SECRET_K...

Symptom: `manage.py makemigrations --check --dry-run` (or `check`) fails with 'SECRET_KEY must be set when DEBUG is off'. Cause: there is no .env and only the test command gets a fallback key. Fix: prefix with `DEBUG=True SECRET_KEY=local`, including in card verification commands.

*2026-12-17, from FAC-164, approved in the Inbox.*

## Symptom: `git commit` in a factory worktree fails with 'Author identity unknown'. Cause...

Symptom: `git commit` in a factory worktree fails with 'Author identity unknown'. Cause: no git user.name or user.email is configured in the builder environment. Fix used: set GIT_AUTHOR_* and GIT_COMMITTER_* for that one command to the repo owner's identity from `git log`, without changing git config; configuring the identity in the factory environment would remove the problem.

*2026-12-17, from FAC-165, approved in the Inbox.*

## Playwright MCP's bundled Chromium fails to launch here (chrome.dll blocked by Applicati...

Playwright MCP's bundled Chromium fails to launch here (chrome.dll blocked by Application Control, exit 7); drive system Edge (C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe --headless=new --remote-debugging-port) over CDP from a Node script instead. DOM.setFileInputFiles picks real files and Fetch.fulfillRequest simulates server replies such as 413.

*2026-12-17, from FAC-167, approved in the Inbox.*

## Browser check on this machine: symptom, the page at your dev port is another app; cause...

Browser check on this machine: symptom, the page at your dev port is another app; cause, a concurrent run already holds FACTORY_PORT and Vite with --strictPort exits; fix, check the Vite log and use another port in the FACTORY_PORT range. Signed-in screens render without Clerk when the Vite dev server has VITE_DEV_AUTH_USER_ID set.

*2026-12-17, from FAC-169, approved in the Inbox.*

## An async React loader with a retry timer (frontend/src/App.jsx loadFeed) must ignore an...

An async React loader with a retry timer (frontend/src/App.jsx loadFeed) must ignore answers from calls a newer call has replaced, for example with a request sequence ref. Clearing the timer when a call starts does not stop an older in-flight request from changing state or setting a new timer when it answers late. Also keep fetch failures and res.json() failures in separate try blocks so a parse error is not treated as an outage.

*2026-12-17, from FAC-169, approved in the Inbox.*

## Symptom: the frontend reads a response header such as Retry-After as null in the browse...

Symptom: the frontend reads a response header such as Retry-After as null in the browser although mocked Vitest tests pass. Cause: the frontend and backend are cross-origin and the header is not CORS-safelisted. Fix: list it in CORS_EXPOSE_HEADERS in backend/caughtondash/settings.py and test that the response carries Access-Control-Expose-Headers.

*2026-12-17, from FAC-169, approved in the Inbox.*

## Symptom: the frontend reads a response header (such as Retry-After) and the Vitest test...

Symptom: the frontend reads a response header (such as Retry-After) and the Vitest tests pass, but in a real browser the header reads as null. Cause: the frontend (Vercel or :5173) and backend (Render or :8000) are on different origins, and django-cors-headers exposes only headers listed in CORS_EXPOSE_HEADERS. Fix: add the header to CORS_EXPOSE_HEADERS in backend/caughtondash/settings.py and test it with a request sent with HTTP_ORIGIN='http://localhost:5173'.

*2026-12-17, from FAC-169, approved in the Inbox.*

## Symptom: `git commit` in a factory worktree fails with 'Author identity unknown'. Cause...

Symptom: `git commit` in a factory worktree fails with 'Author identity unknown'. Cause: no git user.name or user.email is configured for the run. Fix: take the owner's noreply identity from `git log` and pass it with `git -c user.name=... -c user.email=... commit`, without writing git config.

*2026-12-17, from FAC-174, approved in the Inbox.*

## Stored Supabase public URLs in CaughtOnDash hold the raw uploaded file name (apps/stora...

Stored Supabase public URLs in CaughtOnDash hold the raw uploaded file name (apps/storage.py public_object_url does no percent-encoding), so never run urlsplit/unquote on them to recover an object key: that cuts names at '?' or '#' and decodes literal '%XX'. Take the text after '/storage/v1/object/public/<bucket>/' verbatim.

*2026-12-17, from FAC-175, approved in the Inbox.*

## In factory worktrees `git commit` can fail with 'Author identity unknown' because no gi...

In factory worktrees `git commit` can fail with 'Author identity unknown' because no git user is configured. Fix: pass `-c user.name=... -c user.email=...` for that one commit, copying the author of recent commits (`git log -3 --format='%an <%ae>'`); do not write git config and do not add co-author trailers.

*2026-12-17, from FAC-178, approved in the Inbox.*

## Symptom: a card is sent back as CI failed but the log says 'No failed workflow run foun...

Symptom: a card is sent back as CI failed but the log says 'No failed workflow run found'. Cause: the red check is the Vercel commit status 'Deployment rate limited — retry in 24 hours', not GitHub Actions. Fix: confirm with `gh pr view <n> --json statusCheckRollup`, change no code, and wait for the limit to reset before re-running the deployment.

*2026-12-17, from FAC-178, approved in the Inbox.*

## A red 'Vercel' status reading 'Deployment rate limited' with no failed GitHub Actions r...

A red 'Vercel' status reading 'Deployment rate limited' with no failed GitHub Actions run is an account build limit, not a code failure: do not dispatch a CI repair; re-run the deployment after the limit resets.

*2026-12-17, from FAC-178, approved in the Inbox.*

## Symptom: frontend/src/__tests__/devAuth.test.jsx 'Clerk mode is unchanged when the vari...

Symptom: frontend/src/__tests__/devAuth.test.jsx 'Clerk mode is unchanged when the variable is unset' sometimes fails with expected undefined to be 'Bearer test-session-token' (line 136). Likely cause (unconfirmed): the earlier main.jsx test mounts an app it never unmounts, and its late dev-mode feed request lands in the next test's fetch mock. Likely fix: unmount that root at the end of the main.jsx test. It is not caused by the branch under test.

*2026-12-17, from FAC-178, approved in the Inbox.*

## Symptom: a PR is reported as CI failed but no GitHub Actions run failed; the 'Vercel' c...

Symptom: a PR is reported as CI failed but no GitHub Actions run failed; the 'Vercel' commit status says 'Deployment rate limited — retry in 24 hours'. Cause: Vercel's build rate limit, not the branch. Fix: change no code; check `gh pr checks <n>` and re-run the Vercel deployment after the limit resets.

*2026-12-17, from FAC-179, approved in the Inbox.*

## Symptom: the factory reports CI failed but the log says 'No failed workflow run found'....

Symptom: the factory reports CI failed but the log says 'No failed workflow run found'. Cause seen on PR #98: the red check was the Vercel commit status ('Deployment rate limited, retry in 24 hours'), not GitHub Actions. Fix: check `gh pr checks`, and re-run the Vercel deployment after the limit resets rather than changing code.

*2026-12-17, from FAC-179, approved in the Inbox.*

## Symptom: a card is sent to fix_ci with the log 'No failed workflow run found for this b...

Symptom: a card is sent to fix_ci with the log 'No failed workflow run found for this branch.'. Cause: the only red check is an external commit status such as Vercel's 'Deployment rate limited', not a GitHub Actions run. Fix: change no code; confirm with `gh pr view <n> --json statusCheckRollup`, re-run the deployment after the limit resets, and do not queue further fix_ci runs for it.

*2026-12-17, from FAC-179, approved in the Inbox.*

## Renaming a GitHub Actions job's name in .github/workflows/ci.yml breaks main's branch p...

Renaming a GitHub Actions job's name in .github/workflows/ci.yml breaks main's branch protection, which requires the checks 'Analyzer (Python)', 'Backend (Django)', 'Desktop worker (.NET)' and 'Frontend (tests and build)' by exact name; PRs into the unprotected dev branch don't show this. Keep job names unchanged unless a person updates branch protection at release.

*2026-12-17, from FAC-178, approved in the Inbox.*

## Symptom: devAuth.test.jsx 'Clerk mode is unchanged when the variable is unset' fails no...

Symptom: devAuth.test.jsx 'Clerk mode is unchanged when the variable is unset' fails now and then with Authorization undefined. Cause: the preceding main.jsx mount test never unmounts its dev-mode app, whose late token-less fetches land in the next test's fetch mock. Fix: unmount that root inside the main.jsx test.

*2026-12-17, from FAC-181, approved in the Inbox.*

## Symptom: CI 'Frontend (tests and build)' fails in devAuth.test.jsx 'Clerk mode is uncha...

Symptom: CI 'Frontend (tests and build)' fails in devAuth.test.jsx 'Clerk mode is unchanged when the variable is unset' with Authorization undefined. Cause: the preceding main.jsx test leaves its dev-mode app mounted, and its late fetches reach the next test's mock. Fix: unmount that root or isolate the test in its own file; on an unrelated card, rerun the job.

*2026-12-17, from FAC-181, approved in the Inbox.*

## Flaky CI: devAuth.test.jsx 'Clerk mode is unchanged when the variable is unset' fails w...

Flaky CI: devAuth.test.jsx 'Clerk mode is unchanged when the variable is unset' fails with Authorization undefined. Cause: the main.jsx test in the same file never unmounts its dev-mode app, so its late /api/feed/ call lands in the next test's fetch mock. Fix: unmount that root in the test (separate card); until then rerun the job.

*2026-12-17, from FAC-181, approved in the Inbox.*

## In factory worktrees git commit can fail with 'Author identity unknown' (no user.name o...

In factory worktrees git commit can fail with 'Author identity unknown' (no user.name or user.email configured). Fix: pass git -c user.name=... -c user.email=... on that one commit, using the author shown in git log; do not change git config.

*2026-12-17, from FAC-182, approved in the Inbox.*

## Symptom: in a newly created virtualenv on the factory's Windows machine, 8 photo tests...

Symptom: in a newly created virtualenv on the factory's Windows machine, 8 photo tests in apps/incidents/tests_photos fail with 'DLL load failed while importing _pillow_heif: An Application Control policy has blocked this file'. Cause: Smart App Control blocks the freshly installed pillow-heif binary (`import pillow_heif` alone still succeeds, so it is not a useful check). Fix: run tests with BACKEND_PYTHON and compare its pip freeze with requirements.txt; do not try to bypass the policy.

*2026-12-17, from FAC-184, approved in the Inbox.*

## git commit fails in factory worktrees with 'Author identity unknown' because no user.na...

git commit fails in factory worktrees with 'Author identity unknown' because no user.name/email is configured; commit with GIT_AUTHOR_NAME/EMAIL and GIT_COMMITTER_NAME/EMAIL set to the identity in git log, without editing git config.

*2026-12-17, from FAC-183, approved in the Inbox.*

## Symptom: git commit in a factory worktree fails with 'Author identity unknown'. Cause:...

Symptom: git commit in a factory worktree fails with 'Author identity unknown'. Cause: no user.name or user.email is configured. Fix: pass git -c user.name=... -c user.email=... for that commit, using the author shown in git log, without changing git config.

*2026-12-17, from FAC-241, approved in the Inbox.*

## Symptom: a card's Verify commands that diff against main report other cards' changes or...

Symptom: a card's Verify commands that diff against main report other cards' changes or wrong line counts. Cause: card branches are built on origin/dev, which can be many commits ahead of main. Fix: write and run such criteria against origin/dev...HEAD.

*2026-12-17, from FAC-186, approved in the Inbox.*

## Committing in a factory worktree fails with 'Author identity unknown' because no git us...

Committing in a factory worktree fails with 'Author identity unknown' because no git user is configured; pass -c user.name=... -c user.email=... with the author from git log rather than changing git config.

*2026-12-17, from FAC-189, approved in the Inbox.*

## Symptom: devAuth.test.jsx 'Clerk mode is unchanged when the variable is unset' intermit...

Symptom: devAuth.test.jsx 'Clerk mode is unchanged when the variable is unset' intermittently gets an undefined Authorization header (about 3-5% of full Vitest runs, not seen running the file alone). Cause: a dev-mode app from an earlier test (the call carries X-Clerk-User-Id: dev-qa; likely the never-unmounted main.jsx test) calls /api/feed/ late, into the next test's fetch mock. Fix: make the main.jsx test wait for its /api/feed/ call before it ends.

*2026-12-17, from FAC-192, approved in the Inbox.*

## In the factory worktrees `git commit` fails with 'Author identity unknown' because no u...

In the factory worktrees `git commit` fails with 'Author identity unknown' because no user.name/email is configured; set GIT_AUTHOR_NAME/EMAIL and GIT_COMMITTER_NAME/EMAIL to the GitHub noreply identity used on main for each commit, rather than changing git config.

*2026-12-17, from FAC-190, approved in the Inbox.*

## In Vitest/RTL tests, findByText('<typed text>') right after typing into a React textare...

In Vitest/RTL tests, findByText('<typed text>') right after typing into a React textarea matches the textarea itself (React copies the value into its text content), so the test passes even when the feature is broken. Wait for the composer to close (queryByPlaceholderText(...) is null) before asserting the posted text.

*2026-12-17, from FAC-190, approved in the Inbox.*

## CI's frontend job runs `npm run lint` (eslint over the whole frontend) before the tests...

CI's frontend job runs `npm run lint` (eslint over the whole frontend) before the tests and build, which the documented test command and FACTORY.md leave out. Moving code out of App.jsx can leave unused imports there that fail only in CI, so run `cd frontend && npm run lint` before committing.

*2026-12-17, from FAC-191, approved in the Inbox.*

## Symptom: autoqa's git clean -fdxq fails with 'failed to remove backend/db.sqlite3(-wal/...

Symptom: autoqa's git clean -fdxq fails with 'failed to remove backend/db.sqlite3(-wal/-shm): Invalid argument'. Cause: QA ran migrate/runserver from the checkout, so the SQLite file and its WAL files were created in backend/ and left locked by a still-running server. Fix: point the DB outside the checkout with a settings wrapper (DJANGO_SETTINGS_MODULE=qa_settings on PYTHONPATH, `from caughtondash.settings import *` then set DATABASES['default']['NAME']; DATABASE_URL cannot be used because settings force the postgresql engine), set PYTHONDONTWRITEBYTECODE=1, and kill every server before finishing.

*2026-12-17, from FAC-53, approved in the Inbox.*

## Main moves while a card waits for QA, and CI tests the merge with main, so a test merge...

Main moves while a card waits for QA, and CI tests the merge with main, so a test merged since the branch was cut can break it (here #71's test asserted the Clerk id this card removes). Before handing back, run `git fetch origin && git rebase origin/main` and run the full suite again.

*2026-12-17, from FAC-50, approved in the Inbox.*

## Commits in factory worktrees fail with 'Author identity unknown' because no git user is...

Commits in factory worktrees fail with 'Author identity unknown' because no git user is configured; commit with `git -c user.name=... -c user.email=...` using the author of recent commits (git log -1 --format='%an <%ae>') rather than changing the shared git config.

*2026-12-17, from FAC-161, approved in the Inbox.*

## Under Git Bash on Windows, an environment value that starts with '/' (for example CLERK...

Under Git Bash on Windows, an environment value that starts with '/' (for example CLERK_ISSUER=/) is rewritten into a Windows path before Python sees it, which gives false results. Set such values from inside Python or use MSYS_NO_PATHCONV=1, and pass script paths as C:/... rather than /c/....

*2026-12-17, from FAC-161, approved in the Inbox.*

## On the factory's Windows host, `manage.py test apps` shows 8 failures/errors in apps.in...

On the factory's Windows host, `manage.py test apps` shows 8 failures/errors in apps.incidents.tests_photos with 'ImportError: DLL load failed while importing _pillow_heif: An Application Control policy has blocked this file'. It is the OS blocking the DLL, not a code regression; CI on GitHub Actions is the authoritative run for those tests.

*2026-12-17, from FAC-172, approved in the Inbox.*

## Symptom: a storage key read back from a Supabase public URL is cut off at # or ?, or a...

Symptom: a storage key read back from a Supabase public URL is cut off at # or ?, or a literal %20 becomes a space. Cause: storage.public_object_url writes the object path raw, but storage.object_path_from_public_url parses and percent-decodes it. Fix: take the raw text after '/storage/v1/object/public/{bucket}/', as cleanup._public_path_from_url does, and test file names with #, ? and %20.

*2026-12-17, from FAC-172, approved in the Inbox.*

## Symptom: a bug card describes behaviour that dev has already fixed (card #208, fixed by...

Symptom: a bug card describes behaviour that dev has already fixed (card #208, fixed by FAC-61) while main still has it. Cause: main lags dev. Fix: check the reported code on both origin/dev and origin/main before sizing or building.

*2026-12-17, from FAC-208, approved in the Inbox.*

## Backend tests run on SQLite, which does not enforce CharField/URLField max_length, but...

Backend tests run on SQLite, which does not enforce CharField/URLField max_length, but production PostgreSQL does (URLField with no max_length is varchar(200)). Code that saves a computed URL or path after an outside side effect (a storage move or upload) must check len(value) against Model._meta.get_field(name).max_length before the side effect, and its tests must assert the length directly.

*2026-12-17, from FAC-172, approved in the Inbox.*

## On the factory's Windows machine, 8 tests in apps.incidents.tests_photos fail (4 failur...

On the factory's Windows machine, 8 tests in apps.incidents.tests_photos fail (4 failures, 4 errors; 'The photo could not be read', 400 != 201) because a Windows Application Control policy blocks the _pillow_heif DLL in BACKEND_PYTHON. They fail the same way on an untouched base, so it is the environment and not the card's change. A person needs to allow the DLL.

*2026-12-17, from FAC-207, approved in the Inbox.*

## On the factory's Windows machine, 8 tests in apps.incidents.tests_photos fail (4 errors...

On the factory's Windows machine, 8 tests in apps.incidents.tests_photos fail (4 errors, 4 failures) because Windows Application Control blocks the _pillow_heif DLL ('DLL load failed'). It is not caused by the branch. Because the test command chains with &&, run the frontend steps separately.

*2026-12-17, from FAC-208, approved in the Inbox.*

## On the factory's Windows machine, 8 tests in apps.incidents.tests_photos fail or error...

On the factory's Windows machine, 8 tests in apps.incidents.tests_photos fail or error (400 'The photo could not be read', or ImportError on _pillow_heif) because an Application Control policy blocks the pillow_heif DLL. It is environmental: confirm the ImportError in the output and do not debug it as a code regression.

*2026-12-17, from FAC-234, approved in the Inbox.*

## On this Windows machine, 8 tests in apps.incidents.tests_photos fail (4 failures, 4 err...

On this Windows machine, 8 tests in apps.incidents.tests_photos fail (4 failures, 4 errors) because Application Control blocks the pillow_heif DLL; they fail the same way on origin/dev. Because of this the chained backend-then-frontend test command stops early, so run the frontend checks separately.

*2026-12-17, from FAC-234, approved in the Inbox.*

## On the factory's Windows machine, 8 tests in backend/apps/incidents/tests_photos.py can...

On the factory's Windows machine, 8 tests in backend/apps/incidents/tests_photos.py can fail because an Application Control policy blocks the _pillow_heif DLL (check with: "$BACKEND_PYTHON" -c "import _pillow_heif"; a plain import of pillow_heif hides the error). It is environmental: do not change code or try to get around the policy; run the other apps' tests, report the failures, and rely on CI for the photo tests.

*2026-12-17, from FAC-237, approved in the Inbox.*

## On the factory's Windows machine, 8 tests in backend/apps/incidents/tests_photos.py fai...

On the factory's Windows machine, 8 tests in backend/apps/incidents/tests_photos.py fail because Application Control blocks the _pillow_heif DLL (ImportError: DLL load failed). This is the machine, not the code: check that the CI Backend job passed, and run `manage.py test apps.<app>` for the apps you changed.

*2026-12-17, from FAC-237, approved in the Inbox.*

## On the factory's Windows machine, apps.incidents.tests_photos fails (seen: 4 errors, 4...

On the factory's Windows machine, apps.incidents.tests_photos fails (seen: 4 errors, 4 failures) because an Application Control policy blocks the _pillow_heif DLL in BACKEND_PYTHON ('ImportError: DLL load failed while importing _pillow_heif'). A person needs to allow the DLL; until then, check the other apps' tests separately and report the photo failures.

*2026-12-17, from FAC-238, approved in the Inbox.*

## On the factory's Windows machine, 8 tests in backend/apps/incidents/tests_photos.py (4...

On the factory's Windows machine, 8 tests in backend/apps/incidents/tests_photos.py (4 errors, 4 failures) fail because Application Control blocks the _pillow_heif DLL. It is an environment problem, not the card's change: check that the failures are only those, and rely on CI for the photo tests.

*2026-12-17, from FAC-238, approved in the Inbox.*

## On this Windows machine `manage.py test apps` always shows 4 failures and 4 errors in a...

On this Windows machine `manage.py test apps` always shows 4 failures and 4 errors in apps.incidents.tests_photos, because Windows Application Control blocks the _pillow_heif DLL ('DLL load failed while importing _pillow_heif'). This is environmental: judge a card on the other suites and on CI.

*2026-12-17, from FAC-238, approved in the Inbox.*
