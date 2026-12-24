# Rollback: put the last good site and backend back

For when a release broke CaughtOnDash. Run it from Git Bash in a clean clone, with `gh` logged in. The frontend
(Vercel) and the backend (Render) roll back separately. Never force-push `main`. Host facts: read on 2026-12-22 at
[Vercel](https://vercel.com/docs/instant-rollback) and [Render](https://render.com/docs/rollbacks).

## 1. Which version to go back to

List the production deployments, newest first (commit, date, state). These commands only read:
```sh
git fetch origin
gh api graphql --jq '.data.repository.deployments.nodes[]|"\(.commitOid) \(.createdAt) \(.latestStatus.state)"' -f query='{
  repository(owner: "cadendengel", name: "CaughtOnDash") {
    deployments(environments: "Production", first: 10, orderBy: {field: CREATED_AT, direction: DESC}) {
      nodes { commitOid createdAt latestStatus { state } } } } }'
```

`GOOD` is the newest one before the bad release that says `SUCCESS`. For the backend, find the same commit in Render's
**Deploys** list. Then look at what changed since, before any other step:
```sh
GOOD=PASTE_THE_COMMIT_HERE
git diff --name-only "$GOOD" origin/main -- 'backend/apps/*/migrations/*'
git diff --stat "$GOOD" origin/main -- frontend
git diff --stat "$GOOD" origin/main -- backend
```

- The first command prints nothing: go on. It prints files: **read part 4 before you touch the backend.**
- A half with no output did not change: leave it alone and roll back only the broken one.

## 2. How to go back

**Fast, frontend.** Vercel, project overview, **Instant Rollback** on the Production Deployment tile, **Continue**,
**Confirm Rollback**. The free plan offers only the previous production deployment; if that is not `GOOD`, use the
lasting way. New pushes to `main` stop getting the live address until you promote a deployment (step 4).

**Fast, backend.** Render, **Deploys**, **Rollback** beside the good deploy, **Rollback to this deploy**. It reuses that
deploy's build, start command (migrate, then daphne) and environment variables, so a key changed since goes back too.
A free service's build is kept 7 days (Hobby plan: also only the last 5). If it is gone: **Manual Deploy**,
**Deploy a specific commit**. Both turn Auto-Deploy off, a rollback even when it fails.

**Lasting, always needed.** `main` still holds the bad version, so the next deploy brings it back.

1. If the daily release could run first, set the factory to **Paused** (top bar of the board).
2. Restore the broken half; leave `frontend` or `backend` out if that half is fine:
   ```sh
   git fetch origin
   git switch -c rollback-release origin/main
   git restore --source="$GOOD" --staged --worktree -- frontend backend
   git diff --cached --stat
   ```
   No output: both folders are the same in both versions, so not the cause. Stop; look at host settings and data.
   Did one commit cause it, with no migration? `git revert COMMIT` is enough instead (it makes the commit itself).
3. Open the pull request. Squash merge it when the four required checks are green (Backend, Frontend, Desktop worker,
   Analyzer). If the old code cannot pass today's checks, fix forward instead.
   ```sh
   git commit -m "fix: Roll back to the last good release"
   git push -u origin rollback-release
   gh pr create --base main --fill
   ```
4. Only after the merge, switch the hosts back on. Vercel, if you rolled back there: **Manage** on the Production
   Deployment tile, choose the new deployment, **Confirm**; new pushes go live again. Render: **Manual Deploy**,
   **Deploy latest commit**, then **Settings**, **Auto-Deploy**, the choice it had before (not **Off**).
5. Resume the factory. It merges `main` into `dev` by itself; if they conflict it files a card and releases wait.
   That merge removes the undone changes from `dev` too, while their cards stay Live. A card on `dev` that runs
   `git revert` on the rollback's commit, then fixes the bug, brings them back.

## 3. Check it worked

1. `bash backend/scripts/smoke.sh` ends with "All checks passed."
2. The live commit in Render's **Deploys** and on Vercel's Production Deployment tile is the expected one.
3. The site opens, the feed loads and a video plays. If a migration was involved, one test upload works too.
   A 200 from `/api/health/` does **not** prove the code fits the database: it only looks for unapplied migrations.

## 4. What saved data makes harder

Going back does not undo migrations. Older code on a newer database starts and answers 200, but can still fail:
- **A new required column stops older code from saving.** Django keeps no default in the database. With code from before
  videos `0011` (2026-12-16), migrate says "No migrations to apply", yet every new video fails on `media_bucket`.
- A new table, nullable column, index or list of choices does not stop older code.
- **Reversing a migration can lose data.** videos `0004`: nothing is undone. `0007`: deletes first runs nobody decided.
  `0010`: turns every `not_started` video to `cancelled`. `0011`: forgets where private videos are stored.

Choose in this order:
1. **Fix forward and keep the migration.** Pull request into `main` that repairs only the faulty code. Do not restore
   `backend` to before the migration: that deletes its file while the database keeps the change.
2. **Reverse the migration, only after an export** (the free plan has no automatic backup): follow Supabase's
   [backup guide](https://supabase.com/docs/guides/platform/migrating-within-supabase/backup-restore), and save the rows
   too (`--data-only`). With the newer code still checked out and `DATABASE_URL` set in this shell only, in `backend/`:
   `DEBUG=True SECRET_KEY=local python manage.py migrate APP NUMBER_BEFORE_THE_FIRST_ONE_LISTED`
   Roll the backend back **at once**: any restart of the newer code applies it again. Then do the lasting way.
