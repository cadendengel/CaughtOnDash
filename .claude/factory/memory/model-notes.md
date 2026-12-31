# Model notes

How runs go wrong on this project despite the docs, and what prevents it. Kept by the factory: entries are approved by a person in the Inbox.

## The plan checker rejects the literal word TODO anywhere in a task as placeholder text,...

The plan checker rejects the literal word TODO anywhere in a task as placeholder text, even inside a grep pattern; write it as T[O]DO in regexes and 'to-do' in prose.

*2026-12-17, from FAC-67, approved in the Inbox.*

## The factory environment holds a Clerk development secret key (CLERK_SECRET_KEY_DEV). Ne...

The factory environment holds a Clerk development secret key (CLERK_SECRET_KEY_DEV). Never list environment values with env or grep; print variable names only, for example: env | cut -d= -f1.

*2026-12-18, from FAC-289, approved in the Inbox.*

## When a card bumps ANALYZER_VERSION in desktop_worker/analyzer/analyze.py, grep the anal...

When a card bumps ANALYZER_VERSION in desktop_worker/analyzer/analyze.py, grep the analyzer tests for the old 'detect-X.Y' string; test_tracking.py hardcoded it and failed only in CI because local runs lack cv2/numpy.

*2026-12-18, from FAC-439, approved in the Inbox.*

## In the analyzer, a TTC estimate h/(dh/dt) with h the current box height and a backward...

In the analyzer, a TTC estimate h/(dh/dt) with h the current box height and a backward difference over dt is biased high by about dt; use dt*h_older/(h_now-h_older) (scale-ratio TTC), which is exact for constant closing speed.

*2026-12-18, from FAC-438, approved in the Inbox.*

## Before releasing a card whose Requirement says 'build after FAC-N is on dev', check tha...

Before releasing a card whose Requirement says 'build after FAC-N is on dev', check that FAC-N's PR has merged (gh pr list --head card-N --state all) and that the symbol it adds is found on origin/dev; an open PR is not a done blocker.

*2026-12-18, from FAC-465, approved in the Inbox.*

## Analyzer cards can be written against main's analyzer version while origin/dev has alre...

Analyzer cards can be written against main's analyzer version while origin/dev has already moved on (FAC-449 set BASE_VERSION 'detect-4.7' and --version 'detect-4.7+badas-open' on dev while main was detect-4.6). Before planning a version bump, read BASE_VERSION/ANALYZER_VERSION in desktop_worker/analyzer/analyze.py on origin/dev and remember that --version is the requeue-outdated key.

*2026-12-18, from FAC-456, approved in the Inbox.*

## A builder's 'Improvement' finding filed as its own card (here FAC-477) can merge to dev...

A builder's 'Improvement' finding filed as its own card (here FAC-477) can merge to dev while the original card is still open; before fixing a finding in place, check git log origin/dev for that card, and measure speed criteria against the current origin/dev base.

*2026-12-18, from FAC-456, approved in the Inbox.*

## The factory's plan check rejects any angle-bracket text (<...>) anywhere in a plan file...

The factory's plan check rejects any angle-bracket text (<...>) anywhere in a plan file as placeholder text, including route paths in interfaces and criteria, decisions and data fields, quoted error messages, and JSX or HTML tags. Seen with <id>, <video_id>, <username>, <created_at iso>, <engine path>, <reason>, <dev id> and <SignIn>. Fix: write routes with curly names, such as /api/auth/profiles/{username}/ or {video_id}, or the test's {self.private.id}; use concrete example values in criteria and data; use $VAR for shell values; and name components and tags in plain words, such as 'the SearchPage component', 'the CommentNode component' or 'the video element'.

*2026-12-17, from FAC-47, FAC-50, FAC-57, FAC-64, FAC-69, FAC-292, FAC-371, FAC-373, FAC-491, added to on 2026-12-27.*

## Worker sessions have SUPABASE_ACCESS_TOKEN in their environment. Never run env or grep...

Worker sessions have SUPABASE_ACCESS_TOKEN in their environment. Never run env or grep it by a pattern such as SUPABASE; read only the named variables you need, for example echo $FACTORY_PORT.

*2026-12-30, from FAC-1580.*
