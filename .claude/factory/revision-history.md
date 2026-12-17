# Revision history

## 2026-12-16 · FAC-163 · round 1
**Found:** AC-2's grep still matched X-Clerk-User-Id in the dev-only sign-in stub (frontend/src/api.js:31, devAuth.js:5), yet QA passed the card.
**Root cause:** the criterion was written against all of frontend/src while FACTORY.md sanctions the import.meta.env.DEV fallback; the stub was never in scope, and the production build never contained the header.
**Fix:** no code change; the PM reworded AC-2 to exclude the dev stub and check the production build, and the reworded check passes at 262c5a8 (no source match, dist/assets clean).

## 2026-12-16 · FAC-178 · round 0
**Found:** the frontend CI job was renamed to 'Frontend (lint, tests and build)', but main's branch protection requires the check 'Frontend (tests and build)', so merges to main would wait forever on a check that never reports.
**Root cause:** GitHub matches required checks by job name; the plan asked for the rename without accounting for branch protection, and dev (the PR base) is unprotected, so CI on the PR could not show it.
**Fix:** restored the job name 'Frontend (tests and build)' in ci.yml with a comment saying why; the lint step stays.

## 2026-12-16 · FAC-169 · round 0
**Found:** in a real browser the feed could not read the backend's Retry-After on a cross-origin 503, so it ignored the server's 10 s wait and used its own 2/4/8 s backoff.
**Root cause:** the frontend and backend are on different origins, and settings.py set no CORS_EXPOSE_HEADERS, so the browser hid Retry-After; Vitest mocks pass headers straight through, so the tests could not catch it.
**Fix:** CORS_EXPOSE_HEADERS = ['Retry-After'] in settings.py, plus a backend test that checks Access-Control-Expose-Headers on a cross-origin 503.

## 2026-12-16 · FAC-169 · round 0
**Found:** overlapping feed loads could keep retrying or bring back the outage notice after a success, and a 200 with a non-JSON body was retried as an outage.
**Root cause:** loadFeed only cleared the timer on entry, so responses from superseded in-flight requests still changed state; one catch covered both fetch and res.json().
**Fix:** a request sequence ref makes loadFeed ignore superseded responses; only a rejected fetch schedules a retry, a json() failure shows the error card.
