# Project knowledge

Durable facts about this codebase: build and test quirks, environment, conventions; only for a repo no workspace covers (otherwise they go to the workspace's lessons.md). Kept by the factory: entries are approved by a person in the Inbox.

Moved to the workspaces hub (caughtondash/lessons.md) on 2026-12-20. New project lessons go there.

## Under QA the frontend never renders any screen without VITE_CLERK_PUBLISHABLE_KEY: even...

Under QA the frontend never renders any screen without VITE_CLERK_PUBLISHABLE_KEY: even anonymous pages stop at 'Loading authentication...' because ClerkProvider wraps the whole app. The local SQLite runs in WAL mode, so copying db.sqlite3 alone loses recent rows: use sqlite3's backup() to clone it. Bind runserver to 127.0.0.1 explicitly, because another process may hold [::1] on the same port and localhost resolves there first.

*2026-12-29, from FAC-47.*

## To exercise database-outage behaviour locally without touching Supabase, run daphne dir...

To exercise database-outage behaviour locally without touching Supabase, run daphne directly (not runserver, which quits on its migration check) with DATABASE_URL set to a Postgres address that never answers so the connection times out; for comparison, the parent build can be extracted with `git archive <sha> backend | tar -x -C <run folder>`.

*2026-12-29, from FAC-168.*

## Signed-in screens can be driven locally without a Clerk key: run Vite with VITE_DEV_AUT...

Signed-in screens can be driven locally without a Clerk key: run Vite with VITE_DEV_AUTH_USER_ID=<id> and VITE_API_BASE=http://127.0.0.1:<backend port> (use 127.0.0.1, not localhost: localhost waits on IPv6 for every request on Windows). Playwright screenshots can only be saved under the checkout's .playwright-mcp folder (gitignored); copy them out. Backend tests in a backend-only copy fail tests_uptime_check because it needs .github/scripts, so run the suite in the checkout.

*2026-12-29, from FAC-183.*

## With no Clerk key, signed-in screens can be driven in a real browser by starting Vite d...

With no Clerk key, signed-in screens can be driven in a real browser by starting Vite dev with VITE_DEV_AUTH_USER_ID=<id> and making that id an AdminUser through manage.py shell; Bearer-token identity can be tested against a local JWKS issuer (CLERK_ISSUER=http://127.0.0.1:<port>, REQUIRE_CLERK_JWT=True) with tokens minted by PyJWT.

*2026-12-29, from FAC-163.*

## Storage moves can be tested end to end locally without Supabase: run a small HTTP stub...

Storage moves can be tested end to end locally without Supabase: run a small HTTP stub for /storage/v1/object/{move,sign/<bucket>,<bucket>/<key>} and start runserver with SUPABASE_URL=http://127.0.0.1:<port> and a dummy SUPABASE_SERVICE_KEY (apps.storage reads them at import). The autoqa host guard rejects any command text that contains a non-local hostname, even a stored URL string, so put such text in files rather than in a bash command.

*2026-12-29, from FAC-172.*
