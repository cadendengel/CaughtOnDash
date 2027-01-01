# Failure patterns

Failures seen here before: the symptom, the cause, and the fix that worked. Kept by the factory: entries are approved by a person in the Inbox.

## On this Windows checkout, Git Bash `sed -i` silently rewrites CRLF working files (e.g....

On this Windows checkout, Git Bash `sed -i` silently rewrites CRLF working files (e.g. backend/apps/videos/views.py) as LF, and appended heredoc text is LF too. Cause: MSYS text handling. Fix: prefer the Edit tool, or run `sed -i 's/\r*$/\r/' <file>` afterwards and confirm with `file <file>`.

*2026-12-17, from FAC-49, approved in the Inbox.*

## A requests timeout=(connect, read) applies the connect value while the request body is...

A requests timeout=(connect, read) applies the connect value while the request body is sent: over HTTPS, a bytes or files= body must be fully sent within it, so large uploads abort with 'The write operation timed out'. Send the body as a file object (data=BytesIO) so the limit applies per block. Mocked tests do not catch this.

*2026-12-17, from FAC-53, approved in the Inbox.*

## On this Windows host a freshly created venv's pip.exe is blocked by Application Control...

On this Windows host a freshly created venv's pip.exe is blocked by Application Control ('An Application Control policy has blocked this file'); use '.venv/Scripts/python -m pip install -r requirements.txt' to exercise the README's install step. Also: tokenize-comparing a CRLF checkout against a git-show LF blob reports spurious NEWLINE diffs; compare two git-show blobs instead.

*2026-12-17, from FAC-67, approved in the Inbox.*

## Browser check on this machine: symptom, the page at your dev port is another app; cause...

Browser check on this machine: symptom, the page at your dev port is another app; cause, a concurrent run already holds FACTORY_PORT and Vite with --strictPort exits; fix, check the Vite log and use another port in the FACTORY_PORT range. Signed-in screens render without Clerk when the Vite dev server has VITE_DEV_AUTH_USER_ID set.

*2026-12-17, from FAC-169, approved in the Inbox.*

## An async React loader with a retry timer (frontend/src/App.jsx loadFeed) must ignore an...

An async React loader with a retry timer (frontend/src/App.jsx loadFeed) must ignore answers from calls a newer call has replaced, for example with a request sequence ref. Clearing the timer when a call starts does not stop an older in-flight request from changing state or setting a new timer when it answers late. Also keep fetch failures and res.json() failures in separate try blocks so a parse error is not treated as an outage.

*2026-12-17, from FAC-169, approved in the Inbox.*

## Renaming a GitHub Actions job's name in .github/workflows/ci.yml breaks main's branch p...

Renaming a GitHub Actions job's name in .github/workflows/ci.yml breaks main's branch protection, which requires the checks 'Analyzer (Python)', 'Backend (Django)', 'Desktop worker (.NET)' and 'Frontend (tests and build)' by exact name; PRs into the unprotected dev branch don't show this. Keep job names unchanged unless a person updates branch protection at release.

*2026-12-17, from FAC-178, approved in the Inbox.*

## Symptom: a card's Verify commands that diff against main report other cards' changes or...

Symptom: a card's Verify commands that diff against main report other cards' changes or wrong line counts. Cause: card branches are built on origin/dev, which can be many commits ahead of main. Fix: write and run such criteria against origin/dev...HEAD.

*2026-12-17, from FAC-186, approved in the Inbox.*

## In Vitest/RTL tests, findByText('<typed text>') right after typing into a React textare...

In Vitest/RTL tests, findByText('<typed text>') right after typing into a React textarea matches the textarea itself (React copies the value into its text content), so the test passes even when the feature is broken. Wait for the composer to close (queryByPlaceholderText(...) is null) before asserting the posted text.

*2026-12-17, from FAC-190, approved in the Inbox.*

## CI's frontend job runs `npm run lint` (eslint over the whole frontend) before the tests...

CI's frontend job runs `npm run lint` (eslint over the whole frontend) before the tests and build, which the documented test command and FACTORY.md leave out. Moving code out of App.jsx can leave unused imports there that fail only in CI, so run `cd frontend && npm run lint` before committing.

*2026-12-17, from FAC-191, approved in the Inbox.*

## Under Git Bash on Windows, an environment value that starts with '/' (for example CLERK...

Under Git Bash on Windows, an environment value that starts with '/' (for example CLERK_ISSUER=/) is rewritten into a Windows path before Python sees it, which gives false results. Set such values from inside Python or use MSYS_NO_PATHCONV=1, and pass script paths as C:/... rather than /c/....

*2026-12-17, from FAC-161, approved in the Inbox.*

## Symptom: a bug card describes behaviour that dev has already fixed (card #208, fixed by...

Symptom: a bug card describes behaviour that dev has already fixed (card #208, fixed by FAC-61) while main still has it. Cause: main lags dev. Fix: check the reported code on both origin/dev and origin/main before sizing or building.

*2026-12-17, from FAC-208, approved in the Inbox.*

## Backend tests run on SQLite, which does not enforce CharField/URLField max_length, but...

Backend tests run on SQLite, which does not enforce CharField/URLField max_length, but production PostgreSQL does (URLField with no max_length is varchar(200)). Code that saves a computed URL or path after an outside side effect (a storage move or upload) must check len(value) against Model._meta.get_field(name).max_length before the side effect, and its tests must assert the length directly.

*2026-12-17, from FAC-172, approved in the Inbox.*

## Symptom: a helper script saved as $TEMP/p1.py or p2.py suddenly holds another project's...

Symptom: a helper script saved as $TEMP/p1.py or p2.py suddenly holds another project's code. Cause: factory runs going at the same time share one Windows TEMP folder, so generic file names collide. Fix: create a private folder with mktemp -d "$TEMP/fac<card>-XXXXXX", keep scratch files there, and delete it at the end.

*2026-12-18, from FAC-260, approved in the Inbox.*

## Symptom: npm run lint fails with react-refresh/only-export-components on a shared test...

Symptom: npm run lint fails with react-refresh/only-export-components on a shared test helper in frontend/src/__tests__/helpers/. Cause: the rule applies to .jsx files that export hooks or functions beside components, test helpers included. Fix: name the helper .js and build elements with React's createElement.

*2026-12-18, from FAC-289, approved in the Inbox.*

## Symptom: a page or card scrolls sideways or clips its content at 390 px although the wi...

Symptom: a page or card scrolls sideways or clips its content at 390 px although the wide table inside it has overflow-x-auto. Cause: a Tailwind `grid` with no column template (such as PAGE_CONTENT in frontend/src/ui.js) has an auto column that grows to its widest content, including long unbroken file-name titles. Fix: add grid-cols-1 (minmax(0, 1fr)) to that grid and wrap-anywhere to user-supplied titles, then check scrollWidth in a real browser, because jsdom does no layout.

*2026-12-18, from FAC-303, approved in the Inbox.*

## Symptom: a seed script piped into `manage.py shell < seed.py` silently skips its last f...

Symptom: a seed script piped into `manage.py shell < seed.py` silently skips its last for loop, so the local feed stays empty. Cause: with piped input the shell runs as an interactive console, and an indented block at the end of the file needs a closing blank line. Fix: run `manage.py shell -c "$(cat seed.py)"` and check the row count through the API before testing.

*2026-12-18, from FAC-307, approved in the Inbox.*

## Symptom: after adding a key to the publish_analysis_state payload, apps.videos.tests_pr...

Symptom: after adding a key to the publish_analysis_state payload, apps.videos.tests_private_media SocketTests fail as well as tests_live_status. Cause: both assert the exact payload key set. Fix: grep backend tests for 'duration_seconds', 'thumbnail_url' key sets and update every one. Also: on this CRLF checkout use the Edit tool, since even a no-op sed -i rewrites line endings.

*2026-12-18, from FAC-367, approved in the Inbox.*

## Symptom: Python analyzer tests error on import of numpy or cv2 in a factory worktree. C...

Symptom: Python analyzer tests error on import of numpy or cv2 in a factory worktree. Cause: neither the default python nor BACKEND_PYTHON has the analyzer's requirements. Fix: create a venv at the worktree root (`python -m venv .venv`, which is gitignored), then run `.venv/Scripts/python -m pip install numpy opencv-python-headless pillow pillow-heif`; installing takes about a minute.

*2026-12-18, from FAC-438, approved in the Inbox.*

## Playwright MCP screenshots with a bare filename land in the checkout root, not .playwri...

Playwright MCP screenshots with a bare filename land in the checkout root, not .playwright-mcp, and dirty git status; always pass filename '.playwright-mcp/<name>.png' and move it to the run folder.

*2026-12-18, from FAC-438, approved in the Inbox.*

## Analyzer CI runs an older Python than the local analyzer venv: Path.read_text(newline=)...

Analyzer CI runs an older Python than the local analyzer venv: Path.read_text(newline=) needs 3.13 (write_text newline needs 3.10). In analyzer tests that check exact newlines, use write_bytes/read_bytes.

*2026-12-18, from FAC-446, approved in the Inbox.*

## Symptom: an analyzer test that mocks <module>.subprocess.run fails with KeyError or odd...

Symptom: an analyzer test that mocks <module>.subprocess.run fails with KeyError or odd output from platform.py. Cause: the mock replaces subprocess.run for the whole process, and on Windows with Python 3.11 a lazy `np.testing` import calls platform.machine(), which runs a program. Fix: import from numpy.testing at the top of the test file.

*2026-12-22, from FAC-692, approved in the Inbox.*

## Symptom: on main-pc, `dotnet test --collect:"XPlat Code Coverage"` fails all desktop wo...

Symptom: on main-pc, `dotnet test --collect:"XPlat Code Coverage"` fails all desktop worker tests with 'An Application Control policy has blocked this file' (0x800711C7) and the coverage file shows 0%. Cause: Windows blocks the DLL that coverlet rewrites. Fix: do not work around the policy; run without the collector to check the tests and read coverage from the pull request's CI run.

*2026-12-23, from FAC-657, approved in the Inbox.*

## Symptom: the Vitest 5 coverage text table omits a file that is 100% covered (seen with...

Symptom: the Vitest 5 coverage text table omits a file that is 100% covered (seen with src/upload/videoPreview.js), even with --coverage.skipFull=false, so a card criterion that expects every file in the table looks unmet. Likely cause (unconfirmed): the reporter skips full files when an agent runs it. Fix: add --coverage.reporter=json-summary and read coverage-summary.json in the reports directory.

*2026-12-23, from FAC-689, approved in the Inbox.*

## In Git Bash on Windows, `git cat-file -e origin/dev:.github/...` fails with 'Not a vali...

In Git Bash on Windows, `git cat-file -e origin/dev:.github/...` fails with 'Not a valid object name' because MSYS rewrites the rev:path argument, which looks like the file is absent. Use `git ls-tree -r --name-only origin/dev -- <path>` or set MSYS_NO_PATHCONV=1.

*2026-12-23, from FAC-657, approved in the Inbox.*

## Symptom: git clone of the shared CaughtOnDash .git folder from a factory worktree fails...

Symptom: git clone of the shared CaughtOnDash .git folder from a factory worktree fails with 'dubious ownership', and a rehearsal script without set -e then runs its git commands in the card's own worktree. Cause: the shared .git folder has another owner, and the failed cd is ignored. Fix: clone from the GitHub URL into a temp folder and start every rehearsal script with set -e.

*2026-12-23, from FAC-786, approved in the Inbox.*

## Symptom: git diff --name-only A B -- 'backend/apps/*/migrations/' prints nothing althou...

Symptom: git diff --name-only A B -- 'backend/apps/*/migrations/' prints nothing although migrations changed. Cause: a git pathspec with a wildcard and a trailing slash does not match the files inside the folder. Fix: end it with /*, as in 'backend/apps/*/migrations/*', and test the command on a range known to contain a migration (b8e2095~1 to origin/main).

*2026-12-23, from FAC-786, approved in the Inbox.*

## Symptom: a backend test that creates rows back to back and expects newest-first order f...

Symptom: a backend test that creates rows back to back and expects newest-first order fails now and then on Windows. Cause: the rows can get equal created_at values, and ids are random UUIDs, so an id tie-breaker does not restore creation order. Fix: set distinct created_at values with queryset.update(), and prove it by running the test repeatedly with django.utils.timezone.now replaced by a fixed time.

*2026-12-23, from FAC-817, approved in the Inbox.*

## Symptom: a test that guards against committing private ids passes although real ids are...

Symptom: a test that guards against committing private ids passes although real ids are in the file. Cause: its pattern and its sample were both written by hand from one id form (nexar-<digit>), while golden.py draft --nexar-split writes nexar-<split>-<id>. Fix: generate the guard's sample ids with the code that creates them, and refuse everything outside a list of allowed names.

*2026-12-23, from FAC-505, approved in the Inbox.*

## Symptom: a word-list filter such as desktop_worker/analyzer/narrative_rules.py drops ha...

Symptom: a word-list filter such as desktop_worker/analyzer/narrative_rules.py drops harmless sentences, for example every one with 'yellow'. Cause: an open-ended stem like yell\w* also matches unrelated words. Fix: list the endings, as in yell(?:s|ed|ing)?, and add a safe sentence with the look-alike word to KEPT in test_narrative_rules.py.

*2026-12-26, from FAC-1370.*

## Symptom: `git commit` in a factory worktree fails with 'Author identity unknown'. Cause...

Symptom: `git commit` in a factory worktree fails with 'Author identity unknown'. Cause: no git user.name or user.email is configured for the run. Fix: read the owner's author identity (the GitHub noreply identity used on main) from recent commits with `git log -1 --format='%an <%ae>'` and pass it for that one commit, either with `git -c user.name=... -c user.email=... commit` or by setting GIT_AUTHOR_NAME, GIT_AUTHOR_EMAIL, GIT_COMMITTER_NAME and GIT_COMMITTER_EMAIL for that command. Do not write git config, which is shared, and add no co-author trailers. Configuring the identity in the factory environment would remove the problem.

*2026-12-17, from FAC-47, FAC-48, FAC-56, FAC-60, FAC-62, FAC-67, FAC-163, FAC-165, FAC-174, FAC-178, FAC-182, FAC-183, FAC-241, FAC-189, FAC-190, FAC-161, added to on 2026-12-27.*


## Symptom: `manage.py makemigrations --check --dry-run`, `manage.py check` or `manage.py...

Symptom: `manage.py makemigrations --check --dry-run`, `manage.py check` or `manage.py runserver` fails (exit 1) with 'ImproperlyConfigured: SECRET_KEY must be set when DEBUG is off' in a factory worktree, including when a card's Verify command runs it bare. Cause: worktrees have no .env, DEBUG defaults to off, and only `manage.py test` gets a placeholder key. Fix: prefix `makemigrations --check` and `check` with `DEBUG=True SECRET_KEY=local`; set DEBUG=True when serving the backend locally with runserver. Write card Verify commands that way too.

*2026-12-17, from FAC-50, FAC-57, FAC-61, FAC-63, FAC-164, added to on 2026-12-27.*


## Symptom: a card that is green on its own branch fails CI on the pull request. Cause: CI...

Symptom: a card that is green on its own branch fails CI on the pull request. Cause: CI tests the merge with main, and main moves while a card waits for QA: a PR merged after the branch was cut can add a test that depends on the behavior or asserts the very field this card changes or removes (here, #71's test in tests_username.py expected the Clerk id in the public profile). Fix: before handing off, run `git fetch origin && git rebase origin/main`, grep the newly merged tests for any field or route the card changes or removes, and rerun the full suite there (`manage.py test apps`).

*2026-12-17, from FAC-50, added to on 2026-12-27.*


## Symptom: on this machine, Playwright MCP browser calls fail because its bundled Chromiu...

Symptom: on this machine, Playwright MCP browser calls fail because its bundled Chromium does not launch (exit 7): 'chrome.dll: An Application Control policy has blocked this file'. Cause: Application Control blocks the bundled chrome.dll. Fix: launch an installed browser with `--headless=new --remote-debugging-port=<port>` (for example FACTORY_PORT+9) and drive it over CDP from a Node script with Node's built-in WebSocket. Use 'C:/Program Files/Google/Chrome/Application/chrome.exe' or system Edge, 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'. Over CDP, DOM.setFileInputFiles picks real files and Fetch.fulfillRequest simulates server replies such as 413.

*2026-12-17, from FAC-57, FAC-167, added to on 2026-12-27.*


## Symptom: the frontend reads a response header such as Retry-After as null in a real bro...

Symptom: the frontend reads a response header such as Retry-After as null in a real browser although the mocked Vitest tests pass. Cause: the frontend (Vercel or :5173) and backend (Render or :8000) are on different origins, the header is not CORS-safelisted, and django-cors-headers exposes only headers listed in CORS_EXPOSE_HEADERS. Fix: add the header to CORS_EXPOSE_HEADERS in backend/caughtondash/settings.py and test, with a request sent with HTTP_ORIGIN='http://localhost:5173', that the response carries Access-Control-Expose-Headers.

*2026-12-17, from FAC-169, added to on 2026-12-27.*


## Symptom: a storage key read back from a stored Supabase public URL is cut off at '#' or...

Symptom: a storage key read back from a stored Supabase public URL is cut off at '#' or '?', or a literal '%20' (any '%XX') is decoded, for example to a space. Cause: public_object_url in apps/storage.py writes the raw uploaded file name into the URL with no percent-encoding, but storage.object_path_from_public_url parses and percent-decodes it. Fix: never run urlsplit/unquote on these URLs to recover an object key; take the raw text after '/storage/v1/object/public/{bucket}/' verbatim, as cleanup._public_path_from_url does, and test file names with #, ? and %20.

*2026-12-17, from FAC-175, FAC-172, added to on 2026-12-27.*


## Symptom: a card is sent back as CI failed (fix_ci), but the log says 'No failed workflo...

Symptom: a card is sent back as CI failed (fix_ci), but the log says 'No failed workflow run found for this branch.' and no GitHub Actions run failed. Cause: the only red check is an external commit status, 'Vercel' with 'Deployment rate limited — retry in 24 hours' (seen on PR #98). It is Vercel's account build rate limit, not the branch or a code failure. Fix: change no code; confirm with `gh pr checks <n>` or `gh pr view <n> --json statusCheckRollup`, and re-run the Vercel deployment after the limit resets. Do not dispatch a CI repair or queue further fix_ci runs for it.

*2026-12-17, from FAC-178, FAC-179, added to on 2026-12-27.*


## Symptom: frontend/src/__tests__/devAuth.test.jsx 'Clerk mode is unchanged when the vari...

Symptom: frontend/src/__tests__/devAuth.test.jsx 'Clerk mode is unchanged when the variable is unset' fails now and then, also in CI 'Frontend (tests and build)', with Authorization undefined instead of 'Bearer test-session-token' (about 3-5% of full Vitest runs, not seen running the file alone). Likely cause: the earlier main.jsx test in the same file never unmounts its dev-mode app, whose late token-less /api/feed/ call (it carries X-Clerk-User-Id: dev-qa) lands in the next test's fetch mock. It is not caused by the branch under test. Fix, in a separate card: unmount that root at the end of the main.jsx test, or make that test wait for its /api/feed/ call before it ends, or isolate the test in its own file. On an unrelated card, rerun the job.

*2026-12-17, from FAC-178, FAC-181, FAC-192, added to on 2026-12-27.*


## Symptom: on the factory's Windows machine, `manage.py test apps` shows 8 failing tests...

Symptom: on the factory's Windows machine, `manage.py test apps` shows 8 failing tests (4 failures, 4 errors) in backend/apps/incidents/tests_photos.py: 400 != 201 'The photo could not be read', or 'ImportError: DLL load failed while importing _pillow_heif: An Application Control policy has blocked this file'. Cause: Windows Application Control (Smart App Control) blocks the _pillow_heif DLL, in BACKEND_PYTHON and in a newly created virtualenv. It is the machine, not the card's change: they fail the same way on untouched origin/dev. Fix: do not change code, debug it as a regression or try to get around the policy; a person needs to allow the DLL. Confirm the ImportError in the output or with `"$BACKEND_PYTHON" -c "import _pillow_heif"` (a plain `import pillow_heif` still succeeds and hides the error), and check that the failures are only those. In place of a new virtualenv, run tests with BACKEND_PYTHON and compare its pip freeze with requirements.txt. Run the other apps' tests separately (`manage.py test apps.<app>`), report the photo failures, and rely on the CI Backend job for the photo tests. The test command chains backend then frontend with &&, so it stops early: run the frontend steps separately.

*2026-12-17, from FAC-184, FAC-172, FAC-207, FAC-208, FAC-234, FAC-237, FAC-238, added to on 2026-12-27.*


## Symptom: the next attempt's or autoqa's `git clean -fdx` (-fdxq) fails with 'failed to...

Symptom: the next attempt's or autoqa's `git clean -fdx` (-fdxq) fails with 'failed to remove backend/db.sqlite3(-wal/-shm): Invalid argument'. Cause: a QA run ran migrate/runserver from the checkout, so the SQLite file and its WAL files were created in backend/ and are still held open on Windows by a running server. Fix: stop every server before finishing and delete backend/db.sqlite3 with its -shm and -wal files. Or point the DB outside the checkout with a settings wrapper (DJANGO_SETTINGS_MODULE=qa_settings on PYTHONPATH, `from caughtondash.settings import *`, then set DATABASES['default']['NAME']; DATABASE_URL cannot be used because settings force the postgresql engine), and set PYTHONDONTWRITEBYTECODE=1.

*2026-12-17, from FAC-56, FAC-53, added to on 2026-12-27.*


## Symptom: a full `npx vitest run` in frontend occasionally fails 1-2 tests: frontend/src...

Symptom: a full `npx vitest run` in frontend occasionally fails 1-2 tests: frontend/src/__tests__/comments.test.jsx 'replying from the Admin list' (Admin button not found, seen once in about 20 runs) or uploadFailure.test.jsx 'deletes the record and keeps the form when the file upload is refused' (error text not found). Likely cause, not proven: Testing Library's default 1-second findBy wait expires when the machine is loaded; it reproduces on origin/dev with 8 parallel suite runs (seen 2026-12-17). Fix: before blaming a change, rerun and compare against the base; on an unrelated card, change no code, and file a card to harden these two tests.

*2026-12-18, from FAC-287, FAC-286, added to on 2026-12-27.*


## Symptom: two backend CORS tests (apps.feed.tests_cors and apps.videos.tests_db_unavaila...

Symptom: two backend CORS tests (apps.feed.tests_cors and apps.videos.tests_db_unavailable) fail with KeyError 'access-control-allow-origin'. Cause: CORS_ALLOWED_ORIGINS is exported in the shell for the local QA server, while the tests expect the default http://localhost:5173. Fix: set the QA server variables only on the runserver command and run `manage.py test apps` without them.

*2026-12-18, from FAC-303, FAC-315, added to on 2026-12-27.*


## Symptom: content or a message at the top of a page is off screen for users right after...

Symptom: content or a message at the top of a page is off screen for users right after an in-app page switch, although Vitest passes. Cause: App.jsx swaps pages through activePage React state with no scroll handling, so the browser keeps the previous page's scroll position; jsdom has no layout, and an empty feed is too short to show it. Fix: scroll to the top when the page opens (see FeedPage.jsx), and check in a real browser with several posts in the feed, after scrolling down to the button that triggers the switch.

*2026-12-18, from FAC-307, added to on 2026-12-27.*


## Symptom: on the factory machine (main-pc), `dotnet test` for the desktop worker (Caught...

Symptom: on the factory machine (main-pc), `dotnet test` for the desktop worker (CaughtOnDash.Worker.Core.Tests) aborts with 'You must install or update .NET', or, with DOTNET_ROLL_FORWARD=Major, reports 'No test is available' or fails every test with 0 passed and FileLoadException 0x800711C7. Causes: only .NET 10 (Microsoft.NETCore.App 10) is installed, which DOTNET_ROLL_FORWARD=Major gets past; and Windows Application Control (Smart App Control) blocks the freshly built test or Core DLL wherever it is written, in the worktree and in a temp copy. It is the machine's runtime and policy, not a code failure. Fix: do not try to get around the policy; confirm the tests compile with `dotnet build CaughtOnDash.Worker.Core.Tests` and take test evidence from the PR's CI 'Desktop worker (.NET)' job (`gh run view <run> --job <job> --log`). Building inside the checkout would dirty it, because bin/obj are not gitignored.

*2026-12-18, from FAC-450, FAC-493, FAC-718, added to on 2026-12-27.*


## Symptom: backend test apps.videos.tests_search test_liked_flag_is_right_on_a_later_page...

Symptom: backend test apps.videos.tests_search test_liked_flag_is_right_on_a_later_page fails now and then on the factory Windows machine (liked False, wrong video id on page 2; 6 of 25 runs of its class), also on a frontend-only branch (seen 2026-12-22); a rerun passes. Likely cause (unconfirmed): two videos created back to back get the same created_at because the Windows clock is coarse, and search orders only by rank and -created_at. Fix: rerun to confirm it is this test, and do not debug it as a regression of an unrelated card. Likely lasting fix: give the test videos distinct created_at values or add an id tiebreak to the ordering.

*2026-12-23, from FAC-689, FAC-789, added to on 2026-12-27.*

## Symptom: a weakref test in the analyzer says the detection model is still alive after a...

Symptom: a weakref test in the analyzer says the detection model is still alive after analyze.main dropped it. Cause: a stored exception keeps its traceback, whose frames lead back to frames.feed and its consumers list; both a _Guarded.error in analyze.py and a mock.Mock(side_effect=RuntimeError(...)) instance hold one. Fix: clear every _Guarded in main before loading another model, and in the test raise a new error from a plain function instead of a Mock side_effect instance.

*2026-12-27, from FAC-1373.*

## Symptom: in a factory session on Windows a Python program (model load, large download)...

Symptom: in a factory session on Windows a Python program (model load, large download) ends with exit code 1 and no traceback or event log entry. Cause: [machine] session_memory_gb (auto = 15% of the PC's memory, about 4.7 GB on main-pc) stops the largest program a session started, and Windows counts CUDA allocations as private memory one for one; torch with CUDA started already takes about 1.7 GB. Fix: do not work around it; a card that loads a model over about 2.5 GB needs a person to raise session_memory_gb on that PC first. Run large downloads one at a time with max_workers=1.

*2026-12-27, from FAC-1372.*

## Symptom: an eval cache keyed on `analyze.py --version` mixes versions, or never hits on...

Symptom: an eval cache keyed on `analyze.py --version` mixes versions, or never hits on hosts without the BADAS risk model. Cause: since FAC-449 analyze.py's --version prints detect-X+badas-open, but results made without BADAS-Open (--no-detect, no CUDA, no badas package) report the base version detect-X in metadata.analyzer_version, so the folder written to and the folder looked up in differ. Fix: key caches on the version each result reports, never on --version alone. Write and look up with the same key, the version the host will report, found from `analyze.py --risk-check` (base version when it prints unavailable) before any clip runs.

*2026-12-18, from FAC-445, added to on 2026-12-28.*

## Symptom: a vision-language model loads in 4-bit on Windows, but its first generate call...

Symptom: a vision-language model loads in 4-bit on Windows, but its first generate call takes 8 GB or more extra and is stopped or runs out of memory. Cause: Windows torch builds have no flash attention, transformers passes enable_gqa=True when there is no attention mask, the memory-efficient backend refuses that, and torch's default order tries the math backend before cuDNN. Fix: wrap generate in torch.nn.attention.sdpa_kernel([FLASH_ATTENTION, EFFICIENT_ATTENTION, CUDNN_ATTENTION, MATH], set_priority=True). To diagnose it safely, call torch.cuda.set_per_process_memory_fraction first, so torch raises a readable error instead of the session limit stopping the program.

*2026-12-28, from FAC-1372.*

## Symptom: a 4-bit model load with transformers 5.27.1 on Windows goes over the session m...

Symptom: a 4-bit model load with transformers 5.27.1 on Windows goes over the session memory limit at the first tensors, although the finished model would fit. Cause: weights quantized on load are already read one after the other (HF_DEACTIVATE_ASYNC_LOAD changes nothing), but caching_allocator_warmup first reserves the whole model size on the card, and the read buffers of the largest tensor most likely come on top. Fix: to test whether a model fits, replace transformers.modeling_utils.caching_allocator_warmup with a no-op in a scratch script (Qwen3.5-9B: 9.6 GB instead of 13.0 GB) and leave several GB for answering. Quantizing on the CPU and then moving the model to the card does not help: Qwen3-VL-8B was stopped at its first answer that way.

*2026-12-28, from FAC-1372.*

## Symptom: a vision-language model starts making a claim more often after the prompt says...

Symptom: a vision-language model starts making a claim more often after the prompt says to make it only when clearly visible (Qwen3-VL-8B called 5 dry roads wet and 3 roads elevated). Cause: naming the attribute in the prompt suggests it. Fix: forbid the attribute outright ('Do not say whether the road is wet, dry or elevated') or do not mention it; in FAC-1425 that cut false or unsure statements from 27.0% to 15.2%.

*2026-12-28, from FAC-1425.*

## Symptom: narrative_rules.clean passes its tests but a reviewer finds forbidden sentence...

Symptom: narrative_rules.clean passes its tests but a reviewer finds forbidden sentences it keeps (moped, motorists, parade). Cause: the rule is a list of forbidden words and its tests reuse the words of the list. Fix: before handing off, probe clean() with 20 to 30 sentences whose words were not taken from the list, covering vehicles, people, animals, signs and events, add the misses by whole group, and compare old and new clean() on the kept answers in ~/datasets/summaries* to show whether the results move.

*2026-12-28, from FAC-1425.*

## Symptom: narrowing a banned word in desktop_worker/analyzer/narrative_rules.py to 'only...

Symptom: narrowing a banned word in desktop_worker/analyzer/narrative_rules.py to 'only next to a person noun' lets many descriptions of people through (young passerby, the driver, who is young). Cause: the ways to describe a person cannot be listed completely. Fix: keep the word banned and exempt only listed harmless scenery phrases (_AGED_SCENERY), with near-misses such as 'older truck driver' in FORBIDDEN and the scenery sentences in KEPT.

*2026-12-28, from FAC-1430.*

## Symptom: Qwen3.5-9B in 4-bit loads on main-pc (peak 14.2 GB private, then about 9.6 GB)...

Symptom: Qwen3.5-9B in 4-bit loads on main-pc (peak 14.2 GB private, then about 9.6 GB) but jumps to at least 17.1 GB private and 15.7 GB in use on the card within about 4 seconds of its first 16-frame answer. Cause: the extra memory is taken during generation, not loading, so a successful load does not show that it fits. Fix: do not plan another run of it with the current loader and frame count under a 16 GB limit; read PeakPageFileUsage from Win32_Process about once a second to catch the true peak of a model process.

*2026-12-28, from FAC-1433.*

## Symptom: EfficientAT mn10_as gives scores near 1.0 for almost every sound, even silence...

Symptom: EfficientAT mn10_as gives scores near 1.0 for almost every sound, even silence, although all weights load. Cause: the input is a bare 2 s window; the model was made for 10 s and goes wrong on inputs that short, on CPU and GPU alike. Fix: pad each short window with zeros to 10 s before the mel step, and check that silence names nothing.

*2026-12-29, from FAC-1580.*

## Symptom: desktop_worker/analyzer/analyze.py with full detection on CUDA ends with exit...

Symptom: desktop_worker/analyzer/analyze.py with full detection on CUDA ends with exit code 1 and no traceback in a factory session on main-pc, even run alone on a 30 s 720p clip. Cause: it reaches 4.8 to 5.2 GB of private memory, and session_memory_gb = auto allows about 4.7 GB for all programs of the session together. Fix: a person must raise session_memory_gb before a card runs golden.py draft --suggest or measure; run one analyzer at a time. Do not cap CUDA memory instead: at 1.27 GB detection fails with out of memory but analyze.py still exits 0, so a false result would be cached.

*2026-12-29, from FAC-1589.*

## Symptom: ExifTool on Windows answers "Wildcards don't work in the directory specificati...

Symptom: ExifTool on Windows answers "Wildcards don't work in the directory specification" or finds no file for a path with non-Latin letters, even with -charset filename=utf8. Cause: its command line is read in the system code page. Fix: pass the path as UTF-8 on stdin with -charset filename=utf8 -@ - and refuse paths with line breaks, because each line is an argument.

*2026-12-29, from FAC-1579.*

## Symptom: eval/nina.py on main-pc ends with exit code 1 and no traceback while it decode...

Symptom: eval/nina.py on main-pc ends with exit code 1 and no traceback while it decodes audio. Cause (likely): one NINA recording is ten hours long, and decoding it whole at 32 kHz needs several GB, which the session's memory limit stops. Fix: read long recordings in parts with moments.read_audio(path, rate, start=..., seconds=...), as nina._scored does. eval/nina.py measure still reads whole files at 16 kHz.

*2026-12-29, from FAC-1580.*

## Symptom: a file in the public bucket stays reachable for good after one refused or inte...

Symptom: a file in the public bucket stays reachable for good after one refused or interrupted storage delete, and no cleanup finds it. Cause: the row's only record of the path was overwritten before the delete was known to have worked, and the failure was only logged. Fix: save the old path on the row in the same transaction as the change (Video.replaced_public_paths), clear it only after the delete, and test with FakeStorage.refuse={'delete'} in backend/apps/videos/tests_visitor_copies.py, plus a stop between the save and the delete.

*2026-12-29, from FAC-1578.*

## Symptom: times read from a camera's GPS clock are shown too early in the video. Cause:...

Symptom: times read from a camera's GPS clock are shown too early in the video. Cause: they were counted from the first GPS fix, and ExifTool lists nothing for the wait before it, so the offset is invisible in its output. Fix: treat a clock as video time only when its span matches the clip's length (route.py, _set_times); otherwise show the clock itself. Test every new time source with a clip whose first 30 s have no data.

*2026-12-29, from FAC-1579.*

## visitor_copy.py exits 1 with "the copy holds an unexpected box: b'clli'" for HDR10 inpu...

visitor_copy.py exits 1 with "the copy holds an unexpected box: b'clli'" for HDR10 input, because ffmpeg copies HDR side data into the H.264 MP4. Test the copy step with a 10-bit HEVC clip made with x265 master-display and max-cll, not only with SDR clips.

*2026-12-29, from FAC-1578.*

## Symptom: analyze.py takes minutes on a short WebM clip (own-18, 17.6 s, was unfinished...

Symptom: analyze.py takes minutes on a short WebM clip (own-18, 17.6 s, was unfinished after nearly 2 minutes) and seems to hang at progress 89. Likely cause: WebM files from the web have few key frames, and the moments step jumps to many single frames, each decoded from the last key frame. Fix: convert a copy first with ffmpeg -c:v libx264 -crf 16 -g 15 at a steady frame rate; the same clip then took 10 s.

*2026-12-29, from FAC-1589.*

## Symptom: visitor_copy.py fails with 'the copy holds an unexpected box' for a valid vide...

Symptom: visitor_copy.py fails with 'the copy holds an unexpected box' for a valid video. Cause: ffmpeg passes side data attached to frames (HDR mastering display, content light level) through the filters and libx264 into MP4 boxes, and -map_metadata -1 does not remove it. Fix: keep sidedata=mode=delete first in PICTURE_FILTERS; rotation is safe because ffmpeg turns the picture before these filters. Test changes to the copy with a libx265 HDR10 clip and a rotated one (-display_rotation 90 -c copy).

*2026-12-29, from FAC-1578.*

## Symptom: pictures taken from a WebM drive look frozen for a minute, or a sped-up drive...

Symptom: pictures taken from a WebM drive look frozen for a minute, or a sped-up drive passes as normal. Cause: ffmpeg -ss before -i returned the same frame for every later time in one WebM file, which hid that the drive runs at five times speed. Fix: convert to H.264 with -g 15 by decoding from the start (-ss after -i), take pictures only from the copy, and compare the camera's burned-in clock with the video time before accepting a drive.

*2026-12-29, from FAC-1589.*

## Symptom: QA for a CaughtOnDash card that needs main-pc's data (FAC-1589) started on old...

Symptom: QA for a CaughtOnDash card that needs main-pc's data (FAC-1589) started on old-pc although old-pc's build slots were being held back. Cause: holding back build slots did not keep the QA run off old-pc. Fix: before handing such a card to QA, keep old-pc's QA worker from taking it as well, and check that hostname is DESKTOP-595FPE0 as the first step.

*2026-12-29, from FAC-1589.*

## Holding back old-pc's build slots does not keep QA of a CaughtOnDash card off old-pc: Q...

Holding back old-pc's build slots does not keep QA of a CaughtOnDash card off old-pc: QA of FAC-1589 started there three times in a row on 2026-12-29 and could not test. Before a card that needs main-pc's golden set reaches QA, set old-pc to off in Control Center, or add pin = true under [repos.caughtondash] in its factory.local.toml and restart the factory there.

*2026-12-29, from FAC-1589.*

## Symptom: a Typst report ends on a page with only its closing note, or an overfull repor...

Symptom: a Typst report ends on a page with only its closing note, or an overfull report grows from two to three pages after a fix. Cause: a separate last block can break alone, while a chain of block(sticky: true) moves to the next page as one group. Fix: chain the parts, fall back to only the last part sticky when that exceeds the page limit, and sweep many report shapes measuring how full the last page is.

*2026-12-29, from FAC-1586.*

## Symptom: a Typst report leaves page 1 mostly blank and starts its content on page 2. Ca...

Symptom: a Typst report leaves page 1 mostly blank and starts its content on page 2. Cause: a run of consecutive sticky blocks moves to the next page as one unit, and a test on the page count alone does not notice. Fix: keep only the last block or blocks sticky, query the positions of end markers to measure how full each page is, and assert that both pages are used.

*2026-12-29, from FAC-1586.*

## Symptom: Python programs started by a session end with exit code 1 and no message when...

Symptom: Python programs started by a session end with exit code 1 and no message when several run at once. Cause: the factory stops the largest program when all programs of a session together pass session_memory_gb (auto is 15% of the PC's memory, about 4.8 GB on DESKTOP-M6KG2F8). Fix: add up the private memory first and run fewer at once; one RapidOCR reader takes up to 1.4 GB on the CPU and 2.3 GB with DirectML.

*2026-12-29, from FAC-1585.*

## Symptom: yt-dlp section downloads (download_ranges, through ffmpeg) from YouTube fail w...

Symptom: yt-dlp section downloads (download_ranges, through ffmpeg) from YouTube fail with '403 Forbidden' for about half the videos, and from Python 'ffmpeg is not installed' although ffmpeg_location is set. Fix: put the ffmpeg folder (~/datasets/tools on main-pc) on PATH, and set source_address '0.0.0.0' with at most 2 downloads at once; every refused video then downloaded on retry.

*2026-12-30, from FAC-1603.*

## Symptom: an ONNX model runs on the CPU although onnxruntime-gpu lists CUDAExecutionProv...

Symptom: an ONNX model runs on the CPU although onnxruntime-gpu lists CUDAExecutionProvider on main-pc, or DirectML stops with 80070057 while loading a D-FINE model. Cause: the onnxruntime-gpu 1.22.0 in C:/cod-venv needs CUDA 12 libraries while its torch brings CUDA 13, and DirectML 1.24.4 cannot load that model. Fix: use a separate venv with onnxruntime-gpu 1.32.0, put torch/lib of C:/cod-venv on PATH and in os.add_dll_directory before importing onnxruntime, and check session.get_providers().

*2026-12-30, from FAC-1613.*

## Symptom: a test in desktop_worker/analyzer/test_visitor_copy.py that depends on the exa...

Symptom: a test in desktop_worker/analyzer/test_visitor_copy.py that depends on the exact size of an encoded copy passes alone and fails now and then. Cause: x264 with several threads and a rate limit writes slightly different sizes from run to run. Fix: do not compare exact sizes; wrap visitor_copy._encode and overwrite the first output with a file that is too large to force the second try.

*2026-12-30, from FAC-1581.*

## Symptom: ffmpeg 9.0.2 fails with 'Error opening output files: Cannot allocate memory' w...

Symptom: ffmpeg 9.0.2 fails with 'Error opening output files: Cannot allocate memory' when a filter expression such as volume's enable= adds more than 100 between() terms. Cause: a limit in ffmpeg's expression parser, not real memory. Fix: split the terms over several filters or nest the sum, and test at the largest count the code allows.

*2026-12-30, from FAC-1581.*

## Symptom: ffmpeg 9.0.2 exits with 'Error opening output files: Cannot allocate memory' a...

Symptom: ffmpeg 9.0.2 exits with 'Error opening output files: Cannot allocate memory' although memory is free. Cause: a filter expression such as volume=enable='between(..)+between(..)+...' adds up more than 100 terms, which ffmpeg's expression parser refuses. Fix: spread the terms over several chained filters (visitor_copy._mute_filters uses 50 each), and test lists at their allowed maximum with the real ffmpeg.

*2026-12-30, from FAC-1581.*

## Symptom: areas or marks found with OpenCV land at the wrong time in the visitors' copy...

Symptom: areas or marks found with OpenCV land at the wrong time in the visitors' copy of a variable-rate or late-starting clip. Cause: blur_areas.py and analyze.py count time as frame number divided by the header's frame rate, while the copy keeps the real frame times. Fix: search a 5 fps sample video made by ffmpeg with the copy's own PICTURE_FILTERS plus tpad=stop_mode=clone:stop_duration=0.4,fps=5:round=up:start_time=0, so that frame number / 5 is the time in the copy; rotation and size then match too.

*2026-12-30, from FAC-1615.*

## In QA with the Playwright run-code tool, a script that fails with 'Route is already han...

In QA with the Playwright run-code tool, a script that fails with 'Route is already handled' keeps running in the same tab, so the next script's measurements get mixed up with it. Open a new page inside each script, close it at the end, and clear routes with unrouteAll({behavior: 'ignoreErrors'}). To open a clip saved through the Post Video form without storage, abort the DELETE request in the browser, because the form deletes the clip when the file transfer fails.

*2026-12-30, from FAC-1619.*

## origin/dev can move while a card waits for QA and may already hold the same fix from a...

origin/dev can move while a card waits for QA and may already hold the same fix from a duplicate card, so a 'before' copy made from origin/dev shows the fault as already gone. Build the 'before' copy from git merge-base HEAD origin/dev, and diff the git merge-tree result against origin/dev to see what the card still adds.

*2026-12-30, from FAC-1624.*

## Symptom: a visitor's copy passes check_muted but Chrome still plays sound in the muted...

Symptom: a visitor's copy passes check_muted but Chrome still plays sound in the muted part. Cause: when the source's sound changes channels or sample rate partway, ffmpeg appears to rebuild the filters and aresample first_pts=0 fills silence from zero again. Fix direction: bring the sound to one format and one timeline before muting, and check the finished copy by decoding it in order without aresample; test with joined stereo and mono clips.

*2026-12-30, from FAC-1581.*

## Symptom: a card already fixed on dev is rejected with 'no commits on the branch' althou...

Symptom: a card already fixed on dev is rejected with 'no commits on the branch' although its criterion expects an empty diff. Cause: the one_shot step does not accept 'built' without a commit. Fix: verify the criterion, add no empty commit, and ask a person to close the card by hand (seen on FAC-1638).

*2026-12-30, from FAC-1638.*

## Symptom: sound times are wrong or overlap for clips whose sound changes channels or sam...

Symptom: sound times are wrong or overlap for clips whose sound changes channels or sample rate partway (joined recordings). Cause: ffmpeg rebuilds its filters at the change, so stateful ones such as aresample=async=1:first_pts=0 start again from 0. Fix: decode to one format in a separate ffmpeg run first (NUT with PCM keeps the times), then filter, as visitor_copy.py _one_format does. Do not use ffmpeg 9.0.2's loopback decoder (-dec) for this: together with the libx264 encode it hung on a 3 s clip. Check a finished copy by decoding it without the filter that made it.

*2026-12-30, from FAC-1581.*

## Symptom: a card that was already fixed on dev is retried although its criterion expects...

Symptom: a card that was already fixed on dev is retried although its criterion expects an empty diff. Cause: the factory does not accept a 'built' result without a commit (FAC-1638, two attempts). Fix: do not add an empty or filler commit; report that there is nothing to build and ask a person to close the card as a duplicate.

*2026-12-30, from FAC-1638.*

## Symptom: dotnet test in desktop_worker/src aborts on main-pc with 'You must install or...

Symptom: dotnet test in desktop_worker/src aborts on main-pc with 'You must install or update .NET' (only the .NET 10 runtime is there). Cause: the projects target net8.0. Fix: run it with DOTNET_ROLL_FORWARD=Major.

*2026-12-30, from FAC-1581.*

## On main-pc Smart App Control can refuse a freshly built .NET harness (FileLoadException...

On main-pc Smart App Control can refuse a freshly built .NET harness (FileLoadException 0x800711C7). Do not work around it: do the worker's steps through its API from a Python script with the real analyzer script and models, and record the .NET run as blocked. Also, Vite 8 allows one dev server per project folder, so check several signed-in users one after another on one port.

*2026-12-30, from FAC-1587.*

## Symptom: QA fails a CaughtOnDash card because the pull request text lacks something the...

Symptom: QA fails a CaughtOnDash card because the pull request text lacks something the card asks for, such as licenses, although the build reported it. Cause: the repo is public, so the factory does not add a run's pr_note to the pull request text. Fix: when the card or a person asks for it in the pull request text, check with gh pr view, add only that public-safe text with gh pr edit --body-file, and keep the existing text.

*2026-12-30, from FAC-1587.*

## Symptom: after currentVideo is loaded again (for example on returning from the blurring...

Symptom: after currentVideo is loaded again (for example on returning from the blurring page), the player on the clip's page goes on with the old file. Cause: a video element ignores a changed src on its <source> child until load() is called or it is mounted again, and jsdom tests do not show this. Fix: give the video element a React key that changes when the file changes, as VideoDetailPage.jsx does with playing_original.

*2026-12-31, from FAC-1581.*

## Symptom: npm update <package> --package-lock-only in frontend with npm 11 on Windows al...

Symptom: npm update <package> --package-lock-only in frontend with npm 11 on Windows also rewrites unrelated optional wasm entries (@napi-rs/wasm-runtime, @tybys/wasm-util, bundled @tailwindcss/oxide-wasm32-wasi packages). Cause: npm re-resolves optional packages for other platforms. Fix: for a patch bump of an indirect package, edit only its version, resolved and integrity lines (npm view <package>@<version> dist.integrity), then run npm ci and npm ls <package>.

*2026-12-31, from FAC-1675.*
