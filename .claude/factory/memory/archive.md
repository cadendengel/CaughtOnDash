# Archived lessons

## Symptom: git commit in a factory worktree fails with 'Author identity unknown'. Cause:...

Symptom: git commit in a factory worktree fails with 'Author identity unknown'. Cause: no user.name or user.email is configured. Fix: commit with git -c user.name=... -c user.email=... using the owner's author identity from git log, without changing git config.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-47, approved in the Inbox.*

## Symptom: git commit in a factory worktree fails with 'Author identity unknown'. Cause:...

Symptom: git commit in a factory worktree fails with 'Author identity unknown'. Cause: no git user.name/user.email is configured. Fix: take the author from git log and pass it for that commit only with git -c user.name=... -c user.email=..., without editing git config.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-48, approved in the Inbox.*

## In factory worktrees of this repo git commit can fail with 'Author identity unknown' be...

In factory worktrees of this repo git commit can fail with 'Author identity unknown' because no user.name or user.email is configured. Set GIT_AUTHOR_NAME, GIT_AUTHOR_EMAIL, GIT_COMMITTER_NAME and GIT_COMMITTER_EMAIL for that one command to the owner's noreply identity shown in git log; do not edit git config.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-56, approved in the Inbox.*

## Symptom: git commit in a factory worktree of caughtondash fails with 'Author identity u...

Symptom: git commit in a factory worktree of caughtondash fails with 'Author identity unknown'. Cause: no user.name or user.email is configured. Fix: pass the author shown by `git log -1 --format='%an <%ae>'` for that one command with `git -c user.name=... -c user.email=... commit`, without writing git config.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-60, approved in the Inbox.*

## Symptom: git commit in a factory worktree fails with 'Author identity unknown'. Cause:...

Symptom: git commit in a factory worktree fails with 'Author identity unknown'. Cause: no user.name or user.email is visible to git in the session. Fix: pass the identity from the owner's recent commits (git log --format='%an <%ae>') for that one commit with git -c user.name=... -c user.email=..., without writing git config and with no co-author trailers.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-62, approved in the Inbox.*

## In factory worktrees for this repo, git commit can fail with 'Author identity unknown'...

In factory worktrees for this repo, git commit can fail with 'Author identity unknown' because no user.name or user.email is configured. Read the owner's author identity from git log and pass it for that one commit with git -c user.name=... -c user.email=..., without changing git config.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-67, approved in the Inbox.*

## In factory worktrees on this machine `git commit` can fail with 'Author identity unknow...

In factory worktrees on this machine `git commit` can fail with 'Author identity unknown' (no user.name or user.email configured). Fix without editing config: `git -c user.name=... -c user.email=... commit`, using the author already on the repo's recent commits (`git log --format='%an <%ae>'`).

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-163, approved in the Inbox.*

## Symptom: `git commit` in a factory worktree fails with 'Author identity unknown'. Cause...

Symptom: `git commit` in a factory worktree fails with 'Author identity unknown'. Cause: no git user.name or user.email is configured in the builder environment. Fix used: set GIT_AUTHOR_* and GIT_COMMITTER_* for that one command to the repo owner's identity from `git log`, without changing git config; configuring the identity in the factory environment would remove the problem.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-165, approved in the Inbox.*

## Symptom: `git commit` in a factory worktree fails with 'Author identity unknown'. Cause...

Symptom: `git commit` in a factory worktree fails with 'Author identity unknown'. Cause: no git user.name or user.email is configured for the run. Fix: take the owner's noreply identity from `git log` and pass it with `git -c user.name=... -c user.email=... commit`, without writing git config.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-174, approved in the Inbox.*

## In factory worktrees `git commit` can fail with 'Author identity unknown' because no gi...

In factory worktrees `git commit` can fail with 'Author identity unknown' because no git user is configured. Fix: pass `-c user.name=... -c user.email=...` for that one commit, copying the author of recent commits (`git log -3 --format='%an <%ae>'`); do not write git config and do not add co-author trailers.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-178, approved in the Inbox.*

## In factory worktrees git commit can fail with 'Author identity unknown' (no user.name o...

In factory worktrees git commit can fail with 'Author identity unknown' (no user.name or user.email configured). Fix: pass git -c user.name=... -c user.email=... on that one commit, using the author shown in git log; do not change git config.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-182, approved in the Inbox.*

## git commit fails in factory worktrees with 'Author identity unknown' because no user.na...

git commit fails in factory worktrees with 'Author identity unknown' because no user.name/email is configured; commit with GIT_AUTHOR_NAME/EMAIL and GIT_COMMITTER_NAME/EMAIL set to the identity in git log, without editing git config.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-183, approved in the Inbox.*

## Symptom: git commit in a factory worktree fails with 'Author identity unknown'. Cause:...

Symptom: git commit in a factory worktree fails with 'Author identity unknown'. Cause: no user.name or user.email is configured. Fix: pass git -c user.name=... -c user.email=... for that commit, using the author shown in git log, without changing git config.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-241, approved in the Inbox.*

## Committing in a factory worktree fails with 'Author identity unknown' because no git us...

Committing in a factory worktree fails with 'Author identity unknown' because no git user is configured; pass -c user.name=... -c user.email=... with the author from git log rather than changing git config.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-189, approved in the Inbox.*

## In the factory worktrees `git commit` fails with 'Author identity unknown' because no u...

In the factory worktrees `git commit` fails with 'Author identity unknown' because no user.name/email is configured; set GIT_AUTHOR_NAME/EMAIL and GIT_COMMITTER_NAME/EMAIL to the GitHub noreply identity used on main for each commit, rather than changing git config.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-190, approved in the Inbox.*

## Commits in factory worktrees fail with 'Author identity unknown' because no git user is...

Commits in factory worktrees fail with 'Author identity unknown' because no git user is configured; commit with `git -c user.name=... -c user.email=...` using the author of recent commits (git log -1 --format='%an <%ae>') rather than changing the shared git config.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-161, approved in the Inbox.*

## Symptom: `manage.py makemigrations --check` (or `check`) fails with 'ImproperlyConfigur...

Symptom: `manage.py makemigrations --check` (or `check`) fails with 'ImproperlyConfigured: SECRET_KEY must be set when DEBUG is off'. Cause: only `manage.py test` runs without a key, and worktrees have no .env. Fix: prefix the command with DEBUG=True SECRET_KEY=local.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-50, approved in the Inbox.*

## Symptom: `manage.py runserver` with no .env fails with 'SECRET_KEY must be set when DEB...

Symptom: `manage.py runserver` with no .env fails with 'SECRET_KEY must be set when DEBUG is off'. Cause: DEBUG defaults off and only `manage.py test` gets the placeholder key. Fix: set DEBUG=True when serving the backend locally, and include it in card Verify commands.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-57, approved in the Inbox.*

## `manage.py makemigrations --check --dry-run` and `manage.py check` fail with 'SECRET_KE...

`manage.py makemigrations --check --dry-run` and `manage.py check` fail with 'SECRET_KEY must be set when DEBUG is off' in a clean shell (only `manage.py test` works without it). Prefix them with `DEBUG=True SECRET_KEY=local`.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-61, approved in the Inbox.*

## Symptom: `manage.py makemigrations --check --dry-run` exits 1 with ImproperlyConfigured...

Symptom: `manage.py makemigrations --check --dry-run` exits 1 with ImproperlyConfigured 'SECRET_KEY must be set when DEBUG is off' in a factory worktree. Cause: there is no .env, and only test runs get a default key. Fix: prefix it with `DEBUG=True SECRET_KEY=local`, and write card Verify commands that way.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-61, approved in the Inbox.*

## Symptom: `manage.py makemigrations --check --dry-run` exits 1 with 'SECRET_KEY must be...

Symptom: `manage.py makemigrations --check --dry-run` exits 1 with 'SECRET_KEY must be set when DEBUG is off', including when a card's Verify command runs it bare. Cause: no .env locally, and only test runs are exempt from the key requirement. Fix: prefix it with `DEBUG=True SECRET_KEY=local`, and write Verify commands that way.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-63, approved in the Inbox.*

## Symptom: `manage.py makemigrations --check --dry-run` (or `check`) fails with 'SECRET_K...

Symptom: `manage.py makemigrations --check --dry-run` (or `check`) fails with 'SECRET_KEY must be set when DEBUG is off'. Cause: there is no .env and only the test command gets a fallback key. Fix: prefix with `DEBUG=True SECRET_KEY=local`, including in card verification commands.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-164, approved in the Inbox.*

## Symptom: a card passes on its branch but CI fails on the pull request because CI tests...

Symptom: a card passes on its branch but CI fails on the pull request because CI tests the merge with main. Cause: a PR merged to main after the branch was cut added a test that depends on the behavior the card changes (here, #71's test expected the Clerk id in the public profile). Fix: before handoff, run git fetch and rebase onto origin/main, then rerun manage.py test apps.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-50, approved in the Inbox.*

## Symptom: a card that is green on its own branch fails CI on the pull request, because C...

Symptom: a card that is green on its own branch fails CI on the pull request, because CI tests the merge with main. Cause: a card merged after this branch was cut added a test that asserts the very field this card removes (here, #71's test expected the Clerk id in the public profile). Fix: before handing off, rebase onto origin/main and run the full suite there; grep newly merged tests for any field or route the card changes.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-50, approved in the Inbox.*

## A card that changes an API response can pass on its branch and fail CI, because CI test...

A card that changes an API response can pass on its branch and fail CI, because CI tests the merge with main and a newer main test may assert the old field (here tests_username.py expected the Clerk id in the public profile). Before handing off, fetch origin/main, rebase, and grep the tests for the removed fields.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-50, approved in the Inbox.*

## Main moves while a card waits for QA, and CI tests the merge with main, so a test merge...

Main moves while a card waits for QA, and CI tests the merge with main, so a test merged since the branch was cut can break it (here #71's test asserted the Clerk id this card removes). Before handing back, run `git fetch origin && git rebase origin/main` and run the full suite again.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-50, approved in the Inbox.*

## On this machine, Playwright MCP browser calls fail with 'chrome.dll: An Application Con...

On this machine, Playwright MCP browser calls fail with 'chrome.dll: An Application Control policy has blocked this file'. Launch 'C:/Program Files/Google/Chrome/Application/chrome.exe --headless=new --remote-debugging-port=<FACTORY_PORT+9>' and drive it over CDP with Node's built-in WebSocket instead.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-57, approved in the Inbox.*

## Playwright MCP's bundled Chromium fails to launch here (chrome.dll blocked by Applicati...

Playwright MCP's bundled Chromium fails to launch here (chrome.dll blocked by Application Control, exit 7); drive system Edge (C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe --headless=new --remote-debugging-port) over CDP from a Node script instead. DOM.setFileInputFiles picks real files and Fetch.fulfillRequest simulates server replies such as 413.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-167, approved in the Inbox.*

## Symptom: the frontend reads a response header such as Retry-After as null in the browse...

Symptom: the frontend reads a response header such as Retry-After as null in the browser although mocked Vitest tests pass. Cause: the frontend and backend are cross-origin and the header is not CORS-safelisted. Fix: list it in CORS_EXPOSE_HEADERS in backend/caughtondash/settings.py and test that the response carries Access-Control-Expose-Headers.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-169, approved in the Inbox.*

## Symptom: the frontend reads a response header (such as Retry-After) and the Vitest test...

Symptom: the frontend reads a response header (such as Retry-After) and the Vitest tests pass, but in a real browser the header reads as null. Cause: the frontend (Vercel or :5173) and backend (Render or :8000) are on different origins, and django-cors-headers exposes only headers listed in CORS_EXPOSE_HEADERS. Fix: add the header to CORS_EXPOSE_HEADERS in backend/caughtondash/settings.py and test it with a request sent with HTTP_ORIGIN='http://localhost:5173'.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-169, approved in the Inbox.*

## Stored Supabase public URLs in CaughtOnDash hold the raw uploaded file name (apps/stora...

Stored Supabase public URLs in CaughtOnDash hold the raw uploaded file name (apps/storage.py public_object_url does no percent-encoding), so never run urlsplit/unquote on them to recover an object key: that cuts names at '?' or '#' and decodes literal '%XX'. Take the text after '/storage/v1/object/public/<bucket>/' verbatim.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-175, approved in the Inbox.*

## Symptom: a storage key read back from a Supabase public URL is cut off at # or ?, or a...

Symptom: a storage key read back from a Supabase public URL is cut off at # or ?, or a literal %20 becomes a space. Cause: storage.public_object_url writes the object path raw, but storage.object_path_from_public_url parses and percent-decodes it. Fix: take the raw text after '/storage/v1/object/public/{bucket}/', as cleanup._public_path_from_url does, and test file names with #, ? and %20.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-172, approved in the Inbox.*

## Symptom: a card is sent back as CI failed but the log says 'No failed workflow run foun...

Symptom: a card is sent back as CI failed but the log says 'No failed workflow run found'. Cause: the red check is the Vercel commit status 'Deployment rate limited — retry in 24 hours', not GitHub Actions. Fix: confirm with `gh pr view <n> --json statusCheckRollup`, change no code, and wait for the limit to reset before re-running the deployment.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-178, approved in the Inbox.*

## A red 'Vercel' status reading 'Deployment rate limited' with no failed GitHub Actions r...

A red 'Vercel' status reading 'Deployment rate limited' with no failed GitHub Actions run is an account build limit, not a code failure: do not dispatch a CI repair; re-run the deployment after the limit resets.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-178, approved in the Inbox.*

## Symptom: a PR is reported as CI failed but no GitHub Actions run failed; the 'Vercel' c...

Symptom: a PR is reported as CI failed but no GitHub Actions run failed; the 'Vercel' commit status says 'Deployment rate limited — retry in 24 hours'. Cause: Vercel's build rate limit, not the branch. Fix: change no code; check `gh pr checks <n>` and re-run the Vercel deployment after the limit resets.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-179, approved in the Inbox.*

## Symptom: the factory reports CI failed but the log says 'No failed workflow run found'....

Symptom: the factory reports CI failed but the log says 'No failed workflow run found'. Cause seen on PR #98: the red check was the Vercel commit status ('Deployment rate limited, retry in 24 hours'), not GitHub Actions. Fix: check `gh pr checks`, and re-run the Vercel deployment after the limit resets rather than changing code.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-179, approved in the Inbox.*

## Symptom: a card is sent to fix_ci with the log 'No failed workflow run found for this b...

Symptom: a card is sent to fix_ci with the log 'No failed workflow run found for this branch.'. Cause: the only red check is an external commit status such as Vercel's 'Deployment rate limited', not a GitHub Actions run. Fix: change no code; confirm with `gh pr view <n> --json statusCheckRollup`, re-run the deployment after the limit resets, and do not queue further fix_ci runs for it.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-179, approved in the Inbox.*

## Symptom: frontend/src/__tests__/devAuth.test.jsx 'Clerk mode is unchanged when the vari...

Symptom: frontend/src/__tests__/devAuth.test.jsx 'Clerk mode is unchanged when the variable is unset' sometimes fails with expected undefined to be 'Bearer test-session-token' (line 136). Likely cause (unconfirmed): the earlier main.jsx test mounts an app it never unmounts, and its late dev-mode feed request lands in the next test's fetch mock. Likely fix: unmount that root at the end of the main.jsx test. It is not caused by the branch under test.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-178, approved in the Inbox.*

## Symptom: devAuth.test.jsx 'Clerk mode is unchanged when the variable is unset' fails no...

Symptom: devAuth.test.jsx 'Clerk mode is unchanged when the variable is unset' fails now and then with Authorization undefined. Cause: the preceding main.jsx mount test never unmounts its dev-mode app, whose late token-less fetches land in the next test's fetch mock. Fix: unmount that root inside the main.jsx test.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-181, approved in the Inbox.*

## Symptom: CI 'Frontend (tests and build)' fails in devAuth.test.jsx 'Clerk mode is uncha...

Symptom: CI 'Frontend (tests and build)' fails in devAuth.test.jsx 'Clerk mode is unchanged when the variable is unset' with Authorization undefined. Cause: the preceding main.jsx test leaves its dev-mode app mounted, and its late fetches reach the next test's mock. Fix: unmount that root or isolate the test in its own file; on an unrelated card, rerun the job.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-181, approved in the Inbox.*

## Flaky CI: devAuth.test.jsx 'Clerk mode is unchanged when the variable is unset' fails w...

Flaky CI: devAuth.test.jsx 'Clerk mode is unchanged when the variable is unset' fails with Authorization undefined. Cause: the main.jsx test in the same file never unmounts its dev-mode app, so its late /api/feed/ call lands in the next test's fetch mock. Fix: unmount that root in the test (separate card); until then rerun the job.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-181, approved in the Inbox.*

## Symptom: devAuth.test.jsx 'Clerk mode is unchanged when the variable is unset' intermit...

Symptom: devAuth.test.jsx 'Clerk mode is unchanged when the variable is unset' intermittently gets an undefined Authorization header (about 3-5% of full Vitest runs, not seen running the file alone). Cause: a dev-mode app from an earlier test (the call carries X-Clerk-User-Id: dev-qa; likely the never-unmounted main.jsx test) calls /api/feed/ late, into the next test's fetch mock. Fix: make the main.jsx test wait for its /api/feed/ call before it ends.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-192, approved in the Inbox.*

## Symptom: in a newly created virtualenv on the factory's Windows machine, 8 photo tests...

Symptom: in a newly created virtualenv on the factory's Windows machine, 8 photo tests in apps/incidents/tests_photos fail with 'DLL load failed while importing _pillow_heif: An Application Control policy has blocked this file'. Cause: Smart App Control blocks the freshly installed pillow-heif binary (`import pillow_heif` alone still succeeds, so it is not a useful check). Fix: run tests with BACKEND_PYTHON and compare its pip freeze with requirements.txt; do not try to bypass the policy.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-184, approved in the Inbox.*

## On the factory's Windows host, `manage.py test apps` shows 8 failures/errors in apps.in...

On the factory's Windows host, `manage.py test apps` shows 8 failures/errors in apps.incidents.tests_photos with 'ImportError: DLL load failed while importing _pillow_heif: An Application Control policy has blocked this file'. It is the OS blocking the DLL, not a code regression; CI on GitHub Actions is the authoritative run for those tests.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-172, approved in the Inbox.*

## On the factory's Windows machine, 8 tests in apps.incidents.tests_photos fail (4 failur...

On the factory's Windows machine, 8 tests in apps.incidents.tests_photos fail (4 failures, 4 errors; 'The photo could not be read', 400 != 201) because a Windows Application Control policy blocks the _pillow_heif DLL in BACKEND_PYTHON. They fail the same way on an untouched base, so it is the environment and not the card's change. A person needs to allow the DLL.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-207, approved in the Inbox.*

## On the factory's Windows machine, 8 tests in apps.incidents.tests_photos fail (4 errors...

On the factory's Windows machine, 8 tests in apps.incidents.tests_photos fail (4 errors, 4 failures) because Windows Application Control blocks the _pillow_heif DLL ('DLL load failed'). It is not caused by the branch. Because the test command chains with &&, run the frontend steps separately.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-208, approved in the Inbox.*

## On the factory's Windows machine, 8 tests in apps.incidents.tests_photos fail or error...

On the factory's Windows machine, 8 tests in apps.incidents.tests_photos fail or error (400 'The photo could not be read', or ImportError on _pillow_heif) because an Application Control policy blocks the pillow_heif DLL. It is environmental: confirm the ImportError in the output and do not debug it as a code regression.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-234, approved in the Inbox.*

## On this Windows machine, 8 tests in apps.incidents.tests_photos fail (4 failures, 4 err...

On this Windows machine, 8 tests in apps.incidents.tests_photos fail (4 failures, 4 errors) because Application Control blocks the pillow_heif DLL; they fail the same way on origin/dev. Because of this the chained backend-then-frontend test command stops early, so run the frontend checks separately.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-234, approved in the Inbox.*

## On the factory's Windows machine, 8 tests in backend/apps/incidents/tests_photos.py can...

On the factory's Windows machine, 8 tests in backend/apps/incidents/tests_photos.py can fail because an Application Control policy blocks the _pillow_heif DLL (check with: "$BACKEND_PYTHON" -c "import _pillow_heif"; a plain import of pillow_heif hides the error). It is environmental: do not change code or try to get around the policy; run the other apps' tests, report the failures, and rely on CI for the photo tests.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-237, approved in the Inbox.*

## On the factory's Windows machine, 8 tests in backend/apps/incidents/tests_photos.py fai...

On the factory's Windows machine, 8 tests in backend/apps/incidents/tests_photos.py fail because Application Control blocks the _pillow_heif DLL (ImportError: DLL load failed). This is the machine, not the code: check that the CI Backend job passed, and run `manage.py test apps.<app>` for the apps you changed.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-237, approved in the Inbox.*

## On the factory's Windows machine, apps.incidents.tests_photos fails (seen: 4 errors, 4...

On the factory's Windows machine, apps.incidents.tests_photos fails (seen: 4 errors, 4 failures) because an Application Control policy blocks the _pillow_heif DLL in BACKEND_PYTHON ('ImportError: DLL load failed while importing _pillow_heif'). A person needs to allow the DLL; until then, check the other apps' tests separately and report the photo failures.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-238, approved in the Inbox.*

## On the factory's Windows machine, 8 tests in backend/apps/incidents/tests_photos.py (4...

On the factory's Windows machine, 8 tests in backend/apps/incidents/tests_photos.py (4 errors, 4 failures) fail because Application Control blocks the _pillow_heif DLL. It is an environment problem, not the card's change: check that the failures are only those, and rely on CI for the photo tests.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-238, approved in the Inbox.*

## On this Windows machine `manage.py test apps` always shows 4 failures and 4 errors in a...

On this Windows machine `manage.py test apps` always shows 4 failures and 4 errors in apps.incidents.tests_photos, because Windows Application Control blocks the _pillow_heif DLL ('DLL load failed while importing _pillow_heif'). This is environmental: judge a card on the other suites and on CI.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-238, approved in the Inbox.*

## A QA run that starts runserver in backend/ must stop it and delete backend/db.sqlite3 (...

A QA run that starts runserver in backend/ must stop it and delete backend/db.sqlite3 (with -shm/-wal) before finishing; otherwise the next attempt's `git clean -fdx` fails with 'failed to remove backend/db.sqlite3: Invalid argument' because the file is still open on Windows.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-56, approved in the Inbox.*

## Symptom: autoqa's git clean -fdxq fails with 'failed to remove backend/db.sqlite3(-wal/...

Symptom: autoqa's git clean -fdxq fails with 'failed to remove backend/db.sqlite3(-wal/-shm): Invalid argument'. Cause: QA ran migrate/runserver from the checkout, so the SQLite file and its WAL files were created in backend/ and left locked by a still-running server. Fix: point the DB outside the checkout with a settings wrapper (DJANGO_SETTINGS_MODULE=qa_settings on PYTHONPATH, `from caughtondash.settings import *` then set DATABASES['default']['NAME']; DATABASE_URL cannot be used because settings force the postgresql engine), set PYTHONDONTWRITEBYTECODE=1, and kill every server before finishing.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-17, from FAC-53, approved in the Inbox.*

## Symptom: a full Vitest run occasionally fails one test in frontend/src/__tests__/commen...

Symptom: a full Vitest run occasionally fails one test in frontend/src/__tests__/comments.test.jsx ('replying from the Admin list') with no Admin button found. Cause unconfirmed, seen once in about 20 runs. Fix: on an unrelated card, rerun the tests rather than changing code.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-18, from FAC-287, approved in the Inbox.*

## Symptom: full Vitest runs occasionally fail in comments.test.jsx 'replying from the Adm...

Symptom: full Vitest runs occasionally fail in comments.test.jsx 'replying from the Admin list' (Admin button not found) or uploadFailure.test.jsx 'deletes the record and keeps the form when the file upload is refused' (error text not found). Cause: findBy waits time out when the machine is loaded; it reproduces on origin/dev with 8 parallel suite runs (seen 2026-12-17). Fix: rerun, and file a card to harden these two tests.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-18, from FAC-286, approved in the Inbox.*

## Symptom: a full `npx vitest run` in frontend occasionally fails 1-2 of 237 tests, in co...

Symptom: a full `npx vitest run` in frontend occasionally fails 1-2 of 237 tests, in comments.test.jsx (Admin button not found) or uploadFailure.test.jsx (upload error text not found). Likely cause, not proven: Testing Library's default 1-second findBy wait expiring on a busy machine. What to do: before blaming a change, rerun and compare against the base; one of these failures also reproduced on the base config under CPU load.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-18, from FAC-287, approved in the Inbox.*

## Symptom: two backend CORS tests (apps.feed.tests_cors and apps.videos.tests_db_unavaila...

Symptom: two backend CORS tests (apps.feed.tests_cors and apps.videos.tests_db_unavailable) fail with KeyError 'access-control-allow-origin'. Cause: CORS_ALLOWED_ORIGINS is exported in the shell for the local QA server. Fix: run manage.py test apps without that variable and set it only on the runserver command.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-18, from FAC-303, approved in the Inbox.*

## Symptom: two backend CORS tests (apps.feed.tests_cors and apps.videos.tests_db_unavaila...

Symptom: two backend CORS tests (apps.feed.tests_cors and apps.videos.tests_db_unavailable) error with KeyError 'access-control-allow-origin'. Cause: CORS_ALLOWED_ORIGINS was exported in the shell for the QA server, and the tests expect the default http://localhost:5173. Fix: set the QA server variables only on the runserver command and run manage.py test without them.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-18, from FAC-315, approved in the Inbox.*

## Symptom: a message shown at the top of a page after an in-app page switch passes Vitest...

Symptom: a message shown at the top of a page after an in-app page switch passes Vitest but is off screen for users. Cause: App switches pages through activePage state and nothing resets the scroll position, and jsdom has no layout. Check it in a real browser with several posts in the feed, after scrolling to the button that triggers the switch.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-18, from FAC-307, approved in the Inbox.*

## Symptom: content at the top of a page is off screen right after an in-app page switch....

Symptom: content at the top of a page is off screen right after an in-app page switch. Cause: App.jsx swaps pages in React state with no scroll handling, so the browser keeps the previous page's scroll position; jsdom has no layout and an empty feed is too short to show it. Fix: scroll to the top when the page opens (see FeedPage.jsx), and check in a real browser from a scrolled-down page with several posts.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-18, from FAC-307, approved in the Inbox.*

## Symptom: `dotnet test CaughtOnDash.Worker.Core.Tests` aborts with 'You must install or...

Symptom: `dotnet test CaughtOnDash.Worker.Core.Tests` aborts with 'You must install or update .NET' (only Microsoft.NETCore.App 10 is installed), and with DOTNET_ROLL_FORWARD=Major it reports 'No test is available' because Application Control blocks the freshly built test DLL (0x800711C7). Cause: the factory machine's runtime and policy, not the code. Fix: confirm the tests compile with `dotnet build CaughtOnDash.Worker.Core.Tests`, do not try to get around the policy, and rely on CI's 'Desktop worker (.NET)' job.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-18, from FAC-450, approved in the Inbox.*

## On the factory machine, `dotnet test` for desktop_worker builds (only .NET 10 is instal...

On the factory machine, `dotnet test` for desktop_worker builds (only .NET 10 is installed, so set DOTNET_ROLL_FORWARD=Major), but Smart App Control blocks loading the built DLLs (0x800711C7) wherever they are written. Building inside the checkout would also dirty it (bin/obj are not gitignored). Take .NET test evidence from the PR's CI 'Desktop worker (.NET)' job (`gh run view <run> --job <job> --log`).

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-20, from FAC-493, approved in the Inbox.*

## Symptom: on main-pc, C# worker tests either report 'No test is available' or all fail w...

Symptom: on main-pc, C# worker tests either report 'No test is available' or all fail with 0 passed and FileLoadException 0x800711C7, in the worktree and also from a temp copy (seen 2026-12-22, card 718). Cause: Windows Application Control blocks the freshly built test or Core DLL; it is not a code failure. Fix: do not try to get round it; check the build succeeds and rely on CI's 'Desktop worker (.NET)' job.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-23, from FAC-718, approved in the Inbox.*

## Symptom: apps.videos.tests_search test_liked_flag_is_right_on_a_later_page fails now an...

Symptom: apps.videos.tests_search test_liked_flag_is_right_on_a_later_page fails now and then on the factory Windows machine (liked False, wrong video id on page 2), seen 2026-12-22 on a frontend-only branch; a rerun passes. Likely cause (unconfirmed): the two videos get the same created_at and search orders only by -created_at. Likely fix: give the test videos distinct created_at values or add an id tiebreak to the ordering.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-23, from FAC-689, approved in the Inbox.*

## Symptom: backend test apps.videos.tests_search test_liked_flag_is_right_on_a_later_page...

Symptom: backend test apps.videos.tests_search test_liked_flag_is_right_on_a_later_page fails intermittently on Windows (6 of 25 runs of its class). Likely cause: two videos created back to back get the same created_at because the Windows clock is coarse, and search orders only by rank and created_at. Fix: rerun to confirm it is this test; do not debug it as a regression of an unrelated card.

Archived on 2026-12-27 from failure-patterns.md: joined.

*2026-12-23, from FAC-789, approved in the Inbox.*

## The factory's plan check rejects angle-bracket placeholders like <id> anywhere in a pla...

The factory's plan check rejects angle-bracket placeholders like <id> anywhere in a plan; write URL paths with concrete names such as {video_id} or the test's {self.private.id}.

Archived on 2026-12-27 from model-notes.md: joined.

*2026-12-17, from FAC-47, approved in the Inbox.*

## The plan checker flags any angle-bracket text such as <name> or <username> as a placeho...

The plan checker flags any angle-bracket text such as <name> or <username> as a placeholder, even inside route patterns; write routes as /api/auth/profiles/{username}/ and use concrete values in criteria.

Archived on 2026-12-27 from model-notes.md: joined.

*2026-12-17, from FAC-50, approved in the Inbox.*

## The factory's plan check rejects any angle-bracket token in plan text (for example a JS...

The factory's plan check rejects any angle-bracket token in plan text (for example a JSX tag like <SignIn> or a slot like <dev id>) as placeholder text; write component and value names in plain words and use $VAR for shell values.

Archived on 2026-12-27 from model-notes.md: joined.

*2026-12-17, from FAC-57, approved in the Inbox.*

## The factory's plan check rejects angle-bracket placeholders like <created_at iso> anywh...

The factory's plan check rejects angle-bracket placeholders like <created_at iso> anywhere in plan text; write concrete example values instead.

Archived on 2026-12-27 from model-notes.md: joined.

*2026-12-17, from FAC-64, approved in the Inbox.*

## The factory's plan check reads any angle-bracket text such as a JSX element or an HTML...

The factory's plan check reads any angle-bracket text such as a JSX element or an HTML tag name as a placeholder; in plan JSON, write 'the CommentNode component' or 'the video element' instead of putting the tag in angle brackets.

Archived on 2026-12-27 from model-notes.md: joined.

*2026-12-17, from FAC-69, approved in the Inbox.*

## In a PM plan file, do not write JSX tags such as a component name in angle brackets: th...

In a PM plan file, do not write JSX tags such as a component name in angle brackets: the factory's plan check reads them as placeholder text and rejects the plan. Write 'the SearchPage component' instead.

Archived on 2026-12-27 from model-notes.md: joined.

*2026-12-18, from FAC-292, approved in the Inbox.*

## The factory's plan check rejects angle-bracket placeholders such as <video_id> anywhere...

The factory's plan check rejects angle-bracket placeholders such as <video_id> anywhere in a task, including route paths in interfaces and criteria; write {video_id} or a concrete example instead.

Archived on 2026-12-27 from model-notes.md: joined.

*2026-12-18, from FAC-371, approved in the Inbox.*

## The plan checker rejects any <...> text in plan files, including <x> inside a quoted er...

The plan checker rejects any <...> text in plan files, including <x> inside a quoted error message; write real values or {name} instead.

Archived on 2026-12-27 from model-notes.md: joined.

*2026-12-18, from FAC-373, approved in the Inbox.*

## The factory's plan check rejects any angle-bracket placeholder such as '<engine path>'...

The factory's plan check rejects any angle-bracket placeholder such as '<engine path>' or '<reason>' anywhere in a task, including decisions and data fields; write concrete example names instead.

Archived on 2026-12-27 from model-notes.md: joined.

*2026-12-20, from FAC-491, approved in the Inbox.*

## Symptom: an eval cache keyed on `analyze.py --version` mixes versions. Cause: since FAC...

Symptom: an eval cache keyed on `analyze.py --version` mixes versions. Cause: since FAC-449 analyze.py's --version prints detect-X+badas-open but results made without BADAS-Open (--no-detect, no CUDA, no badas package) report the base version detect-X in metadata.analyzer_version. Fix: key caches on the version each result reports, never on --version alone.

Archived on 2026-12-28 from failure-patterns.md: joined.

*2026-12-18, from FAC-445, approved in the Inbox.*

## Symptom: a cache keyed by analyzer version never hits on hosts without the BADAS risk m...

Symptom: a cache keyed by analyzer version never hits on hosts without the BADAS risk model. Cause: analyze.py --version prints detect-X+badas-open, but results made without the model (no CUDA or badas, or --no-detect) report the base version detect-X, so the folder written to and the folder looked up in differ. Fix: write and look up with the same key, the version the host will report, found from `analyze.py --risk-check` (base version when it prints unavailable) before any clip runs.

Archived on 2026-12-28 from failure-patterns.md: joined.

*2026-12-18, from FAC-445, approved in the Inbox.*
