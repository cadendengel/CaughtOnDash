// Class strings shared across pages. They began life in App.jsx; the few the
// incident report also needs live here so both import one definition rather
// than drifting copies. See App.jsx for why each exists.

// Shared card chrome. One definition rather than three: this was a grouped
// CSS rule covering feed cards, empty-state cards and the upload form, so
// migrating any one of them alone would have duplicated it and let the three
// drift apart.
export const CARD = 'rounded-card border border-ink/10 bg-white/[0.86] shadow-card'

// Buttons. The most reused classes in the app -- 17 call sites for the ghost
// variant alone -- so they are constants rather than repeated strings.
export const GHOST_BTN = 'cursor-pointer rounded-full border border-ink/15 bg-white/80 px-4 py-2 ' +
  'font-semibold text-ink transition-[background,transform,border-color] duration-200 ' +
  'hover:-translate-y-px hover:bg-white/95 ' +
  'disabled:translate-y-0 disabled:cursor-wait disabled:opacity-60'
export const ACTION_ROW = 'mt-3 flex flex-wrap items-center gap-2 max-[640px]:gap-2'
export const FORM_ACTIONS = 'mt-1 flex flex-wrap gap-3'
export const FORM_MESSAGE = 'rounded-control px-4 py-3 font-semibold'
export const FORM_MESSAGE_ERROR = `${FORM_MESSAGE} bg-red-600/10 text-[#991b1b]`
export const FORM_MESSAGE_SUCCESS = `${FORM_MESSAGE} bg-green-600/10 text-good`
export const PAGE_CONTENT = 'grid w-[min(1040px,100%)] gap-4'
export const PAGE_HEADING = '[&>h2]:font-heading [&>h2]:text-[clamp(1.8rem,3vw,2.8rem)] ' +
  '[&>h2]:tracking-[-0.03em] [&>h2]:text-ink [&>p]:mt-1 [&>p]:text-muted'
export const EYEBROW = 'inline-flex items-center gap-2 text-[0.72rem] font-bold uppercase ' +
  'tracking-[0.24em] text-muted'
export const BTN_BASE = 'mt-4 cursor-pointer rounded-full px-4 py-2 font-semibold'
export const PRIMARY_BTN = BTN_BASE + ' border-none bg-gradient-to-br from-ink to-brand text-white'
export const SECONDARY_BTN = BTN_BASE + ' border border-ink/15 bg-white/70 text-ink'

// The author line, shared by the feed card, the admin card and the detail
// page. Same reasoning: three consumers, one definition.
export const AUTHOR_NAME = 'font-bold text-ink'
export const AUTHOR_HANDLE = 'text-[0.8rem] font-medium tracking-[0.015em] text-muted'

// Tag pills. The base is shared; the variant carries the source, which is the
// only thing that differs and the thing a reader actually needs to tell apart.
export const TAG_PILL = 'inline-flex items-center gap-2 rounded-full border px-2.5 py-1 ' +
  'text-[0.76rem] font-bold tracking-[0.01em]'
export const TAG_VARIANT = {
  user: 'border-blue-700/20 bg-blue-500/10 text-brand',
  admin: 'border-red-700/20 bg-red-600/10 text-bad',
  ai: 'border-green-800/20 bg-green-500/10 text-good',
  toggle: 'cursor-pointer border-ink/10 bg-ink/5 text-ink',
}

// The player. aspect-video plus a max height keeps a portrait clip from
// filling the screen, and object-contain stops it being cropped to fit.
export const VIDEO = 'mt-4 aspect-video max-h-[72vh] w-full rounded-card bg-black ' +
  'object-contain shadow-[0_14px_34px_rgba(15,23,42,0.12)]'
export const VIDEO_PLACEHOLDER = 'mt-4 grid min-h-[240px] place-items-center rounded-card ' +
  'border border-ink/10 bg-ink/[0.04] text-sm font-medium text-muted'

// The lifted shadow previously applied only inside the feed and detail action
// rows, so an active Like in a comment thread looked flatter than the same
// control elsewhere. Unified deliberately rather than reproducing the
// inconsistency.
export const GHOST_BTN_ACTIVE = 'border-transparent bg-gradient-to-br from-ink to-brand text-white ' +
  'shadow-[0_8px_20px_rgba(29,78,216,0.24)]'

export const DANGER_BTN = 'cursor-pointer rounded-full border border-red-700/20 bg-red-600/10 px-4 py-2 ' +
  'font-bold text-bad transition-[background,transform,border-color] duration-200 ' +
  'hover:-translate-y-px hover:bg-red-600/15 ' +
  'disabled:translate-y-0 disabled:cursor-wait disabled:opacity-60'

// Comments render in two places and are deliberately styled differently: the
// detail thread is compact with the handle beside the name, while the admin
// list stacks them and sits heavier. That difference used to be emergent --
// a `.video-detail-page .comment-*` ancestor override -- so the admin styling
// was whatever happened to be left. It is now an explicit variant.
export const COMMENT_STYLES = {
  detail: {
    card: 'mb-2 rounded-panel border border-ink/5 border-t-ink/10 bg-ink/[0.03] px-4 py-3',
    head: 'flex items-center justify-between gap-2',
    authorBlock: 'flex min-w-0 flex-wrap items-baseline gap-x-2 wrap-anywhere',
    name: 'text-[0.94rem] font-semibold text-ink',
    handle: 'text-[0.9rem] text-muted',
  },
  admin: {
    card: 'rounded-panel border border-ink/5 bg-ink/[0.03] p-4',
    head: 'flex items-start justify-between gap-2',
    authorBlock: 'grid min-w-0 gap-0.5 wrap-anywhere',
    name: 'text-[0.94rem] font-bold text-ink',
    handle: 'text-[0.82rem] text-muted',
  },
}

// The upload form styles its fields by element rather than by class, so the
// faithful translation is scoped variants on the form. Classing every input
// individually would say the same thing five times.
export const UPLOAD_FIELDS =
  '[&_label]:grid [&_label]:gap-2 [&_label]:font-semibold [&_label]:text-ink ' +
  '[&_span]:text-[0.94rem] ' +
  "[&_input[type='text']]:w-full [&_input[type='text']]:rounded-control [&_input[type='text']]:border " +
  "[&_input[type='text']]:border-ink/15 [&_input[type='text']]:bg-white/90 " +
  "[&_input[type='text']]:px-4 [&_input[type='text']]:py-3 [&_input[type='text']]:font-normal " +
  "[&_input[type='file']]:w-full [&_input[type='file']]:rounded-control [&_input[type='file']]:border " +
  "[&_input[type='file']]:border-ink/15 [&_input[type='file']]:bg-white/90 " +
  "[&_input[type='file']]:px-4 [&_input[type='file']]:py-3 [&_input[type='file']]:font-normal " +
  '[&_textarea]:w-full [&_textarea]:resize-y [&_textarea]:rounded-control [&_textarea]:border ' +
  '[&_textarea]:border-ink/15 [&_textarea]:bg-white/90 [&_textarea]:px-4 [&_textarea]:py-3 ' +
  '[&_textarea]:font-normal'

// The three visibilities the backend accepts, in the order a poster weighs them.
export const VISIBILITY_OPTIONS = [
  ['public', 'Public', 'In the feed and search for everyone.'],
  ['unlisted', 'Unlisted', 'Anyone with the link can watch; not in the feed or search.'],
  ['private', 'Private', 'Only you and admins. Best for an incident you may report -- plates and your location stay off the site.'],
]

// Tag editing, shared by the admin editor on a feed card and the tag section
// of the upload form.
export const CHIP_LIST = 'mt-2 flex flex-wrap gap-2'
export const TAG_FIELD_LABEL = 'text-[0.82rem] font-bold uppercase tracking-[0.16em] text-muted'
export const TAG_ROW = 'flex flex-wrap items-center gap-2'
export const TAG_INPUT = 'min-w-0 flex-[1_1_240px] rounded-control border border-ink/15 bg-white/90 ' +
  'px-3 py-2 font-normal text-ink'

export const SCREEN = 'grid min-h-svh place-items-center p-8 max-[640px]:p-5'

// Empty-state and upload cards style their own heading and copy.
export const CARD_COPY = '[&>h3]:mt-2 [&>h3]:font-heading [&>h3]:text-2xl [&>h3]:text-ink ' +
  '[&>p]:mt-2 [&>p]:max-w-[60ch] [&>p]:text-body'

export const VIDEO_META = 'mt-3 flex flex-wrap gap-2 max-[640px]:gap-2 ' +
  '[&>span]:rounded-full [&>span]:bg-ink/[0.06] [&>span]:px-2.5 [&>span]:py-1 ' +
  '[&>span]:text-[0.86rem] [&>span]:text-ink'

export const COMMENT_INPUT = 'w-full resize-y rounded-control border border-ink/15 bg-white/90 ' +
  'px-4 py-3 font-normal text-ink'

export const COMMENTS_PANEL = 'grid gap-3 border-t border-ink/[0.08] bg-ink/[0.02]'
export const COMMENTS_EMPTY = 'text-[0.82rem] text-muted'
export const COMMENT_FORM = 'grid gap-2'
export const ANALYSIS_ERROR = 'mt-2 text-[0.85rem] text-bad'

// A card's title opens its video. Before, the only way in was the Comment
// button, which nobody would guess.
export const TITLE_LINK = 'cursor-pointer text-left hover:text-brand hover:underline focus-visible:underline'
