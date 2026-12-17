import { GHOST_BTN } from '../ui'
import { MODERATION_ACCENT, MODERATION_GROUPS, describeLastResult } from './adminFormat'

// The API sends last_result as an object ({attempt_number, status, summary,
// tags, error, finished_at}) once an attempt has closed, or null. Rendering the
// object itself as a React child unmounts the whole app, so it is turned into
// the same sentence the all-videos table shows. A null or empty value shows no
// line; a plain string (older payloads) is shown as is.
const lastResultLine = (lastResult) => {
  if (!lastResult) {
    return ''
  }
  if (typeof lastResult === 'string') {
    return lastResult
  }
  if (typeof lastResult !== 'object' || Object.keys(lastResult).length === 0) {
    return ''
  }
  return describeLastResult({ last_result: lastResult })
}

// What is waiting on a moderator, above the full post list.
//
// Grouped rather than merged into one list because each group needs a
// different action: awaiting review needs a judgement, failed and stuck
// need a retry. A single "needs attention" list would hide that.
//
// Each row's Start and Skip call onDecide(videoId, approve) and Retry calls
// onRetry(videoId); busyById disables a row while its request runs.
// onOpenDetail is part of the props but reserved: no row opens a video yet.
export function ModerationPanel({ moderation, error, onRetry, onDecide, busyById }) {
  const renderModerationRow = (entry, groupKey) => (
    <li key={entry.video_id} className="flex flex-wrap items-center justify-between gap-4 rounded-panel border border-[#eef1f5] bg-[#fafbfc] px-3 py-2">
      <div className="flex min-w-0 flex-col gap-0.5 wrap-anywhere">
        <span className="font-semibold text-ink">{entry.title || 'Untitled'}</span>
        <span className="text-[0.83rem] text-muted">
          {entry.duration_display || entry.duration_seconds ? `${entry.duration_display || `${entry.duration_seconds}s`} · ` : ''}
          {entry.attempt_number > 1
            ? `attempt ${entry.attempt_number}`
            : 'first attempt'}
          {entry.previous_attempts > 0 ? ` · ${entry.previous_attempts} before` : ''}
        </span>
        {lastResultLine(entry.last_result) ? (
          <span className="text-[0.83rem] text-muted">{lastResultLine(entry.last_result)}</span>
        ) : null}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {entry.video_url ? (
          <a className={GHOST_BTN} href={entry.video_url} target="_blank" rel="noreferrer">
            Preview
          </a>
        ) : null}
        {groupKey === 'awaiting_review' ? (
          <>
            <button
              type="button"
              className={GHOST_BTN}
              disabled={busyById?.[entry.video_id]}
              onClick={() => onDecide(entry.video_id, true)}
            >
              Start
            </button>
            <button
              type="button"
              className={GHOST_BTN}
              disabled={busyById?.[entry.video_id]}
              onClick={() => onDecide(entry.video_id, false)}
            >
              Skip
            </button>
          </>
        ) : (
          <button
            type="button"
            className={GHOST_BTN}
            disabled={busyById?.[entry.video_id]}
            onClick={() => onRetry(entry.video_id)}
          >
            Retry
          </button>
        )}
      </div>
    </li>
  )

  if (error) {
    return (
      <div className="mb-6 rounded-panel border border-line bg-surface px-5 py-[18px]">
        <p className="m-0 text-[0.9rem] text-[#9b2c2c]">{error}</p>
      </div>
    )
  }

  if (!moderation) {
    return null
  }

  if ((moderation.counts?.total || 0) === 0) {
    return (
      <div className="mb-6 rounded-panel border border-line bg-surface px-5 py-[18px]">
        <h3 className="m-0 mb-1 text-[1.05rem]">Nothing needs attention</h3>
        <p className="mt-1 mb-2.5 text-[0.85rem] text-muted">
          No videos are waiting to start, failed, or stuck.
        </p>
      </div>
    )
  }

  return (
    <div className="mb-6 rounded-panel border border-line bg-surface px-5 py-[18px]">
      <h3 className="m-0 mb-1 flex items-center gap-2 text-[1.05rem]">
        Needs attention
        <span className="rounded-full bg-brand px-2.5 py-px text-[0.8rem] text-white">{moderation.counts.total}</span>
      </h3>
      {MODERATION_GROUPS.map((group) => {
        const entries = moderation.groups?.[group.key] || []
        if (entries.length === 0) {
          return null
        }
        return (
          <div key={group.key} className="mt-4 border-t border-[#eef1f5] pt-3.5 first:mt-0 first:border-t-0 first:pt-0">
            <h4 className="m-0 flex items-center gap-2 text-[0.95rem]">
              {group.title}
              <span className={`rounded-full px-2 text-[0.78rem] ${MODERATION_ACCENT[group.key] || MODERATION_ACCENT.awaiting_review}`}>{entries.length}</span>
            </h4>
            <p className="mt-1 mb-2.5 text-[0.85rem] text-muted">{group.blurb}</p>
            <ul className="m-0 flex list-none flex-col gap-2 p-0">
              {entries.map((entry) => renderModerationRow(entry, group.key))}
            </ul>
          </div>
        )
      })}
    </div>
  )
}
