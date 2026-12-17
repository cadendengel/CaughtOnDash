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
