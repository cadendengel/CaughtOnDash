# Project knowledge

Durable facts about this codebase: build and test quirks, environment, conventions; only for a repo no workspace covers (otherwise they go to the workspace's lessons.md). Kept by the factory: entries are approved by a person in the Inbox.

Moved to the workspaces hub (caughtondash/lessons.md) on 2026-12-20. New project lessons go there.

## Under QA the frontend never renders any screen without VITE_CLERK_PUBLISHABLE_KEY: even...

Under QA the frontend never renders any screen without VITE_CLERK_PUBLISHABLE_KEY: even anonymous pages stop at 'Loading authentication...' because ClerkProvider wraps the whole app. The local SQLite runs in WAL mode, so copying db.sqlite3 alone loses recent rows: use sqlite3's backup() to clone it. Bind runserver to 127.0.0.1 explicitly, because another process may hold [::1] on the same port and localhost resolves there first.

*2026-12-29, from FAC-47.*

## To exercise database-outage behaviour locally without touching Supabase, run daphne dir...

To exercise database-outage behaviour locally without touching Supabase, run daphne directly (not runserver, which quits on its migration check) with DATABASE_URL set to a Postgres address that never answers so the connection times out; for comparison, the parent build can be extracted with `git archive <sha> backend | tar -x -C <run folder>`.

*2026-12-29, from FAC-168.*
