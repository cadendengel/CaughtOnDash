# Revision history

## 2026-12-22 · FAC-505 · round 1
**Found:** the test that should stop clip ids from being committed in the golden section recognised none of the 300 ids in the frozen set (AC-5).
**Root cause:** the check looked for "nexar-" followed by a digit, the form of a plain --nexar draft; ids drafted with --nexar-split have the split name in between, and the test only tried one hand-written id.
**Fix:** any "nexar-" word that is not one of golden.py's source names is refused, and the test tries ids made by golden.py's own draft code for both forms and several splits.

## 2026-12-18 · FAC-445 · round 2
**Found:** on a host where the risk model cannot load (CPU, no CUDA, no badas), and with --no-detect, golden.py measure never got a cache hit and analyzed every clip again on every run (AC-2).
**Root cause:** round 1 filed each record under the version the result reports (detect-4.7) but still looked the cache up only in the --version folder (detect-4.7+badas-open), so the two keys disagreed whenever the model did not run.
**Fix:** measure asks `analyze.py --risk-check` once per run which version this host will report (--version when available, the base before "+" when unavailable or with --no-detect, --version for analyzers without the flag) and looks the cache up in that folder; tests cover a no-model re-run, a --no-detect re-run, a model failing at run time and an analyzer without --risk-check.

## 2026-12-18 · FAC-445 · round 1
**Found:** after the merge with dev, golden.py measure filed results made without the risk model (stamped detect-4.7) under the --version folder detect-4.7+badas-open and treated them as cache hits there, and a --no-detect run rewrote full-run records (AC-3, AC-7).
**Root cause:** the cache folder and the cache hit were keyed on what `analyze.py --version` prints, assuming every result carries that version; since FAC-449 risk_stage stamps results with the base version whenever BADAS-Open did not run.
**Fix:** each result is filed under the analyzer_version it reports, a cache hit needs a record of exactly the --version version, a result with no version fails, and a --no-detect result never replaces a full-run record; tests cover the split-version fake.

## 2026-12-17 · FAC-307 · round 1
**Found:** AC-1 failed: after an upload from the bottom of the form, the Feed opened scrolled down and the success notice was above the screen (two posts at 390x844, one at 1280x720).
**Root cause:** pages are swapped in React state with no scroll handling, so the browser keeps the previous page's scroll position; jsdom has no layout and an empty feed is too short to show it.
**Fix:** FeedPage scrolls the window to the top when it mounts with a notice; a user already on the Feed is not moved, and tests cover both.
## 2026-12-17 · FAC-303 · round 1
**Found:** AC-6 failed at 390 px: the Admin page scrolled sideways, and with a file-name title the error message ran past its card and was cut off.
**Root cause:** a CSS grid with no column template has an auto column that grows to its widest content, so the all-videos table and long unbroken titles widened the page and the card; jsdom tests do no layout and cannot show it.
**Fix:** the Admin page section and the post card use grid-cols-1 (minmax(0, 1fr)), and titles on the card and in the Needs attention panel use wrap-anywhere.

## 2026-12-16 · FAC-172 · round 0
**Found:** AC-2 and AC-3 broke for long file names: making a private video public moved its files to the public bucket, then the save failed on PostgreSQL and the row still pointed at the private bucket.
**Root cause:** playback_url and thumbnail_url are 200-character URLFields; the new public URL passes 200 for file names over about 90 characters, PostgreSQL rejects it after the move, and SQLite tests never enforce the length.
**Fix:** relocate_media checks every new path and URL against its column's max_length before moving anything and raises MediaPathTooLong (PATCH answers 502, nothing moved); tests cover a URL one character over and one exactly at the limit.

## 2026-12-16 · FAC-172 · round 0
**Found:** AC-1 and AC-6 failed for older rows whose file names contain #, ? or percent codes: relocate_media would move the wrong storage key.
**Root cause:** _own_public_path read the path with storage.object_path_from_public_url, which parses and percent-decodes the URL, but public_object_url writes the object path raw.
**Fix:** _own_public_path takes the raw text after {SUPABASE_URL}/storage/v1/object/public/{bucket}/ (as cleanup._public_path_from_url does), and a test covers such file names.

## 2026-12-16 · FAC-192 · round 1
**Found:** AC-7 failed: the Admin page went blank when a moderation queue entry had a finished analysis attempt.
**Root cause:** ModerationPanel rendered entry.last_result directly, but the API sends it as an object, and the test fixture used a string, which hid the crash.
**Fix:** the row turns the object into a sentence with describeLastResult (null or empty shows no line), and adminPanels.test.jsx now uses the API's object shape.

## 2026-12-16 · FAC-192 · round 0
**Found:** AC-1 failed: AllVideosPanel imported formatTimestamp from src/time.js, but the criterion allows only src/ui.js, src/admin/adminFormat.js, src/videoFormat.js and react.
**Root cause:** the criterion was written before formatTimestamp moved to src/time.js (FAC-177), and the build followed the plan's note to import it from '../time'.
**Fix:** adminFormat.js re-exports formatTimestamp from '../time', and AllVideosPanel imports it from './adminFormat'.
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
## 2026-12-16 · FAC-50 · round 1
**Found:** Merged with current main, `test_public_profile_still_returns_first_user` (tests_username.py, from #71) failed: it expected the first user's Clerk id in GET /api/auth/profiles/johnsmith/.
**Root cause:** The branch was cut before #71 merged, and that test used the Clerk id, which this card removes from the public profile, to identify the profile.
**Fix:** Rebased onto origin/main. The test now identifies the first user by username and display_name, and checks that neither Clerk id appears in the body.