// The page where the owner of a clip checks which areas are blurred in the copy
// that visitors will get, changes them, and approves the copy. Only the owner:
// the server answers everyone else "not found".
//
// Changes stay on the page until they are saved together, because every save
// removes the copy and asks for a new one.
import { useEffect, useEffectEvent, useLayoutEffect, useReducer, useRef, useState } from 'react'
import { formatSeconds } from '../incidentHelpers'
import {
  ACTION_ROW,
  CARD,
  FORM_MESSAGE,
  FORM_MESSAGE_ERROR,
  GHOST_BTN,
  PAGE_CONTENT,
  PAGE_HEADING,
  PRIMARY_BTN,
  SECONDARY_BTN,
} from '../ui'
import { BlurPicture } from './BlurPicture'
import {
  activeAt,
  formatTimeInput,
  groupAreas,
  middleBox,
  newArea,
  readStretch,
  removeStretch,
  sameAreas,
} from './blurAreas'

const POLL_MS = 10_000
const ROWS = 50
// How long a new area lasts until the owner says otherwise.
const NEW_SECONDS = 2

const SECTION = `${CARD} min-w-0 p-5 max-[640px]:p-4`
const TITLE = 'font-heading text-xl text-ink'
const NOTE = 'mt-1 max-w-[70ch] text-[0.92rem] text-body'
const FIELD = 'grid gap-1 text-[0.88rem] font-semibold text-ink'
const INPUT = 'w-32 rounded-control border border-ink/15 bg-white/90 px-3 py-2 font-normal text-ink'
const DISABLED = 'disabled:cursor-not-allowed disabled:opacity-60'

const KINDS = { face: 'Face', plate: 'Plate' }
const describe = ({ kind, start, end }) =>
  `${KINDS[kind] || 'Other area'}, ${formatSeconds(start)} to ${formatSeconds(end)}`

const EMPTY = { review: null, areas: [], edit: null, conflict: false, gone: false, src: '', loads: 0 }
const savedAreas = (review) => review?.areas || []
const isChanged = (page) => !sameAreas(page.areas, savedAreas(page.review))

// review: the server's last answer. areas: its areas with the changes that are
// not saved. edit: the area being added ({box, from, to}) or removed ({group,
// from, to}). src: the file on the screen; loads counts them.
function reduce(page, action) {
  if (action.type === 'gone') return { ...page, gone: true }
  if (action.type === 'conflict') return { ...page, conflict: true }
  if (action.type === 'edit') return { ...page, edit: action.edit }
  if (action.type === 'change-edit') return page.edit ? { ...page, edit: { ...page.edit, ...action.fields } } : page
  if (action.type === 'areas') return { ...page, areas: action.areas, edit: null }

  // 'answer'
  const { review, replace, freshVideo } = action
  const old = page.review
  const sameVersion = old?.version === review.version
  if (old && !sameVersion && !replace && (page.edit || isChanged(page))) return { ...page, conflict: true }
  const keep = sameVersion && !replace
  // Every answer signs a new link to the same file, and a new address would
  // start the player over. An approval moves the file, so there the state counts.
  const sameFile = old?.copy_id === review.copy_id && old?.state === review.state && page.src && !freshVideo
  return {
    ...page,
    review: keep ? { ...review, areas: old.areas } : review,
    areas: keep ? page.areas : savedAreas(review),
    edit: keep ? page.edit : null,
    conflict: false,
    gone: false,
    src: sameFile ? page.src : review.playback_url || '',
    loads: sameFile ? page.loads : page.loads + 1,
  }
}

function AreaRow({ group, onShow, onRemove }) {
  const name = describe(group)
  return (
    <li className="flex flex-wrap items-center gap-2 border-t border-ink/10 py-2">
      <span className="min-w-0 flex-[1_1_200px] text-[0.94rem] text-ink">{name}</span>
      <button type="button" className={GHOST_BTN} aria-label={`Show ${name}`} onClick={() => onShow(group)}>
        Show
      </button>
      <button type="button" className={GHOST_BTN} aria-label={`Remove ${name}`} onClick={() => onRemove(group)}>
        Remove
      </button>
    </li>
  )
}

function AreaList({ groups, onShow, onRemove }) {
  return (
    <ul className="mt-2">
      {groups.map((group, i) => (
        <AreaRow key={`${i}-${group.kind}-${group.start}`} group={group} onShow={onShow} onRemove={onRemove} />
      ))}
    </ul>
  )
}

// The form for the area that is being added or removed. `error` is the reason
// why the times cannot be used.
function EditPanel({ edit, error, onChange, onUseMoment, onSubmit, onRemoveAll, onCancel }) {
  const titleRef = useRef(null)
  const removing = Boolean(edit.group)

  // The row that was pressed can be far down the page. When adding, the box in
  // the picture takes the focus instead.
  useEffect(() => {
    if (removing) titleRef.current?.focus()
  }, [removing])

  const field = (name, label) => (
    <div className="flex flex-wrap items-end gap-2">
      <label className={FIELD}>
        {label}
        <input
          type="text"
          className={INPUT}
          value={edit[name]}
          autoComplete="off"
          aria-describedby="blur-time-help"
          onChange={(event) => onChange({ [name]: event.target.value })}
        />
      </label>
      <button type="button" className={GHOST_BTN} onClick={() => onUseMoment(name)}>
        Use the moment shown<span className="sr-only"> for “{label}”</span>
      </button>
    </div>
  )

  return (
    <form
      className={SECTION}
      onSubmit={(event) => {
        event.preventDefault()
        onSubmit()
      }}
    >
      <h3 ref={titleRef} tabIndex={-1} className={TITLE}>
        {removing ? `Remove: ${describe(edit.group)}` : 'Add a blurred area'}
      </h3>
      {removing ? (
        <>
          <p className={NOTE}>It has a red frame in the picture. Remove all of it, or only the part between two times.</p>
          <div className={ACTION_ROW}>
            <button type="button" className={SECONDARY_BTN} onClick={onRemoveAll}>Remove all of it</button>
          </div>
        </>
      ) : (
        <p id="blur-box-help" className={NOTE}>
          Draw a box in the picture, or drag the one that is there; its corners change its size. With the keyboard,
          the arrow keys move the box, and Shift with an arrow key changes its size. The box stays in one place, so
          make it large enough for something that moves.
        </p>
      )}
      <div className="mt-4 flex flex-wrap gap-x-6 gap-y-3">
        {field('from', 'From')}
        {field('to', 'To')}
      </div>
      <p id="blur-time-help" className="mt-2 text-[0.86rem] text-muted">
        Minutes and seconds, such as 1:05.5. The slider under the picture changes the moment shown.
      </p>
      {error ? <p role="alert" className={`${FORM_MESSAGE_ERROR} mt-3`}>{error}</p> : null}
      <div className={ACTION_ROW}>
        <button type="submit" className={PRIMARY_BTN}>{removing ? 'Remove this part' : 'Add this area'}</button>
        <button type="button" className={SECONDARY_BTN} onClick={onCancel}>Cancel</button>
      </div>
    </form>
  )
}

function statusText(state, isPrivate) {
  if (state === 'preparing') {
    return 'A new copy is being made. This can take some minutes. It appears here by itself, and you can also come back later.'
  }
  if (state === 'failed') return 'The copy could not be made, so there is nothing to approve. Visitors do not see this video.'
  if (state === 'to_approve') return 'Look at this copy and approve it if it is right. Visitors do not see the video before that.'
  if (state === 'approved') {
    return isPrivate
      ? 'You approved this copy. The video is private, so visitors do not see it.'
      : 'You approved this copy. It is what visitors see.'
  }
  return isPrivate
    ? 'There is no copy to check. One is made when the video is no longer private.'
    : 'There is no copy to check.'
}

export function BlurReviewPage({ videoId, videoTitle, isPrivate, apiBase, authFetch, onBack }) {
  const [page, dispatch] = useReducer(reduce, EMPTY)
  const [error, setError] = useState('')
  const [editError, setEditError] = useState('')
  const [busy, setBusy] = useState('')
  const [pollCount, setPollCount] = useState(0)
  const [rows, setRows] = useState(ROWS)
  const [ownSize, setOwnSize] = useState(null)
  const [moment, setMoment] = useState({ time: 0, playing: false })
  // The number of the load whose video could not be played.
  const [failedLoad, setFailedLoad] = useState(-1)
  const videoRef = useRef(null)
  const pictureRef = useRef(null)
  const headingRef = useRef(null)
  const statusRef = useRef(null)
  const addRef = useRef(null)
  const focusAddRef = useRef(false)
  // Only the latest request may change the page.
  const requestRef = useRef(0)

  const { review, areas, edit, conflict, gone, src, loads } = page
  const state = review?.state
  const changed = isChanged(page)
  const hasCopy = state === 'to_approve' || state === 'approved'
  const videoFailed = hasCopy && (!src || failedLoad === loads)
  const size = review?.width && review?.height ? { width: review.width, height: review.height } : null
  const areaSize = size || ownSize
  const groups = groupAreas(areas)
  const activeGroups = moment.playing ? [] : activeAt(groups, moment.time)

  // {status, review}, or null when a newer request took over or the page is
  // gone. Status 0: the server could not be reached.
  const request = async (path = '', method = 'GET', body = undefined) => {
    requestRef.current += 1
    const number = requestRef.current
    let answer
    try {
      const response = await authFetch(`${apiBase}/api/videos/${videoId}/copy-review/${path}`, {
        method,
        ...(body ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}),
      })
      const data = await response.json().catch(() => ({}))
      answer = { status: response.status, review: response.ok ? data.copy_review : undefined }
    } catch {
      answer = { status: 0 }
    }
    return number === requestRef.current ? answer : null
  }

  const load = async ({ replace = false, freshVideo = false, failure }) => {
    const answer = await request()
    if (!answer) return false
    if (answer.status === 404) {
      dispatch({ type: 'gone' })
    } else if (answer.review) {
      dispatch({ type: 'answer', review: answer.review, replace, freshVideo })
      setError('')
    } else {
      setError(failure)
      return false
    }
    return true
  }

  const run = async (label, action) => {
    if (busy) return
    setBusy(label)
    setError('')
    await action()
    setBusy('')
  }

  const firstLoad = useEffectEvent(() => load({ failure: 'The page could not be loaded. Please try again.' }))
  const dropRequests = useEffectEvent(() => {
    requestRef.current += 1
  })
  useEffect(() => {
    const timer = window.setTimeout(() => firstLoad(), 0)
    return () => {
      window.clearTimeout(timer)
      dropRequests()
    }
  }, [])

  // The browser keeps the scroll position of the page before.
  useLayoutEffect(() => {
    window.scrollTo(0, 0)
    headingRef.current?.focus({ preventScroll: true })
  }, [])

  const poll = useEffectEvent(async () => {
    if (!busy) await load({ failure: 'The server could not be reached. This page keeps trying.' })
    setPollCount((count) => count + 1)
  })
  const waiting = state === 'preparing' && !gone
  useEffect(() => {
    if (!waiting) return undefined
    const timer = window.setTimeout(() => poll(), POLL_MS)
    return () => window.clearTimeout(timer)
  }, [waiting, pollCount])

  // Saving and approving take away the button that had the focus. Whoever uses
  // the keyboard goes on from the sentence that says what happened.
  useEffect(() => {
    if (state && document.activeElement === document.body) {
      statusRef.current?.focus({ preventScroll: true })
    }
  }, [state])

  useEffect(() => {
    if (!edit && focusAddRef.current) {
      focusAddRef.current = false
      addRef.current?.focus()
    }
  }, [edit, areas])

  const closeEdit = (nextAreas) => {
    focusAddRef.current = true
    setEditError('')
    dispatch(nextAreas ? { type: 'areas', areas: nextAreas } : { type: 'edit', edit: null })
  }

  const duration = () => videoRef.current?.duration
  const seek = (seconds) => {
    const video = videoRef.current
    if (!video) return
    video.pause()
    video.currentTime = seconds
  }

  const startAdding = () => {
    const now = videoRef.current?.currentTime || 0
    const length = duration()
    const to = Number.isFinite(length) ? Math.min(now + NEW_SECONDS, length) : now + NEW_SECONDS
    setEditError('')
    dispatch({
      type: 'edit',
      edit: {
        box: middleBox(areaSize),
        from: formatTimeInput(Math.min(now, Math.max(0, to - NEW_SECONDS))),
        to: formatTimeInput(to),
      },
    })
  }

  const startRemoving = (group) => {
    if (!activeAt([group], moment.time).length || moment.playing) seek(group.start)
    setEditError('')
    dispatch({
      type: 'edit',
      edit: { group, from: formatTimeInput(group.start), to: formatTimeInput(group.end) },
    })
  }

  const submitEdit = () => {
    // An area may be stored to end after the video does; all of it can go.
    const stretch = readStretch(edit.from, edit.to, edit.group ? Math.max(edit.group.end, duration() || 0) : duration())
    if (stretch.error) {
      setEditError(stretch.error)
    } else if (edit.group) {
      closeEdit(removeStretch(areas, edit.group.pieces, stretch.from, stretch.to))
    } else {
      closeEdit([...areas, newArea(edit.box, stretch.from, stretch.to)])
    }
  }

  const removeAll = () => {
    const chosen = new Set(edit.group.pieces)
    closeEdit(areas.filter((area) => !chosen.has(area)))
  }

  const showGroup = (group) => {
    seek(group.start)
    pictureRef.current?.scrollIntoView?.({ block: 'nearest' })
  }

  const save = () => {
    if (state === 'approved' && !isPrivate && !window.confirm(
      'Visitors will not see this video until you approve the new copy. Save the changes?')) return
    run('save', async () => {
      const answer = await request('', 'PUT', { version: review.version, ...areaSize, areas })
      if (answer?.review) {
        dispatch({ type: 'answer', review: answer.review, replace: true })
      } else if (answer?.status === 409) {
        dispatch({ type: 'conflict' })
      } else if (answer) {
        setError(answer.status === 413
          ? 'There are too many areas to save. Your changes are still on this page.'
          : 'The changes could not be saved. They are still on this page, so you can try again.')
      }
    })
  }

  const approve = () => run('approve', async () => {
    const answer = await request('approve/', 'POST', { copy_id: review.copy_id })
    if (answer?.review) {
      dispatch({ type: 'answer', review: answer.review })
    } else if (answer?.status === 409) {
      const loaded = await load({ failure: 'This copy was replaced, and the new one could not be loaded. Please try again.' })
      if (loaded) setError('This copy was replaced and is not approved. Look at the current one first.')
    } else if (answer) {
      setError('The copy could not be approved. Please try again.')
    }
  })

  const loadCurrent = () => run('load', () =>
    load({ replace: true, failure: 'The current areas could not be loaded. Please try again.' }))
  const loadVideo = () => run('load', () =>
    load({ freshVideo: true, failure: 'The video could not be loaded. Please try again.' }))

  const leave = () => {
    if ((changed || edit) && !window.confirm('Your changes are not saved. Leave this page without them?')) return
    onBack()
  }

  let body
  if (gone) {
    body = <p className={SECTION}>There is no copy to check for this video.</p>
  } else if (!review) {
    body = error ? (
      <div>
        <button
          type="button"
          className={SECONDARY_BTN}
          onClick={() => run('load', () => load({ failure: 'The page could not be loaded. Please try again.' }))}
        >
          Try again
        </button>
      </div>
    ) : <p>Loading…</p>
  } else {
    body = (
      <>
        <p
          ref={statusRef}
          tabIndex={-1}
          role="status"
          className={`${FORM_MESSAGE} ${state === 'approved' ? 'bg-green-600/10 text-good' : 'bg-brand/10 text-ink'}`}
        >
          {statusText(state, isPrivate)}
        </p>

        {conflict ? (
          <div role="alert" className={FORM_MESSAGE_ERROR}>
            <p>The areas or the video changed elsewhere, so your changes cannot be saved. Loading the current areas drops them.</p>
            <button type="button" className={SECONDARY_BTN} aria-disabled={Boolean(busy)} onClick={loadCurrent}>
              Load the current areas
            </button>
          </div>
        ) : null}

        {hasCopy ? (
          <>
            <div ref={pictureRef} className={SECTION}>
              {src ? (
                <BlurPicture
                  key={loads}
                  src={src}
                  videoRef={videoRef}
                  startAt={moment.time}
                  size={size}
                  areas={areas}
                  marked={edit?.group?.pieces || []}
                  box={edit?.box}
                  onBox={(box) => dispatch({ type: 'change-edit', fields: { box } })}
                  onSize={setOwnSize}
                  onMoment={setMoment}
                  onError={() => setFailedLoad(loads)}
                />
              ) : null}
              {videoFailed ? (
                <div role="alert" className="mt-3">
                  <p className="text-bad">The video cannot be played right now.</p>
                  <button type="button" className={SECONDARY_BTN} aria-disabled={Boolean(busy)} onClick={loadVideo}>
                    Load the video again
                  </button>
                </div>
              ) : null}
              <p className={`${NOTE} mt-3`}>A frame shows where the picture is blurred.</p>
            </div>

            {edit ? (
              <EditPanel
                key={edit.group ? `${edit.group.kind}-${edit.group.start}-${edit.group.pieces[0].box}` : 'add'}
                edit={edit}
                error={editError}
                onChange={(fields) => dispatch({ type: 'change-edit', fields })}
                onUseMoment={(name) => dispatch({
                  type: 'change-edit',
                  fields: { [name]: formatTimeInput(videoRef.current?.currentTime || 0) },
                })}
                onSubmit={submitEdit}
                onRemoveAll={removeAll}
                onCancel={() => closeEdit()}
              />
            ) : (
              <div className={SECTION}>
                {changed ? (
                  <p className="font-semibold text-warn">
                    You have changes that are not saved. The frames show them, but the video is not blurred that way
                    yet. Save or undo them before you approve.
                  </p>
                ) : null}
                <div className={ACTION_ROW}>
                  <button
                    ref={addRef}
                    type="button"
                    className={`${SECONDARY_BTN} ${DISABLED}`}
                    disabled={!areaSize || videoFailed}
                    onClick={startAdding}
                  >
                    Add a blurred area
                  </button>
                  {changed ? (
                    <>
                      <button type="button" className={`${PRIMARY_BTN} ${DISABLED}`} disabled={conflict} aria-disabled={Boolean(busy) || conflict} onClick={save}>
                        {busy === 'save' ? 'Saving…' : 'Save and make a new copy'}
                      </button>
                      <button
                        type="button"
                        className={SECONDARY_BTN}
                        onClick={() => { if (!busy) closeEdit(savedAreas(review)) }}
                      >
                        Undo changes
                      </button>
                    </>
                  ) : null}
                  {state === 'to_approve' ? (
                    <button
                      type="button"
                      className={`${changed ? SECONDARY_BTN : PRIMARY_BTN} ${DISABLED}`}
                      disabled={changed || conflict || videoFailed}
                      aria-disabled={Boolean(busy) || changed || conflict || videoFailed}
                      onClick={approve}
                    >
                      {busy === 'approve' ? 'Approving…' : 'Approve this copy'}
                    </button>
                  ) : null}
                </div>
              </div>
            )}

            <div className={SECTION}>
              <h3 className={TITLE}>Blurred at this moment</h3>
              {moment.playing ? <p className={NOTE}>Pause the video to see the list for that moment.</p> : null}
              {!moment.playing && !activeGroups.length ? <p className={NOTE}>Nothing is blurred at this moment.</p> : null}
              <AreaList groups={activeGroups} onShow={showGroup} onRemove={startRemoving} />
            </div>

            <div className={SECTION}>
              <h3 className={TITLE}>All areas ({groups.length})</h3>
              {groups.length ? null : <p className={NOTE}>No areas are blurred.</p>}
              <AreaList groups={groups.slice(0, rows)} onShow={showGroup} onRemove={startRemoving} />
              {groups.length > rows ? (
                <button type="button" className={SECONDARY_BTN} onClick={() => setRows(rows + ROWS)}>
                  Show more
                </button>
              ) : null}
            </div>
          </>
        ) : null}
      </>
    )
  }

  return (
    <section className={`${PAGE_CONTENT} mx-auto mt-6 max-w-[900px] grid-cols-1`}>
      <div className={`${PAGE_HEADING} wrap-anywhere`}>
        <h2 ref={headingRef} tabIndex={-1}>Check the blurring</h2>
        <p>{videoTitle}</p>
        <p>Faces and plates are blurred automatically. Some may be missed.</p>
      </div>
      <div>
        <button type="button" className={SECONDARY_BTN} onClick={leave}>Back to the video</button>
      </div>
      {error ? <p role="alert" className={FORM_MESSAGE_ERROR}>{error}</p> : null}
      {body}
    </section>
  )
}
