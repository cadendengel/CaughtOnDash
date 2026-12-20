# Model notes

How runs go wrong on this project despite the docs, and what prevents it. Kept by the factory: entries are approved by a person in the Inbox.

## The factory's plan check rejects angle-bracket placeholders like <id> anywhere in a pla...

The factory's plan check rejects angle-bracket placeholders like <id> anywhere in a plan; write URL paths with concrete names such as {video_id} or the test's {self.private.id}.

*2026-12-17, from FAC-47, approved in the Inbox.*

## The plan checker flags any angle-bracket text such as <name> or <username> as a placeho...

The plan checker flags any angle-bracket text such as <name> or <username> as a placeholder, even inside route patterns; write routes as /api/auth/profiles/{username}/ and use concrete values in criteria.

*2026-12-17, from FAC-50, approved in the Inbox.*

## The factory's plan check rejects any angle-bracket token in plan text (for example a JS...

The factory's plan check rejects any angle-bracket token in plan text (for example a JSX tag like <SignIn> or a slot like <dev id>) as placeholder text; write component and value names in plain words and use $VAR for shell values.

*2026-12-17, from FAC-57, approved in the Inbox.*

## The factory's plan check rejects angle-bracket placeholders like <created_at iso> anywh...

The factory's plan check rejects angle-bracket placeholders like <created_at iso> anywhere in plan text; write concrete example values instead.

*2026-12-17, from FAC-64, approved in the Inbox.*

## The plan checker rejects the literal word TODO anywhere in a task as placeholder text,...

The plan checker rejects the literal word TODO anywhere in a task as placeholder text, even inside a grep pattern; write it as T[O]DO in regexes and 'to-do' in prose.

*2026-12-17, from FAC-67, approved in the Inbox.*

## The factory's plan check reads any angle-bracket text such as a JSX element or an HTML...

The factory's plan check reads any angle-bracket text such as a JSX element or an HTML tag name as a placeholder; in plan JSON, write 'the CommentNode component' or 'the video element' instead of putting the tag in angle brackets.

*2026-12-17, from FAC-69, approved in the Inbox.*

## In a PM plan file, do not write JSX tags such as a component name in angle brackets: th...

In a PM plan file, do not write JSX tags such as a component name in angle brackets: the factory's plan check reads them as placeholder text and rejects the plan. Write 'the SearchPage component' instead.

*2026-12-18, from FAC-292, approved in the Inbox.*

## The factory environment holds a Clerk development secret key (CLERK_SECRET_KEY_DEV). Ne...

The factory environment holds a Clerk development secret key (CLERK_SECRET_KEY_DEV). Never list environment values with env or grep; print variable names only, for example: env | cut -d= -f1.

*2026-12-18, from FAC-289, approved in the Inbox.*

## The factory's plan check rejects angle-bracket placeholders such as <video_id> anywhere...

The factory's plan check rejects angle-bracket placeholders such as <video_id> anywhere in a task, including route paths in interfaces and criteria; write {video_id} or a concrete example instead.

*2026-12-18, from FAC-371, approved in the Inbox.*

## The plan checker rejects any <...> text in plan files, including <x> inside a quoted er...

The plan checker rejects any <...> text in plan files, including <x> inside a quoted error message; write real values or {name} instead.

*2026-12-18, from FAC-373, approved in the Inbox.*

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

## The factory's plan check rejects any angle-bracket placeholder such as '<engine path>'...

The factory's plan check rejects any angle-bracket placeholder such as '<engine path>' or '<reason>' anywhere in a task, including decisions and data fields; write concrete example names instead.

*2026-12-20, from FAC-491, approved in the Inbox.*
