// The parts of a video in which visitors hear no voices, and for the owner the
// controls to change them.
//
// video.voices is null for a visitor when nothing is muted, and { muted } when
// something is. The owner and admins also get the saved choice and the state of
// the copy. onSave is passed for the owner alone and adds the controls. Every
// save makes the visitors' copy again, so changes stay a draft until Save.
//
// voices.approval is there only while clips need the owner's approval: none,
// preparing, failed, to_approve or approved. video.playing_original then says
// that the player on the page has the uploaded file, with nothing muted.
import { useState } from 'react'
import { formatClipTime } from '../videoFormat'
import { ANALYSIS_ERROR, GHOST_BTN } from '../ui'

// Heard before a part when listening to it, so the change can be noticed.
const LEAD_SECONDS = 2
const TARGET = 'min-h-11'
const TIME_INPUT = `${TARGET} w-24 rounded-control border border-ink/15 bg-white/90 px-3 text-ink`

const NOTE = 'Found automatically. Some talk may still be heard.'

// The end is rounded up, so the times never claim less than is silent.
const range = (start, end) => `${formatClipTime(start)} to ${formatClipTime(Math.ceil(end))}`

// "1:05", "65" or "0:05.5" in seconds; null when it is no time.
const parseTime = (text) => {
  const match = /^(?:(?:(\d+):)?([0-5]?\d):)?(\d+(?:\.\d+)?)$/.exec(text.trim())
  if (!match) {
    return null
  }
  const [, hours = 0, minutes, seconds] = match
  if (minutes !== undefined && Number(seconds) >= 60) {
    return null
  }
  return Number(hours) * 3600 + Number(minutes || 0) * 60 + Number(seconds)
}

function ListenButton({ start, original, onSeek }) {
  const label = original ? 'Listen to the original' : 'Listen'
  return (
    <button
      type="button"
      className={`${GHOST_BTN} ${TARGET}`}
      aria-label={`${label} from ${formatClipTime(start)}`}
      onClick={() => onSeek(Math.max(0, start - LEAD_SECONDS))}
    >
      {label}
    </button>
  )
}

// What is saved. Without a choice voices are found and muted, except in a clip
// whose version for visitors is from before that.
const savedChoice = ({ voices, visibility }) => {
  if (voices.choice) {
    return { off: Boolean(voices.choice.off), parts: voices.choice.parts || null }
  }
  const older = !voices.muted && (voices.state === 'ready' || (!voices.state && visibility !== 'private'))
  return { off: older, parts: null }
}

// While clips need the owner's approval: what that means for visitors.
const approvalText = ({ voices, visibility }, changed) => {
  const approved = voices.approval === 'approved'
  if (visibility === 'private') {
    return approved && !changed ? '' : 'Visitors can see this video only after you share it and approve its new version.'
  }
  if (approved) {
    return changed || voices.state === 'waiting'
      ? 'When the new version is ready, visitors cannot see the video until you approve it.'
      : ''
  }
  return voices.approval === 'to_approve' && !changed
    ? 'Visitors cannot see this video until you approve the new version under "Check the blurring".'
    : 'Visitors cannot see this video until a new version is ready and you approve it.'
}

const originalText = ({ voices }) => {
  const text = 'The video on this page still has its original sound, with nothing muted.'
  if (voices.approval === 'to_approve') {
    return `${text} To hear the new version, open "Check the blurring" below.`
  }
  return voices.state === 'waiting'
    ? `${text} When the new version is ready, you can hear it under "Check the blurring".`
    : text
}

const statusText = ({ voices, preparing }) => {
  if (voices.state === 'failed') {
    return 'The new version could not be made. Save again to retry.'
  }
  if (voices.state !== 'waiting') {
    return ''
  }
  return preparing
    ? 'The version for visitors is being made. Reload the page to check.'
    : 'The new version is being made. Visitors hear the old one until it is ready. Reload the page to check.'
}

const partsText = ({ off, parts }) => {
  if (off) {
    return 'Visitors hear everything.'
  }
  if (!parts) {
    return 'Voices are found and muted when the version for visitors is made.'
  }
  return parts.length > 0 ? NOTE : 'No voices were found. Listen before you share: some talk may still be heard.'
}

function OwnerControls({ video, onSeek, onSave, saving, error }) {
  const [draft, setDraft] = useState(null)
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [addError, setAddError] = useState('')

  const { off, parts } = draft || savedChoice(video)
  const original = Boolean(video.playing_original && video.playback_url)
  const status = [
    draft ? 'Not saved yet.' : statusText(video),
    video.voices.approval ? approvalText(video, draft !== null) : '',
  ].filter(Boolean).join(' ')
  const canSave = !saving && (draft !== null || video.voices.state === 'failed')

  const save = async () => {
    if (canSave && (await onSave({ off, parts }))) {
      setDraft(null)
    }
  }

  const add = (event) => {
    event.preventDefault()
    const start = parseTime(from)
    const end = parseTime(to)
    if (start === null || end === null || start >= end) {
      setAddError('Write both times like 0:10, with the end after the start.')
      return
    }
    const others = parts.filter((part) => part.start !== start || part.end !== end)
    setDraft({ off, parts: [...others, { start, end, muted: true }].sort((a, b) => a.start - b.start) })
    setFrom('')
    setTo('')
    setAddError('')
  }

  return (
    <>
      <label className={`flex ${TARGET} items-center gap-3 text-[0.9rem] text-body`}>
        <input
          type="checkbox"
          className="size-5"
          checked={!off}
          disabled={Boolean(saving)}
          onChange={(event) => setDraft({ off: !event.target.checked, parts })}
        />
        Mute voices for visitors
      </label>
      <p className="mt-1 text-[0.85rem] text-muted">{partsText({ off, parts })}</p>
      {original ? <p className="mt-1 text-[0.85rem] text-body">{originalText(video)}</p> : null}

      {!off && parts ? (
        <>
          <ul className="m-0 mt-2 flex list-none flex-col gap-1 p-0">
            {parts.map((part) => (
              <li key={`${part.start}-${part.end}`} className="flex flex-wrap items-center gap-3 text-[0.9rem]">
                <label className={`flex ${TARGET} min-w-40 items-center gap-3 text-ink`}>
                  <input
                    type="checkbox"
                    className="size-5"
                    checked={part.muted}
                    disabled={Boolean(saving)}
                    onChange={(event) =>
                      setDraft({
                        off,
                        parts: parts.map((other) =>
                          other === part ? { ...part, muted: event.target.checked } : other,
                        ),
                      })
                    }
                  />
                  Mute {range(part.start, part.end)}
                </label>
                <ListenButton start={part.start} original={original} onSeek={onSeek} />
              </li>
            ))}
          </ul>
          <form className="mt-2 flex flex-wrap items-end gap-3 text-[0.85rem] text-body" onSubmit={add}>
            <label className="grid gap-1">
              Mute from
              <input className={TIME_INPUT} value={from} placeholder="0:10" autoComplete="off"
                onChange={(event) => setFrom(event.target.value)} />
            </label>
            <label className="grid gap-1">
              to
              <input className={TIME_INPUT} value={to} placeholder="0:12" autoComplete="off"
                onChange={(event) => setTo(event.target.value)} />
            </label>
            <button type="submit" className={`${GHOST_BTN} ${TARGET}`} disabled={Boolean(saving)}>
              Add part
            </button>
          </form>
          {addError ? <p role="alert" className={ANALYSIS_ERROR}>{addError}</p> : null}
        </>
      ) : null}

      {/* aria-disabled, not disabled: a disabled button would lose the keyboard focus on every save. */}
      <button
        type="button"
        className={`${GHOST_BTN} ${TARGET} mt-3 aria-disabled:cursor-default aria-disabled:opacity-50`}
        aria-disabled={!canSave}
        onClick={save}
      >
        {saving ? 'Saving...' : 'Save sound'}
      </button>
      <p role="status" className="mt-2 text-[0.85rem] text-muted">
        {status}
      </p>
      {error ? <p role="alert" className={ANALYSIS_ERROR}>{error}</p> : null}
    </>
  )
}

export function VoiceParts({ video, onSeek, onSave, saving, error }) {
  const voices = video.voices
  const muted = Array.isArray(voices?.muted) ? voices.muted : []
  if (!voices || (!onSave && muted.length === 0)) {
    return null
  }

  return (
    <div className="mt-4">
      <h3 className="mb-2 text-[0.95rem] font-semibold text-ink">{muted.length > 0 ? 'Voices muted' : 'Voices'}</h3>
      {muted.length > 0 ? (
        <p className="text-[0.9rem] text-body">{muted.map(([start, end]) => range(start, end)).join(', ')}</p>
      ) : null}
      {onSave ? (
        <OwnerControls video={video} onSeek={onSeek} onSave={onSave} saving={saving} error={error} />
      ) : (
        <p className="mt-2 text-[0.8rem] text-muted">{NOTE}</p>
      )}
    </div>
  )
}
