// Display helpers for the Admin page's moderation queue and all-videos table.

// formatTimestamp comes from src/videoFormat.js; re-exported so the panels import their
// formatting from one place.
export { formatTimestamp } from '../videoFormat'

export const formatDuration = (seconds) => {
  const total = Number(seconds) || 0
  if (total <= 0) {
    return '--'
  }
  const minutes = Math.floor(total / 60)
  return `${minutes}:${String(total % 60).padStart(2, '0')}`
}

// What the most recent attempt concluded. Mirrors the desktop worker's
// HistoryDisplay so a video reads the same in both places.
export const describeLastResult = (video) => {
  const last = video.last_result
  if (!last) {
    return 'Never analyzed'
  }
  if (last.status === 'failed') {
    return `Attempt ${last.attempt_number} failed: ${last.error || 'no error recorded'}`
  }
  return `Attempt ${last.attempt_number}: ${last.summary || 'no summary'}`
}

// Colours for the derived state. Failed is the only one that should pull the
// eye; the rest are informational and stay quiet.
export const STATE_ACCENT = {
  not_started: 'bg-[#eef1f5] text-muted',
  queued: 'bg-[#eef1f5] text-muted',
  running: 'bg-[#e8f1fb] text-[#1c4f82]',
  done: 'bg-[#e7f4ec] text-[#1e6b3f]',
  failed: 'bg-bad-soft text-[#9b2c2c]',
  skipped: 'bg-[#eef1f5] text-muted',
}

// The all-videos table. `sortValue` returns what a column sorts by, which is
// not always what it displays: state sorts by pipeline order rather than
// alphabetically, so Running does not land between Queued and Skipped.
export const STATE_SORT_ORDER = ['running', 'queued', 'not_started', 'failed', 'done', 'skipped']

export const ALL_VIDEO_COLUMNS = [
  { key: 'title', label: 'Title', sortValue: (v) => (v.title || '').toLowerCase() },
  {
    key: 'state',
    label: 'State',
    sortValue: (v) => {
      const index = STATE_SORT_ORDER.indexOf(v.state)
      return index === -1 ? STATE_SORT_ORDER.length : index
    },
  },
  {
    key: 'analyzer_version',
    label: 'Analyzer',
    // Never-analyzed sorts last rather than first: an empty string would
    // otherwise bubble to the top and bury the versions you care about.
    sortValue: (v) => v.analyzer_version || '￿',
  },
  { key: 'attempt_number', label: 'Attempt', sortValue: (v) => v.attempt_number || 0, numeric: true },
  { key: 'duration_seconds', label: 'Length', sortValue: (v) => v.duration_seconds || 0, numeric: true },
  { key: 'created_at', label: 'Uploaded', sortValue: (v) => v.created_at || '', defaultDirection: 'desc' },
  { key: 'last_result', label: 'Last result', sortable: false },
]

// Moderation group accents. Stuck jobs raise no error anywhere else in the
// system, so their count gets a colour that says "look here".
export const MODERATION_ACCENT = {
  awaiting_review: 'bg-[#eef1f5] text-muted',
  failed: 'bg-bad-soft text-[#9b2c2c]',
  stuck: 'bg-[#fdf0e3] text-[#8a4b12]',
}

export const MODERATION_GROUPS = [
  {
    // The API still calls this group 'awaiting_review'; only the wording
    // changed. Starting a video is a decision about spending analysis time,
    // not a moderation verdict, so the UI stopped calling it a review.
    key: 'awaiting_review',
    title: 'Not started',
    blurb: 'Uploaded and waiting to be started.',
  },
  {
    key: 'failed',
    title: 'Analysis failed',
    blurb: 'Analysis broke, so there was never anything to judge.',
  },
  {
    key: 'stuck',
    title: 'Stuck processing',
    // The case nobody notices: the site shows a progress bar that will
    // never move and no error is ever raised.
    blurb: 'Claims to be processing, but the worker went quiet.',
  },
]
