import { useCallback, useEffect, useRef, useState } from 'react'
import { SignIn, UserButton } from '@clerk/react'
import { getDevAuthUserId, useAppAuth, useAppUser } from './devAuth'
import IncidentReport from './IncidentReport'
import { MAX_UPLOAD_BYTES, tooLargeMessage } from './uploadLimits'
import { isServiceUnavailable, retryDelayMs } from './serviceStatus'
import { formatTimestamp } from './time'
import {
  ACTION_ROW,
  CARD,
  EYEBROW,
  FORM_ACTIONS,
  FORM_MESSAGE_ERROR,
  FORM_MESSAGE_SUCCESS,
  GHOST_BTN,
  PAGE_CONTENT,
  PAGE_HEADING,
  PRIMARY_BTN,
  SECONDARY_BTN,
} from './ui'

// Re-analysis is only offered on your own videos, and only from a state the
// backend will accept, so the button mirrors its rules rather than inviting a
// request that will 409.
const REQUEUEABLE_ANALYSIS_STATUSES = ['complete', 'failed', 'cancelled']

// Keep in step with STALE_PROCESSING_MINUTES in worker_services.py. A job whose
// worker has gone quiet for longer than this is wedged, not running, and its
// owner needs a way to re-queue it.
const STALE_PROCESSING_MS = 5 * 60 * 1000

// Videos per feed page; Load more fetches the next page of the same size.
const FEED_PAGE_SIZE = 24

const isStaleProcessing = (post, now) => {
  if (post?.analysis_status !== 'processing') {
    return false
  }

  if (!post.worker_last_seen_at) {
    return true
  }

  const lastSeen = new Date(post.worker_last_seen_at).getTime()
  if (Number.isNaN(lastSeen)) {
    return true
  }

  return now - lastSeen > STALE_PROCESSING_MS
}

// The author line, shared by the feed card, the admin card and the detail
// page. Same reasoning: three consumers, one definition.
const AUTHOR_NAME = 'font-bold text-ink'
const AUTHOR_HANDLE = 'text-[0.8rem] font-medium tracking-[0.015em] text-muted'

// Tag pills. The base is shared; the variant carries the source, which is the
// only thing that differs and the thing a reader actually needs to tell apart.
const TAG_PILL = 'inline-flex items-center gap-2 rounded-full border px-2.5 py-1 ' +
  'text-[0.76rem] font-bold tracking-[0.01em]'
const TAG_VARIANT = {
  user: 'border-blue-700/20 bg-blue-500/10 text-brand',
  admin: 'border-red-700/20 bg-red-600/10 text-bad',
  ai: 'border-green-800/20 bg-green-500/10 text-good',
  toggle: 'cursor-pointer border-ink/10 bg-ink/5 text-ink',
}

// The player. aspect-video plus a max height keeps a portrait clip from
// filling the screen, and object-contain stops it being cropped to fit.
const VIDEO = 'mt-4 aspect-video max-h-[72vh] w-full rounded-card bg-black ' +
  'object-contain shadow-[0_14px_34px_rgba(15,23,42,0.12)]'
const VIDEO_PLACEHOLDER = 'mt-4 grid min-h-[240px] place-items-center rounded-card ' +
  'border border-ink/10 bg-ink/[0.04] text-sm font-medium text-muted'

// The lifted shadow previously applied only inside the feed and detail action
// rows, so an active Like in a comment thread looked flatter than the same
// control elsewhere. Unified deliberately rather than reproducing the
// inconsistency.
const GHOST_BTN_ACTIVE = 'border-transparent bg-gradient-to-br from-ink to-brand text-white ' +
  'shadow-[0_8px_20px_rgba(29,78,216,0.24)]'

const DANGER_BTN = 'cursor-pointer rounded-full border border-red-700/20 bg-red-600/10 px-4 py-2 ' +
  'font-bold text-bad transition-[background,transform,border-color] duration-200 ' +
  'hover:-translate-y-px hover:bg-red-600/15 ' +
  'disabled:translate-y-0 disabled:cursor-wait disabled:opacity-60'

// Comments render in two places and are deliberately styled differently: the
// detail thread is compact with the handle beside the name, while the admin
// list stacks them and sits heavier. That difference used to be emergent --
// a `.video-detail-page .comment-*` ancestor override -- so the admin styling
// was whatever happened to be left. It is now an explicit variant.
const COMMENT_STYLES = {
  detail: {
    card: 'mb-2 rounded-panel border border-ink/5 border-t-ink/10 bg-ink/[0.03] px-4 py-3',
    head: 'flex items-center justify-between gap-2',
    authorBlock: 'flex items-baseline gap-2',
    name: 'text-[0.94rem] font-semibold text-ink',
    handle: 'text-[0.9rem] text-muted',
  },
  admin: {
    card: 'rounded-panel border border-ink/5 bg-ink/[0.03] p-4',
    head: 'flex items-start justify-between gap-2',
    authorBlock: 'grid gap-0.5',
    name: 'text-[0.94rem] font-bold text-ink',
    handle: 'text-[0.82rem] text-muted',
  },
}

// The upload form styles its fields by element rather than by class, so the
// faithful translation is scoped variants on the form. Classing every input
// individually would say the same thing five times.
const UPLOAD_FIELDS =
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

// The error for a video over the limit, naming the file's own size.
const oversizedFileMessage = (file) =>
  `${tooLargeMessage(MAX_UPLOAD_BYTES)} This one is ${(file.size / 1048576).toFixed(1)} MB.`

// The three visibilities the backend accepts, in the order a poster weighs them.
const VISIBILITY_OPTIONS = [
  ['public', 'Public', 'In the feed and search for everyone.'],
  ['unlisted', 'Unlisted', 'Anyone with the link can watch; not in the feed or search.'],
  ['private', 'Private', 'Only you and admins. Best for an incident you may report -- plates and your location stay off the site.'],
]

// Tag editing, shared by the admin editor on a feed card and the tag section
// of the upload form.
const CHIP_LIST = 'mt-2 flex flex-wrap gap-2'
const TAG_FIELD_LABEL = 'text-[0.82rem] font-bold uppercase tracking-[0.16em] text-muted'
const TAG_ROW = 'flex flex-wrap items-center gap-2'
const TAG_INPUT = 'min-w-0 flex-[1_1_240px] rounded-control border border-ink/15 bg-white/90 ' +
  'px-3 py-2 font-normal text-ink'

const SCREEN = 'grid min-h-svh place-items-center p-8 max-[640px]:p-5'

// Empty-state and upload cards style their own heading and copy.
const CARD_COPY = '[&>h3]:mt-2 [&>h3]:font-heading [&>h3]:text-2xl [&>h3]:text-ink ' +
  '[&>p]:mt-2 [&>p]:max-w-[60ch] [&>p]:text-body'

const VIDEO_META = 'mt-3 flex flex-wrap gap-2 max-[640px]:gap-2 ' +
  '[&>span]:rounded-full [&>span]:bg-ink/[0.06] [&>span]:px-2.5 [&>span]:py-1 ' +
  '[&>span]:text-[0.86rem] [&>span]:text-ink'

const COMMENT_INPUT = 'w-full resize-y rounded-control border border-ink/15 bg-white/90 ' +
  'px-4 py-3 font-normal text-ink'

const COMMENTS_PANEL = 'grid gap-3 border-t border-ink/[0.08] bg-ink/[0.02]'
const COMMENTS_EMPTY = 'text-[0.82rem] text-muted'
const COMMENT_FORM = 'grid gap-2'
const ANALYSIS_ERROR = 'mt-2 text-[0.85rem] text-bad'

// A card's title opens its video. Before, the only way in was the Comment
// button, which nobody would guess.
const TITLE_LINK = 'cursor-pointer text-left hover:text-brand hover:underline focus-visible:underline'

function App() {
  const { isLoaded, isSignedIn, user } = useAppUser()
  const { getToken } = useAppAuth()
  const [activePage, setActivePage] = useState('feed')
  const [isAdmin, setIsAdmin] = useState(false)
  const [moderation, setModeration] = useState(null)
  const [moderationError, setModerationError] = useState('')
  const [allVideos, setAllVideos] = useState(null)
  const [allVideosError, setAllVideosError] = useState('')
  const [allVideosLoading, setAllVideosLoading] = useState(false)
  // Newest first by default: the video you just uploaded is the one you are
  // most likely looking for.
  const [allVideosSort, setAllVideosSort] = useState({ key: 'created_at', direction: 'desc' })
  const [posts, setPosts] = useState([])
  // Cursor for the next feed page (null: no more pages). Only a successful
  // first-page load or a Load more replaces it.
  const [feedNextCursor, setFeedNextCursor] = useState(null)
  const [feedLoadingMore, setFeedLoadingMore] = useState(false)
  const [feedLoadMoreError, setFeedLoadMoreError] = useState('')
  // Synchronous guard so a double click cannot start two Load more requests
  // before the disabled state renders.
  const feedLoadMoreInFlightRef = useRef(false)
  // 'loading' until the first feed fetch resolves, then 'loaded' or 'error'.
  // Without this the empty-state renders while the first load is still in
  // flight (and stays if that load fails), which read as "your feed is empty"
  // right after sign-in until a manual reload (QA ISSUE-5).
  const [feedStatus, setFeedStatus] = useState('loading')
  const [tagsExpandedByPostId, setTagsExpandedByPostId] = useState({})
  const [uploadTags, setUploadTags] = useState([])
  const [uploadTagDraft, setUploadTagDraft] = useState('')
  const [adminTagEditsByPostId, setAdminTagEditsByPostId] = useState({})
  const [adminTagDraftsByPostId, setAdminTagDraftsByPostId] = useState({})
  const [adminTagSavingByPostId, setAdminTagSavingByPostId] = useState({})
  const [searchQuery, setSearchQuery] = useState('')
  const [searchResults, setSearchResults] = useState([])
  const [searchLoading, setSearchLoading] = useState(false)
  const [searchError, setSearchError] = useState('')
  const [searchHasSearched, setSearchHasSearched] = useState(false)
  const [commentsByPostId, setCommentsByPostId] = useState({})
  const [commentDraftsByPostId, setCommentDraftsByPostId] = useState({})
  const [replyDraftsByCommentId, setReplyDraftsByCommentId] = useState({})
  const [replyComposerOpenByCommentId, setReplyComposerOpenByCommentId] = useState({})
  const [loadingCommentsByPostId, setLoadingCommentsByPostId] = useState({})
  const [likeLoadingByPostId, setLikeLoadingByPostId] = useState({})
  const [commentLoadingByPostId, setCommentLoadingByPostId] = useState({})
  const [commentLikeLoadingByCommentId, setCommentLikeLoadingByCommentId] = useState({})
  const [replyLoadingByCommentId, setReplyLoadingByCommentId] = useState({})
  const [uploadTitle, setUploadTitle] = useState('')
  const [uploadDescription, setUploadDescription] = useState('')
  const [uploadVisibility, setUploadVisibility] = useState('public')
  const [uploadFile, setUploadFile] = useState(null)
  const [uploadError, setUploadError] = useState('')
  const [uploadSuccess, setUploadSuccess] = useState('')
  const [uploading, setUploading] = useState(false)
  const viewedVideoIdsRef = useRef(new Set())
  // Feed outage retry: one pending timer at most, cleared on success, on any
  // new loadFeed call and on unmount. mountedRef is set inside the effect (not
  // as the initial value) so StrictMode's mount/unmount/mount keeps working.
  const feedRetryTimerRef = useRef(null)
  const feedRetryAttemptRef = useRef(0)
  // Each loadFeed call takes a sequence number; only the latest call may touch
  // feed state or schedule a retry, so a superseded in-flight request (say a
  // slow timer retry overtaken by "Try again") cannot undo the newer outcome.
  const feedRequestSeqRef = useRef(0)
  const mountedRef = useRef(false)
  const [currentVideo, setCurrentVideo] = useState(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailReturnPage, setDetailReturnPage] = useState('feed')
  const [shareStatusByPostId, setShareStatusByPostId] = useState({})
  const [analysisRequestLoadingByPostId, setAnalysisRequestLoadingByPostId] = useState({})
  const [analysisRequestErrorByPostId, setAnalysisRequestErrorByPostId] = useState({})

  const API_BASE = import.meta.env.VITE_API_BASE || 'http://localhost:8000'

  // The clock render reads, for relative timestamps and stale-job checks.
  // It ticks every minute, and authFetch also refreshes it, so something the
  // server has only just created never reads as being in the future.
  const [now, setNow] = useState(() => Date.now())
  const refreshNow = useCallback(() => setNow(Date.now()), [])

  useEffect(() => {
    const timer = window.setInterval(refreshNow, 60 * 1000)
    return () => window.clearInterval(timer)
  }, [refreshNow])

  // Every backend call goes through this so the Clerk session token is attached
  // consistently. The backend treats the token as the authoritative identity;
  // the X-Clerk-User-Id header some callers still send is ignored once
  // REQUIRE_CLERK_JWT is enabled server-side.
  const authFetch = useCallback(
    async (url, options = {}) => {
      let token
      try {
        token = await getToken()
      } catch {
        // Signed out, or the token could not be refreshed. Fall through as an
        // anonymous request rather than breaking public reads like the feed.
        token = null
      }

      const headers = { ...(options.headers || {}) }
      if (token) {
        headers.Authorization = `Bearer ${token}`
      }
      // Dev sign-in stub (Vite dev server only): the local backend identifies
      // the caller from this header while REQUIRE_CLERK_JWT is off.
      const devAuthUserId = import.meta.env.DEV && getDevAuthUserId()
      if (devAuthUserId && !Object.keys(headers).some((name) => name.toLowerCase() === 'x-clerk-user-id')) {
        headers['X-Clerk-User-Id'] = devAuthUserId
      }

      const response = await fetch(url, { ...options, headers })
      refreshNow()
      return response
    },
    [getToken, refreshNow],
  )

  // Live analysis updates.
  //
  // Entirely optional: if the socket cannot open -- an older deployment still
  // served by WSGI, a network that blocks WebSockets -- the site behaves as it
  // always has and needs a reload to show new state. Nothing here is allowed to
  // surface an error to the user over what is a progressive enhancement.
  useEffect(() => {
    if (!API_BASE) {
      return undefined
    }

    let socket
    let reconnectTimer
    let closedByUs = false
    let backoffMs = 1000

    const applyUpdate = (update) => {
      const merge = (item) =>
        item && item.id === update.video_id
          ? {
              ...item,
              approval_status: update.approval_status ?? item.approval_status,
              analysis_status: update.analysis_status ?? item.analysis_status,
              analysis_stage: update.analysis_stage ?? item.analysis_stage,
              analysis_progress: update.analysis_progress ?? item.analysis_progress,
              ai_summary: update.ai_summary ?? item.ai_summary,
              ai_tags: update.ai_tags ?? item.ai_tags,
              tags: update.tags ?? item.tags,
              duration_seconds: update.duration_seconds ?? item.duration_seconds,
              thumbnail_url: update.thumbnail_url ?? item.thumbnail_url,
            }
          : item

      setPosts((current) => current.map(merge))
      setSearchResults((current) => current.map(merge))
      setCurrentVideo((current) => merge(current))
    }

    const connect = () => {
      let url
      try {
        url = new URL(API_BASE)
      } catch {
        return
      }

      url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
      url.pathname = '/ws/analysis/'

      try {
        socket = new WebSocket(url.toString())
      } catch {
        return
      }

      socket.onmessage = (event) => {
        try {
          const update = JSON.parse(event.data)
          if (update && update.type === 'analysis' && update.video_id) {
            applyUpdate(update)
          }
        } catch {
          // A message we cannot parse is not worth breaking the page over.
        }
      }

      socket.onopen = () => {
        backoffMs = 1000
      }

      socket.onclose = () => {
        if (closedByUs) {
          return
        }

        // Back off up to 30s. A deployment without WebSockets would otherwise
        // reconnect forever at full speed.
        reconnectTimer = window.setTimeout(connect, backoffMs)
        backoffMs = Math.min(backoffMs * 2, 30000)
      }
    }

    connect()

    return () => {
      closedByUs = true
      window.clearTimeout(reconnectTimer)
      socket?.close()
    }
  }, [API_BASE])

  const normalizeTagText = (value) => {
    return String(value || '').trim()
  }

  const normalizeTagSource = (value, fallback = 'user') => {
    const source = String(value || fallback).trim().toLowerCase()
    return ['user', 'admin', 'ai'].includes(source) ? source : fallback
  }

  const getDisplayName = (item) => {
    return item?.display_name || item?.username || 'Dash User'
  }

  const getHandle = (item) => {
    return item?.username || 'dash_user'
  }

  const normalizeTagObjects = (tags, fallbackSource = 'user') => {
    const seen = new Set()
    const normalized = []

    if (!Array.isArray(tags)) {
      return normalized
    }

    tags.forEach((tag) => {
      const rawTag = typeof tag === 'string' ? { text: tag, source: fallbackSource } : (tag || {})
      const text = normalizeTagText(rawTag.text || rawTag.name || rawTag.label)
      if (!text) {
        return
      }

      const source = normalizeTagSource(rawTag.source, fallbackSource)
      const dedupeKey = text.toLowerCase()
      if (seen.has(dedupeKey)) {
        return
      }

      seen.add(dedupeKey)
      normalized.push({ text, source })
    })

    return normalized
  }

  const addTagToList = (tags, value, source = 'user') => {
    return normalizeTagObjects([...(tags || []), { text: value, source }], source)
  }

  const removeTagAtIndex = (tags, index) => {
    return (tags || []).filter((_, tagIndex) => tagIndex !== index)
  }

  const getTagColorClass = (source) => {
    if (source === 'admin') {
      return TAG_VARIANT.admin
    }

    if (source === 'ai') {
      return TAG_VARIANT.ai
    }

    return TAG_VARIANT.user
  }

  // Status colours as classes rather than inline hex, so they sit in the same
  // system as the rest of the palette. The dot and the progress fill share an
  // entry, which is what keeps them from disagreeing.
  const STATUS_TONE = {
    complete: 'bg-emerald-500',
    processing: 'bg-amber-500',
    failed: 'bg-red-500',
    cancelled: 'bg-slate-500',
    pending: 'bg-slate-400',
  }

  const statusTone = (status) => STATUS_TONE[status] || STATUS_TONE.pending

  // Jump the detail player to a detected moment.
  //
  // The player is found by query rather than held in a ref. The page is built
  // from plain render* functions rather than components, so the compiler
  // cannot tell that a ref read inside this callback happens on click rather
  // than during render, and flags the whole subtree. Only one detail player
  // exists at a time, so a query is unambiguous and costs nothing.
  //
  // Seeking a video that has not loaded metadata yet silently does nothing, so
  // wait for it rather than appear to ignore the click. play() is best-effort:
  // browsers reject it without a user gesture, and the seek is the point.
  const seekDetailVideo = useCallback((seconds) => {
    const player = document.querySelector('video.detail-video')
    if (!player) {
      return
    }

    const jump = () => {
      player.currentTime = seconds
      const played = player.play()
      if (played && typeof played.catch === 'function') {
        played.catch(() => {})
      }
    }

    if (player.readyState >= 1) {
      jump()
      return
    }

    player.addEventListener('loadedmetadata', jump, { once: true })

    // readyState 0 means loading has not started, and a player that was told
    // not to preload will never fire loadedmetadata on its own -- the listener
    // above would wait forever. The detail player currently preloads metadata
    // so this cannot happen today, but it costs one line to stop a change to
    // that attribute turning every marker into a dead click.
    if (player.readyState === 0) {
      player.load()
    }
  }, [])

  // m:ss, matching how the player itself shows time. A viewer comparing a
  // marker against the scrubber should not have to convert anything.
  const formatClipTime = (seconds) => {
    const total = Math.max(0, Math.floor(Number(seconds) || 0))
    const minutes = Math.floor(total / 60)
    return `${minutes}:${String(total % 60).padStart(2, '0')}`
  }

  // Whether the footage looks like it came from a dashcam.
  //
  // Rendered with its reasoning rather than as a bare yes/no, because it is a
  // heuristic -- two cheap signals, road objects and orientation -- and a
  // viewer should be able to see what it was based on and disagree.
  //
  // A missing verdict is not a negative one. Videos that were never analyzed,
  // or analyzed before the classifier existed, say nothing here rather than
  // claiming they are not dashcam footage.
  const renderDashcamBadge = (post) => {
    const verdict = post.dashcam_classification
    if (!verdict || typeof verdict.looks_like_dashcam !== 'boolean') {
      return null
    }

    const isDashcam = verdict.looks_like_dashcam
    return (
      <div
        className={[
          'mt-2 inline-flex flex-wrap items-baseline gap-2 rounded-full border px-2.5 py-1 text-[0.82rem]',
          isDashcam
            ? 'border-[#cfe6d6] bg-[#eef7f0] text-[#1e5b34]'
            : 'border-[#eedfb4] bg-[#fdf6e7] text-[#7a5a12]',
        ].join(' ')}
        title={verdict.reason ? `Because: ${verdict.reason}` : undefined}
      >
        <span className="font-semibold">
          {isDashcam ? 'Looks like dashcam footage' : 'May not be dashcam footage'}
        </span>
        {verdict.reason ? (
          <span className="opacity-85">{verdict.reason}</span>
        ) : null}
      </div>
    )
  }

  // What the analysis actually concluded. Until now this was stored, served,
  // and never shown -- the whole pipeline was invisible to the person the
  // video belongs to.
  const renderAiSummary = (post) => {
    if (!post.ai_summary) {
      return null
    }

    return (
      <p className="mt-2 rounded-r-control border-l-[3px] border-[#d0d7de] bg-[#f6f8fa] px-3 py-2 text-[0.9rem] leading-[1.45] text-body" title="Generated by automatic analysis">
        {post.ai_summary}
      </p>
    )
  }

  // Detected objects and when they were on screen. Clicking one seeks there.
  //
  // These are observations, not incidents: the analyzer reports what it saw
  // and when, and claims nothing about whether anything happened. The wording
  // stays deliberately flat for that reason.
  const renderDetectionTimeline = (video, onSeek) => {
    const events = Array.isArray(video.ai_events) ? video.ai_events : []
    if (events.length === 0) {
      return null
    }

    return (
      <div className="mt-4">
        <h3 className="mb-2 text-[0.95rem] font-semibold text-ink">What the analysis saw</h3>
        <ul className="m-0 flex list-none flex-col gap-2 p-0">
          {events.map((event) => {
            const start = Number(event.timestamp_seconds) || 0
            const end = Number(event.last_seen_seconds)
            // A single sighting has no span worth showing; a range implies the
            // object was tracked between the two, which sampling cannot claim.
            const spans = Number.isFinite(end) && end > start
            return (
              <li key={`${event.label}-${start}`} className="flex items-baseline gap-2 text-[0.9rem]">
                <button
                  type="button"
                  className="min-w-[52px] shrink-0 cursor-pointer rounded-control border border-[#d0d7de] bg-white px-2 py-1 text-[0.85rem] tabular-nums text-brand hover:border-[#a5b4fc] hover:bg-[#eef2ff]"
                  onClick={() => onSeek(start)}
                  title={`Jump to ${formatClipTime(start)}`}
                >
                  {formatClipTime(start)}
                </button>
                <span className="font-medium text-ink">{event.label}</span>
                {spans ? (
                  <span className="text-[0.85rem] text-muted">
                    seen until {formatClipTime(end)}
                  </span>
                ) : (
                  <span className="text-[0.85rem] text-muted">single frame</span>
                )}
              </li>
            )
          })}
        </ul>
      </div>
    )
  }

  // One row shape, three callers. This was three near-identical copies built
  // from inline styles, which is how #666 and #999 -- two greys that exist
  // nowhere else -- survived the palette cleanup.
  const renderStatusRow = (tone, label, note = null, progress = null) => (
    <div className="mt-2">
      <div className="flex items-center gap-2">
        <span className={`inline-block size-2 rounded-full ${tone}`} />
        <span className="text-[0.9rem] text-muted">{label}</span>
        {note ? <span className="text-[0.85rem] text-muted">({note})</span> : null}
      </div>
      {progress !== null ? (
        <div className="mt-1 h-1 w-full overflow-hidden rounded-full bg-slate-200">
          {/* Width is data, so it stays inline; the colour is not. */}
          <div
            className={`h-full transition-[width] duration-300 ${tone}`}
            style={{ width: `${progress}%` }}
          />
        </div>
      ) : null}
    </div>
  )

  const renderAnalysisStatus = (post) => {
    // The backend derives one state from its three status fields; this used to
    // re-derive it here, reading approval_status directly to avoid showing
    // "Cancelled" for a video that had never run. The stored value is truthful
    // now and the state is served alongside it, so the two cases that are not
    // about a run in progress just render their label.
    if (post.state === 'not_started' || post.state === 'skipped') {
      const tone = post.state === 'skipped' ? STATUS_TONE.cancelled : STATUS_TONE.pending
      return renderStatusRow(tone, post.state_label)
    }

    if (!post.analysis_status) {
      return null
    }

    const status = post.analysis_status
    const stage = post.analysis_stage || 'queued'
    const progress = post.analysis_progress || 0
    const isProcessing = status === 'processing'

    return renderStatusRow(
      statusTone(status),
      isProcessing ? `Processing: ${progress}%` : status.charAt(0).toUpperCase() + status.slice(1),
      isProcessing && stage ? stage : null,
      isProcessing ? progress : null,
    )
  }

  const clerkEmail = user?.primaryEmailAddress?.emailAddress || user?.emailAddresses?.[0]?.emailAddress || ''
  const clerkFullName = [user?.firstName, user?.lastName].filter(Boolean).join(' ').trim() || user?.fullName || ''
  const clerkUsername =
    clerkFullName
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '') ||
    clerkEmail.split('@')[0] ||
    ''
  const clerkDisplayName =
    clerkFullName ||
    clerkUsername ||
    'Dash User'

  const identityPayload = {
    clerk_user_id: user?.id,
    email: clerkEmail,
    username: clerkUsername,
    display_name: clerkDisplayName,
    avatar_url: user?.imageUrl || '',
  }

  // Longest edge of the generated poster frame. Big enough for a feed card and
  // a row in the worker's table, small enough not to slow the upload down.
  const POSTER_MAX_EDGE = 640

  /// Read duration and grab a poster frame in one decode.
  //
  // The browser is the only place a frame can be captured before analysis:
  // approval happens first, so the analyzer cannot supply the thumbnail that
  // the approval decision needs. Seeking a little way in avoids the black or
  // blank frame most videos open on.
  const readVideoPreview = (file) => {
    return new Promise((resolve) => {
      const videoElement = document.createElement('video')
      const objectUrl = URL.createObjectURL(file)
      let settled = false

      const finish = (duration, posterBlob) => {
        if (settled) return
        settled = true
        URL.revokeObjectURL(objectUrl)
        resolve({ durationSeconds: duration, poster: posterBlob })
      }

      const capture = (duration) => {
        try {
          const width = videoElement.videoWidth
          const height = videoElement.videoHeight
          if (!width || !height) {
            finish(duration, null)
            return
          }

          const scale = Math.min(1, POSTER_MAX_EDGE / Math.max(width, height))
          const canvas = document.createElement('canvas')
          canvas.width = Math.round(width * scale)
          canvas.height = Math.round(height * scale)
          canvas.getContext('2d').drawImage(videoElement, 0, 0, canvas.width, canvas.height)

          // A failed capture must not fail the upload; the poster is a nicety.
          canvas.toBlob((blob) => finish(duration, blob), 'image/jpeg', 0.8)
        } catch {
          finish(duration, null)
        }
      }

      videoElement.preload = 'auto'
      videoElement.muted = true
      videoElement.playsInline = true

      videoElement.onloadedmetadata = () => {
        const duration = Number.isFinite(videoElement.duration)
          ? Math.max(0, Math.round(videoElement.duration))
          : 0

        // A second in, or the midpoint of a very short clip.
        videoElement.currentTime = Math.min(1, Math.max(0, videoElement.duration / 2 || 0))
        videoElement.onseeked = () => capture(duration)

        // Some containers never fire onseeked; do not hang the upload on it.
        window.setTimeout(() => finish(duration, null), 4000)
      }

      videoElement.onerror = () => finish(0, null)
      videoElement.src = objectUrl
    })
  }

  const markVideoViewed = async (videoId) => {
    if (!videoId || viewedVideoIdsRef.current.has(videoId)) {
      return
    }

    viewedVideoIdsRef.current.add(videoId)

    try {
      await authFetch(`${API_BASE}/api/videos/${videoId}/view/`, {
        method: 'POST',
      })
    } catch {
      // ignore view-count failures for now
    }
  }

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      window.clearTimeout(feedRetryTimerRef.current)
      feedRetryTimerRef.current = null
    }
  }, [])

  const loadFeed = async () => {
    // Any load (timer, "Try again", or a refresh after a mutation) replaces the
    // pending retry, so at most one timer is ever scheduled.
    window.clearTimeout(feedRetryTimerRef.current)
    feedRetryTimerRef.current = null
    feedRequestSeqRef.current += 1
    const requestSeq = feedRequestSeqRef.current
    const isSuperseded = () => requestSeq !== feedRequestSeqRef.current
    setFeedStatus((current) => (current === 'loaded' || current === 'unavailable' ? current : 'loading'))

    // A 503 or a network failure is an outage: show the reconnecting state and
    // try again with backoff. Only GET /api/feed/ is ever retried this way.
    const scheduleRetry = (retryAfter) => {
      if (!mountedRef.current || isSuperseded()) {
        return
      }
      setFeedStatus('unavailable')
      window.clearTimeout(feedRetryTimerRef.current)
      const delay = retryDelayMs(feedRetryAttemptRef.current, retryAfter)
      feedRetryAttemptRef.current += 1
      feedRetryTimerRef.current = window.setTimeout(() => {
        feedRetryTimerRef.current = null
        loadFeed()
      }, delay)
    }

    const headers = user?.id ? { 'X-Clerk-User-Id': user.id } : {}
    let res
    try {
      res = await authFetch(`${API_BASE}/api/feed/?limit=${FEED_PAGE_SIZE}`, { headers })
    } catch {
      // Only a thrown fetch means the server could not be reached: treat it as
      // an outage and keep retrying instead of stranding the user on an error card.
      scheduleRetry(null)
      return []
    }
    if (isSuperseded()) {
      return []
    }
    if (isServiceUnavailable(res)) {
      scheduleRetry(res.headers?.get?.('Retry-After') ?? null)
      return []
    }
    if (!res.ok) {
      setFeedStatus('error')
      return []
    }
    try {
      const data = await res.json()
      const items = data.items || []
      if (isSuperseded()) {
        // A newer load owns the feed state; hand the items back to the caller
        // without applying them.
        return items
      }
      window.clearTimeout(feedRetryTimerRef.current)
      feedRetryTimerRef.current = null
      feedRetryAttemptRef.current = 0
      setPosts(items)
      // A missing next_cursor (older backends) means there are no more pages.
      setFeedNextCursor(data.next_cursor || null)
      setFeedLoadMoreError('')
      setFeedStatus('loaded')
      return items
    } catch {
      // An unreadable body on an ok response is not an outage: a failed first
      // load must not masquerade as an empty feed, so show the error card.
      if (!isSuperseded()) {
        setFeedStatus('error')
      }
    }
    return []
  }

  // Appends the next feed page. It never touches feedStatus or the outage retry
  // timer: a failure only shows an inline message, and a click retries with the
  // same cursor. If the feed is reloaded meanwhile, the late page is dropped.
  const loadMoreFeed = async () => {
    if (!feedNextCursor || feedLoadMoreInFlightRef.current) {
      return
    }
    feedLoadMoreInFlightRef.current = true
    const requestSeq = feedRequestSeqRef.current
    const cursor = feedNextCursor
    setFeedLoadingMore(true)
    setFeedLoadMoreError('')
    try {
      const headers = user?.id ? { 'X-Clerk-User-Id': user.id } : {}
      const res = await authFetch(
        `${API_BASE}/api/feed/?limit=${FEED_PAGE_SIZE}&cursor=` + encodeURIComponent(cursor),
        { headers },
      )
      if (!res.ok) {
        throw new Error('Could not load more videos.')
      }
      const data = await res.json()
      if (requestSeq !== feedRequestSeqRef.current) {
        return
      }
      const items = data.items || []
      setPosts((current) => {
        const seen = new Set(current.map((post) => post.id))
        return [...current, ...items.filter((post) => !seen.has(post.id))]
      })
      setFeedNextCursor(data.next_cursor || null)
    } catch {
      if (requestSeq === feedRequestSeqRef.current) {
        setFeedLoadMoreError('Couldn’t load more videos.')
      }
    } finally {
      feedLoadMoreInFlightRef.current = false
      setFeedLoadingMore(false)
    }
  }

  const loadSearchResults = async (query) => {
    const normalizedQuery = String(query || '').trim()

    setSearchError('')
    setSearchHasSearched(true)

    if (!normalizedQuery) {
      setSearchResults([])
      return []
    }

    setSearchLoading(true)
    try {
      const headers = user?.id ? { 'X-Clerk-User-Id': user.id } : {}
      const response = await authFetch(
        `${API_BASE}/api/videos/search/?q=${encodeURIComponent(normalizedQuery)}&limit=20`,
        { headers },
      )

      if (isServiceUnavailable(response)) {
        throw new Error('Service unavailable, please try again shortly.')
      }
      if (!response.ok) {
        throw new Error('Could not search videos.')
      }

      const data = await response.json()
      const payload = data.payload || {}
      const items = payload.items || data.items || []
      setSearchResults(items)
      return items
    } catch (err) {
      setSearchResults([])
      setSearchError(err.message || 'Search failed.')
      return []
    } finally {
      setSearchLoading(false)
    }
  }

  const loadComments = async (videoId) => {
    if (!videoId) {
      return
    }

    setLoadingCommentsByPostId((current) => ({ ...current, [videoId]: true }))
    try {
      const headers = user?.id ? { 'X-Clerk-User-Id': user.id } : {}
      const res = await authFetch(`${API_BASE}/api/videos/${videoId}/comments/`, { headers })
      if (!res.ok) return
      const data = await res.json()
      const items = data.items || []
      setCommentsByPostId((current) => ({ ...current, [videoId]: items }))
      return items
    } catch {
      // ignore for now
    } finally {
      setLoadingCommentsByPostId((current) => ({ ...current, [videoId]: false }))
    }
    return []
  }

  const loadAdminOverview = async () => {
    const items = await loadFeed()
    setAdminTagEditsByPostId(
      items.reduce((accumulator, post) => {
        accumulator[post.id] = normalizeTagObjects(post.tags || [])
        return accumulator
      }, {}),
    )
    setAdminTagDraftsByPostId(
      items.reduce((accumulator, post) => {
        accumulator[post.id] = ''
        return accumulator
      }, {}),
    )
    await Promise.all(items.map((post) => loadComments(post.id)))
  }

  // Losing admin status also moves the user off the Admin page.
  const revokeAdmin = () => {
    setIsAdmin(false)
    setActivePage((current) => (current === 'admin' ? 'feed' : current))
  }

  const loadCurrentUserSummary = async () => {
    if (!user?.id) {
      revokeAdmin()
      return
    }

    try {
      const res = await authFetch(`${API_BASE}/api/auth/me/`, {
        headers: {
          'X-Clerk-User-Id': user.id,
        },
      })

      if (!res.ok) {
        revokeAdmin()
        return
      }

      const data = await res.json()
      if (data.is_admin) {
        setIsAdmin(true)
      } else {
        revokeAdmin()
      }
    } catch {
      revokeAdmin()
    }
  }

  const getDetailUrl = (videoId) => {
    if (typeof window === 'undefined') {
      return ''
    }

    const url = new URL(window.location.href)
    url.searchParams.set('video', videoId)
    return `${url.pathname}?${url.searchParams.toString()}`
  }

  const loadVideoDetail = async (videoId, options = {}) => {
    const { skipViewCount = false } = options
    if (!videoId) return
    if (!skipViewCount) {
      setDetailLoading(true)
      setCurrentVideo(null)
    }
    try {
      const headers = user?.id ? { 'X-Clerk-User-Id': user.id } : {}
      if (skipViewCount) {
        headers['X-Skip-View-Count'] = '1'
      }
      const res = await authFetch(`${API_BASE}/api/videos/${videoId}/`, { headers })
      if (!res.ok) return
      const data = await res.json()
      // Response envelope: payload.video
      const video = (data.payload && data.payload.video) || data.video || null
      setCurrentVideo(video)
      // preload comments for the detail page
      await loadComments(videoId)
    } catch {
      // ignore
    } finally {
      if (!skipViewCount) {
        setDetailLoading(false)
      }
    }
  }

  const openDetail = async (videoId, options = {}) => {
    const { updateHistory = true } = options
    const returnPage = activePage === 'detail' ? detailReturnPage : activePage

    setDetailReturnPage(returnPage || 'feed')
    setActivePage('detail')
    if (updateHistory && typeof window !== 'undefined') {
      window.history.pushState({}, '', getDetailUrl(videoId))
    }
    await loadVideoDetail(videoId)
  }

  const openAdminPanel = async () => {
    if (!isAdmin) {
      return
    }

    setActivePage('admin')
    await Promise.all([loadAdminOverview(), loadAllVideos()])
  }

  const closeDetail = () => {
    // A video opened from the Admin page must not lead a non-admin back there.
    const returnPage = detailReturnPage === 'admin' && !isAdmin ? 'feed' : detailReturnPage
    setActivePage(returnPage || 'feed')
    setCurrentVideo(null)
    if (typeof window !== 'undefined') {
      window.history.pushState({}, '', window.location.pathname)
    }
  }

  const toggleTagExpansion = (postId) => {
    if (!postId) {
      return
    }

    setTagsExpandedByPostId((current) => ({
      ...current,
      [postId]: !current[postId],
    }))
  }

  const updateUploadTagDraft = (value) => {
    setUploadTagDraft(value)
  }

  const addUploadTag = () => {
    const nextTag = normalizeTagText(uploadTagDraft)
    if (!nextTag) {
      return
    }

    setUploadTags((current) => addTagToList(current, nextTag, 'user'))
    setUploadTagDraft('')
  }

  const removeUploadTag = (index) => {
    setUploadTags((current) => removeTagAtIndex(current, index))
  }

  const updateAdminTagDraft = (videoId, value) => {
    setAdminTagDraftsByPostId((current) => ({
      ...current,
      [videoId]: value,
    }))
  }

  const addAdminTag = (videoId) => {
    const draft = normalizeTagText(adminTagDraftsByPostId[videoId])
    if (!draft) {
      return
    }

    setAdminTagEditsByPostId((current) => ({
      ...current,
      [videoId]: addTagToList(current[videoId] || [], draft, 'admin'),
    }))
    setAdminTagDraftsByPostId((current) => ({
      ...current,
      [videoId]: '',
    }))
  }

  const removeAdminTag = (videoId, index) => {
    setAdminTagEditsByPostId((current) => ({
      ...current,
      [videoId]: removeTagAtIndex(current[videoId] || [], index),
    }))
  }

  const saveAdminTags = async (videoId) => {
    if (!isAdmin || !videoId || adminTagSavingByPostId[videoId]) {
      return
    }

    const tags = normalizeTagObjects(adminTagEditsByPostId[videoId] || [])
    setAdminTagSavingByPostId((current) => ({ ...current, [videoId]: true }))

    try {
      const response = await authFetch(`${API_BASE}/api/videos/admin/videos/${videoId}/tags/`, {
        method: 'PATCH',
        headers: {
          'Content-Type': 'application/json',
          'X-Clerk-User-Id': user?.id || '',
        },
        body: JSON.stringify({ tags }),
      })

      if (!response.ok) {
        throw new Error('Could not update tags.')
      }

      const data = await response.json()
      const updatedVideo = data.video || data.payload?.video || {}

      setPosts((current) =>
        current.map((post) => (post.id === videoId ? { ...post, ...updatedVideo, tags: updatedVideo.tags || tags } : post)),
      )
      setCurrentVideo((current) =>
        current && current.id === videoId ? { ...current, ...updatedVideo, tags: updatedVideo.tags || tags } : current,
      )
      setAdminTagEditsByPostId((current) => ({
        ...current,
        [videoId]: normalizeTagObjects(updatedVideo.tags || tags),
      }))
    } catch {
      // ignore for now
    } finally {
      setAdminTagSavingByPostId((current) => ({ ...current, [videoId]: false }))
    }
  }

  const shareVideo = async (post) => {
    if (!post?.id) {
      return
    }

    const shareUrl = getDetailUrl(post.id)
    const shareText = `${post.title} on CaughtOnDash`

    try {
      if (navigator.share) {
        await navigator.share({ title: post.title, text: shareText, url: shareUrl })
      } else {
        await navigator.clipboard.writeText(`${window.location.origin}${shareUrl}`)
      }

      setShareStatusByPostId((current) => ({ ...current, [post.id]: 'shared' }))
      window.setTimeout(() => {
        setShareStatusByPostId((current) => ({ ...current, [post.id]: '' }))
      }, 1400)
    } catch {
      setShareStatusByPostId((current) => ({ ...current, [post.id]: 'failed' }))
      window.setTimeout(() => {
        setShareStatusByPostId((current) => ({ ...current, [post.id]: '' }))
      }, 1400)
    }
  }

  const renderTagPills = (videoId, tags, options = {}) => {
    const tagList = normalizeTagObjects(tags || [])
    const editable = Boolean(options.editable)
    if (tagList.length === 0 && !editable) {
      return null
    }

    const isExpanded = Boolean(tagsExpandedByPostId[videoId])
    const visibleTags = isExpanded || tagList.length <= 3 ? tagList : tagList.slice(0, 3)
    const hiddenCount = tagList.length - visibleTags.length
    const showToggle = editable || tagList.length > 3

    return (
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {visibleTags.length > 0 ? (
          visibleTags.map((tag, index) => (
            <span key={`${tag.text}-${index}`} className={`${TAG_PILL} ${getTagColorClass(tag.source)}`}>
              {tag.text}
            </span>
          ))
        ) : editable ? (
          <span className={`${TAG_PILL} ${TAG_VARIANT.toggle}`}>No tags yet</span>
        ) : null}

        {showToggle ? (
          <button
            type="button"
            className={`${TAG_PILL} ${TAG_VARIANT.toggle}`}
            onClick={() => toggleTagExpansion(videoId)}
            aria-expanded={isExpanded}
          >
            {isExpanded ? 'Hide tags' : hiddenCount > 0 ? `+${hiddenCount} more` : editable ? 'Add tags' : 'Manage tags'}
          </button>
        ) : null}
      </div>
    )
  }

  const renderTagEditor = (videoId, tags) => {
    const currentTags = normalizeTagObjects(adminTagEditsByPostId[videoId] || tags || [])
    const draftValue = adminTagDraftsByPostId[videoId] || ''

    return (
      <div className="mt-1 grid gap-2 rounded-panel border border-ink/[0.06] bg-ink/[0.03] p-3">
        <div className="flex items-center justify-between gap-2">
          <span className={TAG_FIELD_LABEL}>Edit tags</span>
          <button type="button" className={GHOST_BTN} onClick={() => toggleTagExpansion(videoId)}>
            Collapse
          </button>
        </div>

        <div className={CHIP_LIST}>
          {currentTags.map((tag, index) => (
            <span key={`${tag.text}-${index}`} className={`${TAG_PILL} ${getTagColorClass(tag.source)}`}>
              {tag.text}
              <button type="button" className="cursor-pointer border-none bg-transparent p-0 text-base leading-none text-inherit" onClick={() => removeAdminTag(videoId, index)}>
                ×
              </button>
            </span>
          ))}
        </div>

        <div className={TAG_ROW}>
          <input
            type="text"
            className={TAG_INPUT}
            value={draftValue}
            onChange={(event) => updateAdminTagDraft(videoId, event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter') {
                event.preventDefault()
                addAdminTag(videoId)
              }
            }}
            placeholder="Add an admin tag"
          />
          <button type="button" className={SECONDARY_BTN} onClick={() => addAdminTag(videoId)}>
            Add
          </button>
        </div>

        <div className={`${FORM_ACTIONS} mt-0`}>
          <button type="button" className={PRIMARY_BTN} onClick={() => saveAdminTags(videoId)} disabled={adminTagSavingByPostId[videoId]}>
            {adminTagSavingByPostId[videoId] ? 'Saving...' : 'Save tags'}
          </button>
        </div>
      </div>
    )
  }

  const updateCommentTree = (comments, commentId, updater) => {
    return (comments || []).map((comment) => {
      if (comment.id === commentId) {
        return updater(comment)
      }

      if (Array.isArray(comment.replies) && comment.replies.length > 0) {
        return {
          ...comment,
          replies: updateCommentTree(comment.replies, commentId, updater),
        }
      }

      return comment
    })
  }

  const openReplyComposer = (commentId, username) => {
    const replyHandle = username ? `@${username}` : ''
    setReplyComposerOpenByCommentId((current) => ({ ...current, [commentId]: true }))
    setReplyDraftsByCommentId((current) => {
      const existingDraft = current[commentId] || ''
      if (existingDraft.trim().length > 0) {
        return current
      }

      return {
        ...current,
        [commentId]: replyHandle ? `${replyHandle} ` : '',
      }
    })
  }

  const closeReplyComposer = (commentId) => {
    setReplyComposerOpenByCommentId((current) => ({ ...current, [commentId]: false }))
  }

  const toggleCommentLike = async (videoId, commentId) => {
    if (!videoId || !commentId || commentLikeLoadingByCommentId[commentId]) {
      return
    }

    setCommentLikeLoadingByCommentId((current) => ({ ...current, [commentId]: true }))
    try {
      const response = await authFetch(`${API_BASE}/api/videos/comments/${commentId}/like/`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(identityPayload),
      })

      if (!response.ok) {
        throw new Error('Could not update comment like.')
      }

      const data = await response.json()
      const result = data.comment || {}

      setCommentsByPostId((current) => ({
        ...current,
        [videoId]: updateCommentTree(current[videoId] || [], commentId, (comment) => ({
          ...comment,
          likes_count: result.likes_count ?? comment.likes_count,
          liked: result.liked ?? comment.liked,
        })),
      }))
    } catch {
      // ignore for now
    } finally {
      setCommentLikeLoadingByCommentId((current) => ({ ...current, [commentId]: false }))
    }
  }

  const handleReplySubmit = async (videoId, parentComment, event) => {
    event.preventDefault()
    if (!videoId || !parentComment?.id || replyLoadingByCommentId[parentComment.id]) {
      return
    }

    const text = (replyDraftsByCommentId[parentComment.id] || '').trim()
    if (!text) {
      return
    }

    setReplyLoadingByCommentId((current) => ({ ...current, [parentComment.id]: true }))
    try {
      const response = await authFetch(`${API_BASE}/api/videos/${videoId}/comments/`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          ...identityPayload,
          text,
          parent_comment_id: parentComment.id,
        }),
      })

      if (!response.ok) {
        throw new Error('Could not post reply.')
      }

      setReplyDraftsByCommentId((current) => ({ ...current, [parentComment.id]: '' }))
      closeReplyComposer(parentComment.id)
      await loadVideoDetail(videoId, { skipViewCount: true })
      await loadFeed()
    } catch {
      // ignore for now
    } finally {
      setReplyLoadingByCommentId((current) => ({ ...current, [parentComment.id]: false }))
    }
  }

  const toggleLike = async (videoId) => {
    if (!videoId || likeLoadingByPostId[videoId]) {
      return
    }

    setLikeLoadingByPostId((current) => ({ ...current, [videoId]: true }))
    try {
      const response = await authFetch(`${API_BASE}/api/videos/${videoId}/like/`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(identityPayload),
      })

      if (!response.ok) {
        throw new Error('Could not update like.')
      }

      const data = await response.json()
      const result = data.video || (data.payload && data.payload.video) || {}
      const applyLikeState = (item) =>
        item && item.id === videoId
          ? {
              ...item,
              likes_count: result.likes_count ?? item.likes_count,
              liked: result.liked ?? item.liked,
            }
          : item

      setPosts((current) =>
        current.map(applyLikeState),
      )
      setSearchResults((current) => current.map(applyLikeState))
      setCurrentVideo((current) =>
        applyLikeState(current),
      )
      setSearchResults((current) =>
        current.map((post) =>
          post.id === videoId
            ? {
                ...post,
                likes_count: result.likes_count ?? post.likes_count,
                liked: result.liked ?? post.liked,
              }
            : post,
        ),
      )
    } catch {
      // ignore for now
    } finally {
      setLikeLoadingByPostId((current) => ({ ...current, [videoId]: false }))
    }
  }

  const canRequestAnalysis = (post) => {
    if (!post || !user?.id) {
      return false
    }

    if (post.status !== 'ready') {
      return false
    }

    if (!(post.owner_clerk_user_id === user.id || isAdmin)) {
      return false
    }

    return REQUEUEABLE_ANALYSIS_STATUSES.includes(post.analysis_status) || isStaleProcessing(post, now)
  }

  // Reviewing is offered to the owner and to admins, matching the backend.
  // The incident report holds other people's details and the owner's location,
  // so the button appears only where the backend would answer.
  const canOpenIncident = (post) =>
    Boolean(post && user?.id && (post.owner_clerk_user_id === user.id || isAdmin))

  const canReview = (post) => {
    if (!post || !user?.id) {
      return false
    }

    if (post.approval_status !== 'pending_review') {
      return false
    }

    return post.owner_clerk_user_id === user.id || isAdmin
  }

  // Everything waiting on a moderator, in three groups.
  //
  // Fetched separately from the feed rather than derived from it: the feed is
  // capped and ordered for reading, while this needs every video in a given
  // state regardless of age -- a video stuck three weeks ago is exactly the
  // one worth surfacing.
  const loadModeration = useCallback(async () => {
    try {
      const response = await authFetch(`${API_BASE}/api/videos/admin/moderation/`)
      if (!response.ok) {
        setModerationError('Could not load the moderation queue.')
        return
      }
      setModeration(await response.json())
      setModerationError('')
    } catch {
      setModerationError('Could not reach the server.')
    }
  }, [authFetch, API_BASE])

  // Every video and its state, for the all-videos table. Separate from both the
  // feed (capped, ordered for reading) and the moderation groups (only things
  // needing a decision): this one is deliberately unfiltered, because the
  // question it answers is "where does everything stand", including the videos
  // that are perfectly fine.
  const loadAllVideos = useCallback(async () => {
    setAllVideosLoading(true)
    try {
      const response = await authFetch(`${API_BASE}/api/videos/admin/all/`)
      if (!response.ok) {
        setAllVideosError('Could not load the video list.')
        return
      }
      setAllVideos(await response.json())
      setAllVideosError('')
    } catch {
      setAllVideosError('Could not reach the server.')
    } finally {
      setAllVideosLoading(false)
    }
  }, [authFetch, API_BASE])

  // Clicking a column sorts by it; clicking the same one again reverses it.
  const toggleAllVideosSort = (key) => {
    setAllVideosSort((current) =>
      current.key === key
        ? { key, direction: current.direction === 'asc' ? 'desc' : 'asc' }
        : { key, direction: ALL_VIDEO_COLUMNS.find((c) => c.key === key)?.defaultDirection || 'asc' },
    )
  }

  const retryAnalysis = async (videoId) => {
    if (!videoId || analysisRequestLoadingByPostId[videoId]) {
      return
    }

    setAnalysisRequestLoadingByPostId((current) => ({ ...current, [videoId]: true }))
    try {
      const response = await authFetch(`${API_BASE}/api/videos/admin/jobs/${videoId}/retry/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({}),
      })
      if (!response.ok) {
        setModerationError('Could not retry that job.')
        return
      }
      await loadModeration()
      await loadFeed()
    } catch {
      setModerationError('Could not reach the server.')
    } finally {
      setAnalysisRequestLoadingByPostId((current) => ({ ...current, [videoId]: false }))
    }
  }

  const decideApproval = async (videoId, approve) => {
    if (!videoId || analysisRequestLoadingByPostId[videoId]) {
      return
    }

    setAnalysisRequestLoadingByPostId((current) => ({ ...current, [videoId]: true }))
    setAnalysisRequestErrorByPostId((current) => ({ ...current, [videoId]: '' }))

    try {
      const response = await authFetch(`${API_BASE}/api/videos/${videoId}/approval/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ approve }),
      })

      const data = await response.json().catch(() => ({}))

      if (!response.ok) {
        setAnalysisRequestErrorByPostId((current) => ({
          ...current,
          [videoId]: data.detail || 'Could not record that decision.',
        }))
        return
      }

      const updated = data.video || (data.payload && data.payload.video) || {}
      const applyDecision = (item) =>
        item && item.id === videoId
          ? {
              ...item,
              approval_status: updated.approval_status ?? (approve ? 'approved' : 'rejected'),
              analysis_status: updated.analysis_status ?? item.analysis_status,
              analysis_stage: updated.analysis_stage ?? item.analysis_stage,
              analysis_progress: updated.analysis_progress ?? 0,
              // The badge shows the derived state, not the raw fields above.
              // Without these it kept saying "Not started" after approval
              // until the page was reloaded.
              state: updated.state ?? item.state,
              state_label: updated.state_label ?? item.state_label,
            }
          : item

      setPosts((current) => current.map(applyDecision))
      setSearchResults((current) => current.map(applyDecision))
      setCurrentVideo((current) => applyDecision(current))
    } catch {
      setAnalysisRequestErrorByPostId((current) => ({
        ...current,
        [videoId]: 'Could not reach the server. Please try again.',
      }))
    } finally {
      setAnalysisRequestLoadingByPostId((current) => ({ ...current, [videoId]: false }))
    }
  }

  const requestAnalysis = async (videoId) => {
    if (!videoId || analysisRequestLoadingByPostId[videoId]) {
      return
    }

    setAnalysisRequestLoadingByPostId((current) => ({ ...current, [videoId]: true }))
    setAnalysisRequestErrorByPostId((current) => ({ ...current, [videoId]: '' }))

    try {
      const response = await authFetch(`${API_BASE}/api/videos/${videoId}/analyze/`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
      })

      const data = await response.json().catch(() => ({}))

      if (!response.ok) {
        // Surface the backend's reason ("Analysis is already queued", "Video is
        // not ready for analysis yet") rather than a generic failure.
        setAnalysisRequestErrorByPostId((current) => ({
          ...current,
          [videoId]: data.detail || 'Could not request analysis.',
        }))
        return
      }

      const updated = data.video || (data.payload && data.payload.video) || {}
      const applyAnalysisState = (item) =>
        item && item.id === videoId
          ? {
              ...item,
              analysis_status: updated.analysis_status ?? 'pending',
              analysis_stage: updated.analysis_stage ?? 'queued',
              analysis_progress: updated.analysis_progress ?? 0,
              analysis_error: updated.analysis_error ?? '',
              // A re-run goes back to review, and the badge reads the derived
              // state -- both have to follow, or the old status stays up.
              approval_status: updated.approval_status ?? item.approval_status,
              state: updated.state ?? item.state,
              state_label: updated.state_label ?? item.state_label,
            }
          : item

      setPosts((current) => current.map(applyAnalysisState))
      setSearchResults((current) => current.map(applyAnalysisState))
      setCurrentVideo((current) => applyAnalysisState(current))
    } catch {
      // Network-level failure. Binding the error and reading err.message here
      // makes the React Compiler bail on this whole component, which silences
      // its diagnostics for the entire file -- so keep this message static.
      setAnalysisRequestErrorByPostId((current) => ({
        ...current,
        [videoId]: 'Could not reach the server. Please try again.',
      }))
    } finally {
      setAnalysisRequestLoadingByPostId((current) => ({ ...current, [videoId]: false }))
    }
  }

  const deleteAdminVideo = async (videoId) => {
    if (!isAdmin || !videoId) {
      return
    }

    try {
      const response = await authFetch(`${API_BASE}/api/videos/admin/videos/${videoId}/`, {
        method: 'DELETE',
        headers: {
          'X-Clerk-User-Id': user?.id || '',
        },
      })

      if (!response.ok) {
        throw new Error('Could not delete video.')
      }

      setPosts((current) => current.filter((post) => post.id !== videoId))
      setCommentsByPostId((current) => {
        const next = { ...current }
        delete next[videoId]
        return next
      })
      if (currentVideo?.id === videoId) {
        closeDetail()
      }
      await loadFeed()
    } catch {
      // ignore for now
    }
  }

  const deleteAdminComment = async (videoId, commentId) => {
    if (!isAdmin || !videoId || !commentId) {
      return
    }

    try {
      const response = await authFetch(`${API_BASE}/api/videos/admin/comments/${commentId}/`, {
        method: 'DELETE',
        headers: {
          'X-Clerk-User-Id': user?.id || '',
        },
      })

      if (!response.ok) {
        throw new Error('Could not delete comment.')
      }

      await loadComments(videoId)
      await loadFeed()
      if (currentVideo?.id === videoId) {
        await loadVideoDetail(videoId, { skipViewCount: true })
      }
    } catch {
      // ignore for now
    }
  }

  const handleCommentSubmit = async (videoId, event) => {
    event.preventDefault()
    if (!videoId || commentLoadingByPostId[videoId]) {
      return
    }

    const text = (commentDraftsByPostId[videoId] || '').trim()
    if (!text) {
      return
    }

    setCommentLoadingByPostId((current) => ({ ...current, [videoId]: true }))
    try {
      const response = await authFetch(`${API_BASE}/api/videos/${videoId}/comments/`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          ...identityPayload,
          text,
        }),
      })

      if (!response.ok) {
        throw new Error('Could not post comment.')
      }

      setCommentDraftsByPostId((current) => ({ ...current, [videoId]: '' }))
      await loadVideoDetail(videoId, { skipViewCount: true })
      await loadFeed()
    } catch {
      // ignore for now
    } finally {
      setCommentLoadingByPostId((current) => ({ ...current, [videoId]: false }))
    }
  }

  const syncProfile = async () => {
    if (!user?.id) {
      return
    }

    try {
      await authFetch(`${API_BASE}/api/auth/bootstrap/`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(identityPayload),
      })
    } catch {
      // ignore bootstrap failures for now
    }
  }

  useEffect(() => {
    if (!isSignedIn || !user?.id) {
      return
    }

    const syncAndLoad = async () => {
      await syncProfile()
      await loadCurrentUserSummary()
      await loadFeed()

      const videoIdFromUrl = typeof window === 'undefined'
        ? ''
        : new URL(window.location.href).searchParams.get('video') || ''

      if (videoIdFromUrl) {
        await openDetail(videoIdFromUrl, { updateHistory: false })
      }
    }

    syncAndLoad()
  }, [isSignedIn, user?.id])

  // Load the queue when the admin page opens, and again on each visit rather
  // than once: what is stuck or awaiting review changes while you are away,
  // and a stale queue is worse than none -- it says "nothing to do" when
  // there is.
  useEffect(() => {
    if (activePage !== 'admin' || !isAdmin) {
      return undefined
    }

    let cancelled = false
    const run = async () => {
      if (!cancelled) {
        await loadModeration()
      }
    }
    run()

    // Leaving the page mid-fetch should not write into state that no longer
    // matters, and would otherwise resurrect a stale queue on the next visit.
    return () => {
      cancelled = true
    }
  }, [activePage, isAdmin, loadModeration])

  if (!isLoaded) {
    return (
      <main className={`${SCREEN} text-ink`}>
        <p>Loading authentication…</p>
      </main>
    )
  }

  if (!isSignedIn) {
    return (
      <main className={`${SCREEN} app-canvas`}>
        <section className="grid w-[min(1040px,100%)] grid-cols-2 overflow-hidden rounded-card border border-ink/10 bg-white/80 shadow-card backdrop-blur-lg max-[860px]:grid-cols-1">
          <div className="grid content-center gap-4 bg-[linear-gradient(145deg,rgba(15,23,42,0.94),rgba(30,64,175,0.88))] p-8 text-ink max-[640px]:p-6 [&>h1]:font-heading [&>h1]:text-[clamp(2.2rem,4vw,4.4rem)] [&>h1]:leading-none [&>h1]:tracking-[-0.04em] [&>h1]:text-white [&>p]:max-w-[34rem] [&>p]:text-white/85">
            <span className={EYEBROW}>CaughtOnDash</span>
            <h1>Sign in to continue</h1>
            <p>
              Use your Clerk account to get into the dashboard and continue
              where you left off.
            </p>
          </div>

          <div className="grid place-items-center bg-white/90 p-8 max-[640px]:p-6 [&_.cl-rootBox]:w-full [&_.cl-rootBox]:max-w-[420px] [&_.cl-card]:w-full [&_.cl-card]:max-w-[420px]" aria-label="Sign in form">
            <SignIn routing="virtual" />
          </div>
        </section>
      </main>
    )
  }

  const renderPostCard = (post) => (
    <article key={post.id} className={`${CARD} overflow-hidden p-5 max-[640px]:p-5`}>
      <div className="flex items-start justify-between gap-2 pb-0.5 max-[640px]:flex-col max-[640px]:gap-3">
        <div className="grid gap-0.5">
          <span className={AUTHOR_NAME}>{getDisplayName(post)}</span>
          <span className={AUTHOR_HANDLE}>@{getHandle(post)}</span>
        </div>
        <span className="text-muted">{formatTimestamp(post.created_at, now)}</span>
      </div>

      <h2 className="mt-2 text-[clamp(1.15rem,1.6vw,1.5rem)] font-bold leading-tight text-ink"><button type="button" className={TITLE_LINK} onClick={() => openDetail(post.id)}>{post.title}</button></h2>

      {renderTagPills(post.id, post.tags || [])}
      {renderAnalysisStatus(post)}

      {post.playback_url ? (
        <video
          className={VIDEO}
          controls
          playsInline
          preload="metadata"
          poster={post.thumbnail_url || undefined}
          onPlay={() => markVideoViewed(post.id)}
        >
          <source src={post.playback_url} type="video/mp4" />
          Your browser does not support the video tag.
        </video>
      ) : (
        <div className={VIDEO_PLACEHOLDER}>
          Video not available yet.
        </div>
      )}

      {/* Below the video, not above it. These describe the clip, so putting
          four blocks between the title and the thing they describe pushed the
          actual content off the first screen. */}
      {renderDashcamBadge(post)}
      {renderAiSummary(post)}

      <div className={ACTION_ROW}>
        <button
          type="button"
          className={post.liked ? `${GHOST_BTN} ${GHOST_BTN_ACTIVE}` : GHOST_BTN}
          onClick={() => toggleLike(post.id)}
          disabled={likeLoadingByPostId[post.id]}
          aria-pressed={Boolean(post.liked)}
        >
          {post.liked ? 'Unlike' : 'Like'} · {post.likes_count || 0}
        </button>
        <button
          type="button"
          className={GHOST_BTN}
          onClick={() => openDetail(post.id)}
        >
          Comment · {post.comments_count || 0}
        </button>
        <button type="button" className={GHOST_BTN} onClick={() => shareVideo(post)}>
          {shareStatusByPostId[post.id] === 'shared' ? 'Copied' : 'Share'}
        </button>
        {canRequestAnalysis(post) ? (
          <button
            type="button"
            className={GHOST_BTN}
            onClick={() => requestAnalysis(post.id)}
            disabled={analysisRequestLoadingByPostId[post.id]}
          >
            {analysisRequestLoadingByPostId[post.id] ? 'Queueing...' : 'Re-analyze'}
          </button>
        ) : null}
        {canReview(post) ? (
          <>
            <button
              type="button"
              className={GHOST_BTN}
              onClick={() => decideApproval(post.id, true)}
              disabled={analysisRequestLoadingByPostId[post.id]}
            >
              {analysisRequestLoadingByPostId[post.id] ? 'Working...' : 'Start analysis'}
            </button>
            <button
              type="button"
              className={GHOST_BTN}
              onClick={() => decideApproval(post.id, false)}
              disabled={analysisRequestLoadingByPostId[post.id]}
            >
              Skip
            </button>
          </>
        ) : null}
      </div>

      {analysisRequestErrorByPostId[post.id] ? (
        <p className={ANALYSIS_ERROR}>{analysisRequestErrorByPostId[post.id]}</p>
      ) : null}
    </article>
  )

  const renderCommentNode = (comment, videoId, depth = 0, showAdminActions = false) => {
    const handle = getHandle(comment)
    const isReply = depth > 0
    // The admin list is the only place showAdminActions is set, and it is
    // also the only place the stacked styling applies, so it selects both.
    const style = showAdminActions ? COMMENT_STYLES.admin : COMMENT_STYLES.detail

    return (
      <article
        key={comment.id}
        className={[
          style.card,
          isReply ? 'ml-[18px] border-l-2 border-l-ink/10 pl-3.5 max-[640px]:ml-3 max-[640px]:pl-2.5' : '',
        ].join(' ')}
      >
        <div className={style.head}>
          <div className={style.authorBlock}>
            <span className={style.name}>{getDisplayName(comment)}</span>
            <span className={style.handle}>@{handle}</span>
          </div>
          <span className="text-[0.82rem] text-muted">{formatTimestamp(comment.created_at, now)}</span>
        </div>

        <p className="mt-2 leading-[1.55] text-body">{comment.text}</p>

        <div className="mt-2 flex flex-wrap gap-2">
          <button
            type="button"
            className={comment.liked ? `${GHOST_BTN} ${GHOST_BTN_ACTIVE}` : GHOST_BTN}
            onClick={() => toggleCommentLike(videoId, comment.id)}
            disabled={commentLikeLoadingByCommentId[comment.id]}
            aria-pressed={Boolean(comment.liked)}
          >
            {comment.liked ? 'Unlike' : 'Like'} · {comment.likes_count || 0}
          </button>

          {!isReply ? (
            <button
              type="button"
              className={GHOST_BTN}
              onClick={() => openReplyComposer(comment.id, handle)}
            >
              Reply
            </button>
          ) : null}

          {showAdminActions && isAdmin ? (
            <button type="button" className={DANGER_BTN} onClick={() => deleteAdminComment(videoId, comment.id)}>
              Delete
            </button>
          ) : null}
        </div>

        {!isReply && replyComposerOpenByCommentId[comment.id] ? (
          <form className={`${COMMENT_FORM} mt-2`} onSubmit={(event) => handleReplySubmit(videoId, comment, event)}>
            <textarea
              className={COMMENT_INPUT}
              value={replyDraftsByCommentId[comment.id] || ''}
              onChange={(event) =>
                setReplyDraftsByCommentId((current) => ({
                  ...current,
                  [comment.id]: event.target.value,
                }))
              }
              rows="2"
              placeholder={`Reply to @${handle}`}
            />
            <div className="mt-0 flex flex-wrap gap-2">
              <button type="submit" className={`${PRIMARY_BTN} mt-0 justify-self-start`} disabled={replyLoadingByCommentId[comment.id]}>
                {replyLoadingByCommentId[comment.id] ? 'Posting...' : 'Reply'}
              </button>
              <button type="button" className={SECONDARY_BTN} onClick={() => closeReplyComposer(comment.id)}>
                Cancel
              </button>
            </div>
          </form>
        ) : null}

        {!isReply && Array.isArray(comment.replies) && comment.replies.length > 0 ? (
          <div className="mt-3 grid gap-2">
            {comment.replies.map((reply) => renderCommentNode(reply, videoId, depth + 1, showAdminActions))}
          </div>
        ) : null}
      </article>
    )
  }

const formatDuration = (seconds) => {
  const total = Number(seconds) || 0
  if (total <= 0) {
    return '--'
  }
  const minutes = Math.floor(total / 60)
  return `${minutes}:${String(total % 60).padStart(2, '0')}`
}

// What the most recent attempt concluded. Mirrors the desktop worker's
// HistoryDisplay so a video reads the same in both places.
const describeLastResult = (video) => {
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
const STATE_ACCENT = {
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
const STATE_SORT_ORDER = ['running', 'queued', 'not_started', 'failed', 'done', 'skipped']

const ALL_VIDEO_COLUMNS = [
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
const MODERATION_ACCENT = {
  awaiting_review: 'bg-[#eef1f5] text-muted',
  failed: 'bg-bad-soft text-[#9b2c2c]',
  stuck: 'bg-[#fdf0e3] text-[#8a4b12]',
}

  const MODERATION_GROUPS = [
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

  // Nav buttons: one class string rather than four copies that drift apart.
  const navButtonClass = (page) =>
    [
      'whitespace-nowrap rounded-full border px-4 py-2 cursor-pointer transition-transform duration-150',
      'hover:-translate-y-px',
      activePage === page
        ? 'border-transparent bg-gradient-to-br from-ink to-brand text-white'
        : 'border-ink/15 bg-white/65 text-ink',
    ].join(' ')

  const renderModerationRow = (entry, groupKey) => (
    <li key={entry.video_id} className="flex flex-wrap items-center justify-between gap-4 rounded-panel border border-[#eef1f5] bg-[#fafbfc] px-3 py-2">
      <div className="flex min-w-0 flex-col gap-0.5">
        <span className="font-semibold text-ink">{entry.title || 'Untitled'}</span>
        <span className="text-[0.83rem] text-muted">
          {entry.duration_display || entry.duration_seconds ? `${entry.duration_display || `${entry.duration_seconds}s`} · ` : ''}
          {entry.attempt_number > 1
            ? `attempt ${entry.attempt_number}`
            : 'first attempt'}
          {entry.previous_attempts > 0 ? ` · ${entry.previous_attempts} before` : ''}
        </span>
        {entry.last_result ? (
          <span className="text-[0.83rem] text-muted">{entry.last_result}</span>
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
              disabled={analysisRequestLoadingByPostId[entry.video_id]}
              onClick={async () => {
                await decideApproval(entry.video_id, true)
                await loadModeration()
              }}
            >
              Start
            </button>
            <button
              type="button"
              className={GHOST_BTN}
              disabled={analysisRequestLoadingByPostId[entry.video_id]}
              onClick={async () => {
                await decideApproval(entry.video_id, false)
                await loadModeration()
              }}
            >
              Skip
            </button>
          </>
        ) : (
          <button
            type="button"
            className={GHOST_BTN}
            disabled={analysisRequestLoadingByPostId[entry.video_id]}
            onClick={() => retryAnalysis(entry.video_id)}
          >
            Retry
          </button>
        )}
      </div>
    </li>
  )

  // What is waiting on a moderator, above the full post list.
  //
  // Grouped rather than merged into one list because each group needs a
  // different action: awaiting review needs a judgement, failed and stuck
  // need a retry. A single "needs attention" list would hide that.
  const renderModerationPanel = () => {
    if (moderationError) {
      return (
        <div className="mb-6 rounded-panel border border-line bg-surface px-5 py-[18px]">
          <p className="m-0 text-[0.9rem] text-[#9b2c2c]">{moderationError}</p>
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

  const renderAllVideosPanel = () => {
    if (allVideosError) {
      return (
        <div className="mb-6 rounded-panel border border-line bg-surface px-5 py-[18px]">
          <p className="m-0 text-[0.9rem] text-[#9b2c2c]">{allVideosError}</p>
        </div>
      )
    }

    const items = allVideos?.items || []
    const { key: sortKey, direction } = allVideosSort
    const column = ALL_VIDEO_COLUMNS.find((c) => c.key === sortKey)

    // Sort a copy: `items` is state, and sorting in place would mutate it.
    const sorted = [...items].sort((a, b) => {
      const read = column?.sortValue || (() => '')
      const left = read(a)
      const right = read(b)
      if (left === right) {
        // Stable tiebreak so equal values do not shuffle between renders.
        return (a.video_id || '').localeCompare(b.video_id || '')
      }
      const order = left > right ? 1 : -1
      return direction === 'asc' ? order : -order
    })

    return (
      <div className="mb-6 rounded-panel border border-line bg-surface px-5 py-[18px]">
        <h3 className="m-0 mb-1 flex items-center gap-2 text-[1.05rem]">
          All videos
          {allVideos ? (
            <span className="rounded-full bg-[#eef1f5] px-2.5 py-px text-[0.8rem] text-muted">{allVideos.total}</span>
          ) : null}
        </h3>
        <p className="mt-1 mb-2.5 text-[0.85rem] text-muted">
          Every video and where it stands. Click a column to sort.
        </p>

        {allVideos?.truncated ? (
          <p className="mt-1 mb-2.5 text-[0.85rem] text-[#8a4b12]">
            Showing the first {allVideos.count} of {allVideos.total}. This table loads everything at
            once and has outgrown that.
          </p>
        ) : null}

        {allVideosLoading && !allVideos ? (
          <p className="text-[0.85rem] text-muted">Loading...</p>
        ) : sorted.length === 0 ? (
          <p className="text-[0.85rem] text-muted">No videos yet.</p>
        ) : (
          // The table can outgrow narrow screens, so it scrolls inside its own
          // box rather than pushing the page sideways.
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-[0.85rem]">
              <thead>
                <tr className="border-b border-line text-left">
                  {ALL_VIDEO_COLUMNS.map((col) => {
                    const isSorted = col.key === sortKey
                    const sortable = col.sortable !== false
                    return (
                      <th
                        key={col.key}
                        scope="col"
                        aria-sort={isSorted ? (direction === 'asc' ? 'ascending' : 'descending') : 'none'}
                        className={`whitespace-nowrap py-2 pr-4 font-semibold ${col.numeric ? 'text-right' : ''}`}
                      >
                        {sortable ? (
                          <button
                            type="button"
                            onClick={() => toggleAllVideosSort(col.key)}
                            className="inline-flex items-center gap-1 font-semibold hover:text-brand"
                          >
                            {col.label}
                            <span aria-hidden="true" className={isSorted ? '' : 'opacity-25'}>
                              {isSorted && direction === 'asc' ? '↑' : '↓'}
                            </span>
                          </button>
                        ) : (
                          col.label
                        )}
                      </th>
                    )
                  })}
                </tr>
              </thead>
              <tbody>
                {sorted.map((video) => (
                  <tr key={video.video_id} className="border-b border-[#eef1f5] last:border-b-0">
                    <td className="max-w-[22ch] truncate py-2 pr-4" title={video.title}>
                      {video.title || 'Untitled'}
                    </td>
                    <td className="py-2 pr-4">
                      <span className={`whitespace-nowrap rounded-full px-2 py-px text-[0.78rem] ${STATE_ACCENT[video.state] || STATE_ACCENT.not_started}`}>
                        {video.state_label}
                        {video.state === 'running' && video.analysis_progress
                          ? ` ${video.analysis_progress}%`
                          : ''}
                      </span>
                    </td>
                    <td className="whitespace-nowrap py-2 pr-4 text-muted">
                      {video.analyzer_version || '--'}
                    </td>
                    <td className="py-2 pr-4 text-right text-muted">{video.attempt_number || 0}</td>
                    <td className="whitespace-nowrap py-2 pr-4 text-right text-muted">
                      {formatDuration(video.duration_seconds)}
                    </td>
                    <td className="whitespace-nowrap py-2 pr-4 text-muted">
                      {formatTimestamp(video.created_at, now)}
                    </td>
                    <td className="max-w-[34ch] truncate py-2 text-muted" title={describeLastResult(video)}>
                      {describeLastResult(video)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    )
  }

  const renderAdminPage = () => (
    <section className={PAGE_CONTENT}>
      <div className={PAGE_HEADING}>
        <h2>Admin</h2>
        <p>Admin-only moderation tools for posts, comments, and replies.</p>
      </div>

      {renderModerationPanel()}

      {renderAllVideosPanel()}

      {posts.length === 0 ? (
        <div className={`${CARD} p-6 ${CARD_COPY}`}>
          <p className={EYEBROW}>Nothing to moderate</p>
          <h3>No posts available</h3>
          <p>When content appears, it will show here with delete controls.</p>
        </div>
      ) : (
        <div className="grid gap-4">
          {posts.map((post) => (
            <article key={post.id} className={`${CARD} grid gap-3 overflow-hidden p-5 max-[640px]:p-5`}>
              <div className="flex items-start justify-between gap-2 pb-0.5 max-[640px]:flex-col max-[640px]:gap-3">
                <div className="grid gap-0.5">
                  <span className={AUTHOR_NAME}>{getDisplayName(post)}</span>
                  <span className={AUTHOR_HANDLE}>@{getHandle(post)}</span>
                </div>
                <span className="text-muted">{formatTimestamp(post.created_at, now)}</span>
              </div>

              <h2 className="mt-2 text-[clamp(1.15rem,1.6vw,1.5rem)] font-bold leading-tight text-ink"><button type="button" className={TITLE_LINK} onClick={() => openDetail(post.id)}>{post.title}</button></h2>

              {renderTagPills(post.id, adminTagEditsByPostId[post.id] || post.tags || [], { editable: true })}

              {tagsExpandedByPostId[post.id] ? renderTagEditor(post.id, post.tags || []) : null}

              {renderAnalysisStatus(post)}

              <div className={VIDEO_META}>
                <span>{post.duration_seconds ? `${post.duration_seconds}s` : 'Duration unavailable'}</span>
                <span>{post.views || 0} views</span>
                <span>{post.likes_count || 0} likes</span>
                <span>{post.comments_count || 0} comments</span>
              </div>

              <div className={`${ACTION_ROW} mt-0`}>
                <button type="button" className={DANGER_BTN} onClick={() => deleteAdminVideo(post.id)}>
                  Delete post
                </button>
              </div>

              <div className={`${COMMENTS_PANEL} mt-0 rounded-panel p-4 max-[640px]:p-3`}>
                {loadingCommentsByPostId[post.id] ? (
                  <p className={COMMENTS_EMPTY}>Loading comments...</p>
                ) : null}

                {!loadingCommentsByPostId[post.id] && (commentsByPostId[post.id] || []).length === 0 ? (
                  <p className={COMMENTS_EMPTY}>No comments yet.</p>
                ) : null}

                <div className="grid gap-2">
                  {(commentsByPostId[post.id] || []).map((comment) => renderCommentNode(comment, post.id, 0, true))}
                </div>
              </div>
            </article>
          ))}
        </div>
      )}
    </section>
  )

  const handleSearchSubmit = async (event) => {
    event.preventDefault()
    await loadSearchResults(searchQuery)
  }

  const renderSearchPage = () => (
    <section className={`${PAGE_CONTENT} gap-5`}>
      <div className={PAGE_HEADING}>
        <h2>Search</h2>
        <p>Find clips by title, description, or tags.</p>
      </div>

      <form className="grid gap-4 rounded-card border border-ink/10 bg-white/85 p-5 shadow-card" onSubmit={handleSearchSubmit}>
        <label className="grid gap-2 font-semibold text-ink [&>span]:text-[0.94rem]">
          <span>Search videos</span>
          <div className="flex flex-wrap gap-2">
            <input
              type="text"
              className="min-w-0 flex-[1_1_280px] rounded-control border border-ink/15 bg-white/95 px-4 py-3 font-normal text-ink"
              value={searchQuery}
              onChange={(event) => setSearchQuery(event.target.value)}
              placeholder="freeway merge, near miss, brake check..."
            />
            <button type="submit" className={`${PRIMARY_BTN} mt-0`} disabled={searchLoading}>
              {searchLoading ? 'Searching...' : 'Search'}
            </button>
          </div>
        </label>

        <div className="flex flex-wrap gap-2">
          <button type="button" className={`${SECONDARY_BTN} mt-0`} onClick={() => loadSearchResults(searchQuery)} disabled={searchLoading}>
            Refresh results
          </button>
          <button
            type="button"
            className={GHOST_BTN}
            onClick={() => {
              setSearchQuery('')
              setSearchResults([])
              setSearchError('')
              setSearchHasSearched(false)
            }}
          >
            Clear
          </button>
        </div>
      </form>

      {searchError ? <p className={FORM_MESSAGE_ERROR}>{searchError}</p> : null}

      {searchHasSearched && !searchLoading && !searchError ? (
        <div className="flex flex-wrap items-center gap-2 text-[0.94rem] text-muted">
          <span>{searchResults.length} result{searchResults.length === 1 ? '' : 's'}</span>
          {searchQuery.trim() ? <span>for “{searchQuery.trim()}”</span> : null}
        </div>
      ) : null}

      {!searchHasSearched && !searchLoading ? (
        <div className={`${CARD} mt-0.5 p-6 ${CARD_COPY}`}>
          <p className={EYEBROW}>Start here</p>
          <h3>Search the video catalog</h3>
          <p>
            Try a title, a common driving phrase, or a tag to find matching clips.
          </p>
        </div>
      ) : null}

      {searchLoading ? <p className={COMMENTS_EMPTY}>Searching…</p> : null}

      {searchHasSearched && !searchLoading && searchResults.length === 0 && !searchError ? (
        <div className={`${CARD} mt-0.5 p-6 ${CARD_COPY}`}>
          <p className={EYEBROW}>No matches</p>
          <h3>Nothing matched your search</h3>
          <p>Try fewer words or search by a tag name instead.</p>
        </div>
      ) : null}

      {searchResults.length > 0 ? <div className="grid gap-4">{searchResults.map(renderPostCard)}</div> : null}
    </section>
  )

  const handleUploadSubmit = async (event) => {
    event.preventDefault()
    setUploadError('')
    setUploadSuccess('')

    if (!uploadFile) {
      setUploadError('Choose a video file first.')
      return
    }

    // Before the record is created, so a refused file leaves no empty video.
    if (uploadFile.size > MAX_UPLOAD_BYTES) {
      setUploadError(oversizedFileMessage(uploadFile))
      return
    }

    if (!user?.id) {
      setUploadError('Missing Clerk user id.')
      return
    }

    setUploading(true)
    try {
      const { durationSeconds, poster } = await readVideoPreview(uploadFile)

      const bootstrapResponse = await authFetch(`${API_BASE}/api/videos/upload-url/`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          ...identityPayload,
          title: uploadTitle || uploadFile.name,
          description: uploadDescription,
          visibility: uploadVisibility,
          original_filename: uploadFile.name,
          duration_seconds: durationSeconds,
          tags: uploadTags,
        }),
      })

      if (!bootstrapResponse.ok) {
        throw new Error('Could not create upload record.')
      }

      const bootstrapData = await bootstrapResponse.json()
      const video = bootstrapData.video

      const formData = new FormData()
      formData.append('video_id', video.id)
      formData.append('file', uploadFile)
      if (poster) {
        // Sent with the video rather than as a second request: one round trip,
        // and the thumbnail lands at the same moment the video becomes ready.
        formData.append('thumbnail', poster, 'poster.jpg')
      }

      try {
        const uploadResponse = await authFetch(`${API_BASE}/api/videos/upload/`, {
          method: 'POST',
          body: formData,
        })

        if (!uploadResponse.ok) {
          const failure = await uploadResponse.json().catch(() => ({}))
          // A proxy's 413 page is not JSON, so the status alone names the cause.
          const fallback = uploadResponse.status === 413 ? tooLargeMessage(MAX_UPLOAD_BYTES) : 'Upload failed.'
          throw new Error(failure.detail || fallback)
        }
      } catch (err) {
        // The record has no file, so remove it. Best effort and not awaited:
        // the upload error must show even if this request fails or hangs.
        authFetch(`${API_BASE}/api/videos/${video.id}/manage/`, { method: 'DELETE' }).catch(() => {})
        throw err
      }

      setUploadSuccess('Video uploaded successfully.')
      setUploadTitle('')
      setUploadDescription('')
      setUploadVisibility('public')
      setUploadFile(null)
      setUploadTags([])
      setUploadTagDraft('')
      await loadFeed()
      setActivePage('feed')
    } catch (err) {
      setUploadError(err.message || 'Upload failed.')
    } finally {
      setUploading(false)
    }
  }

  const renderFeedPage = () => (
    <section className={PAGE_CONTENT}>
      <div className={PAGE_HEADING}>
        <h2>Feed</h2>
        <p>Latest dashcam uploads and incidents from the community.</p>
      </div>

      {posts.length === 0 && feedStatus === 'loading' ? (
        <div className={`${CARD} p-6 ${CARD_COPY}`}>
          <p className={EYEBROW}>Loading</p>
          <h3>Loading the feed…</h3>
        </div>
      ) : posts.length === 0 && feedStatus === 'error' ? (
        <div className={`${CARD} p-6 ${CARD_COPY}`}>
          <p className={EYEBROW}>Something went wrong</p>
          <h3>Couldn’t load the feed</h3>
          <p>The server didn’t respond. This is usually temporary.</p>
          <button type="button" className={PRIMARY_BTN} onClick={() => loadFeed()}>
            Try again
          </button>
        </div>
      ) : posts.length === 0 && feedStatus === 'unavailable' ? (
        <div className={`${CARD} p-6 ${CARD_COPY}`}>
          <p className={EYEBROW}>Reconnecting</p>
          <h3>Service unavailable, retrying</h3>
          <p>We'll reconnect automatically.</p>
          <button type="button" className={PRIMARY_BTN} onClick={() => loadFeed()}>
            Try again
          </button>
        </div>
      ) : posts.length === 0 ? (
        <div className={`${CARD} p-6 ${CARD_COPY}`}>
          <p className={EYEBROW}>No posts yet</p>
          <h3>Your feed is empty</h3>
          <p>
            New dashcam videos will appear here once users start posting.
            Use the Post Video page to add the first upload.
          </p>
          <button
            type="button"
            className={PRIMARY_BTN}
            onClick={() => setActivePage('post-video')}
          >
            Go to Post Video
          </button>
        </div>
      ) : (
        <>
          {feedStatus === 'unavailable' ? (
            <p role="status" className={FORM_MESSAGE_ERROR}>Service unavailable, retrying</p>
          ) : null}
          <div className="grid gap-4">{posts.map(renderPostCard)}</div>
          {feedNextCursor ? (
            <div className="grid w-full gap-2">
              {feedLoadMoreError ? (
                <p role="alert" className={FORM_MESSAGE_ERROR}>{feedLoadMoreError}</p>
              ) : null}
              <button
                type="button"
                className={`${SECONDARY_BTN} w-full`}
                disabled={feedLoadingMore}
                onClick={() => loadMoreFeed()}
              >
                {feedLoadingMore ? 'Loading…' : 'Load more'}
              </button>
            </div>
          ) : null}
        </>
      )}
    </section>
  )

  const renderDetailPage = () => {
    const video = currentVideo
    if (detailLoading) {
      return (
        <section className={PAGE_CONTENT}>
          <div className={PAGE_HEADING}>
            <h2>Loading…</h2>
          </div>
          <p>Loading video details…</p>
        </section>
      )
    }

    if (!video) {
      return (
        <section className={PAGE_CONTENT}>
          <div className={PAGE_HEADING}>
            <h2>Video not found</h2>
          </div>
          <p>The requested video could not be loaded.</p>
          <div className={FORM_ACTIONS}>
            <button type="button" className={SECONDARY_BTN} onClick={() => setActivePage('feed')}>
              Back to Feed
            </button>
          </div>
        </section>
      )
    }

    return (
      <section className={`${PAGE_CONTENT} video-detail-page mx-auto mt-6 max-w-[900px] px-4 max-[640px]:px-3`}>
        <div className={PAGE_HEADING}>
          <div className="grid gap-0.5 mb-2">
            <span className={AUTHOR_NAME}>{getDisplayName(video)}</span>
            <span className={AUTHOR_HANDLE}>@{getHandle(video)}</span>
          </div>
          <h2>{video.title}</h2>
        </div>

        {renderTagPills(video.id, video.tags || [])}

        {renderAnalysisStatus(video)}

        {video.playback_url ? (
          <video className="detail-video w-full max-h-[560px] rounded-card bg-black shadow-card max-[640px]:max-h-[360px]" controls preload="metadata">
            <source src={video.playback_url} type="video/mp4" />
            Your browser does not support the video tag.
          </video>
        ) : (
          <div className={VIDEO_PLACEHOLDER}>Video not available yet.</div>
        )}

        {renderDashcamBadge(video)}
        {renderAiSummary(video)}
        {renderDetectionTimeline(video, seekDetailVideo)}

        <p className="mt-4 text-[1.02rem] leading-[1.65] text-body">{video.description}</p>

        <div className={`${VIDEO_META} mt-4`}>
          <span>{video.duration_seconds ? `${video.duration_seconds}s` : 'Duration unavailable'}</span>
          <span>{video.views} views</span>
          <span>{video.likes_count || 0} likes</span>
          <span>{video.comments_count || 0} comments</span>
          <span>{video.shares_count || 0} shares</span>
        </div>

        <div className={ACTION_ROW}>
          <button type="button" className={SECONDARY_BTN} onClick={closeDetail}>
            Back to Feed
          </button>
          {canOpenIncident(video) ? (
            <button type="button" className={GHOST_BTN} onClick={() => setActivePage('incident')}>
              Incident report
            </button>
          ) : null}
          {canRequestAnalysis(video) ? (
            <button
              type="button"
              className={GHOST_BTN}
              onClick={() => requestAnalysis(video.id)}
              disabled={analysisRequestLoadingByPostId[video.id]}
            >
              {analysisRequestLoadingByPostId[video.id] ? 'Queueing...' : 'Re-analyze'}
            </button>
          ) : null}
          {canReview(video) ? (
            <>
              <button
                type="button"
                className={GHOST_BTN}
                onClick={() => decideApproval(video.id, true)}
                disabled={analysisRequestLoadingByPostId[video.id]}
              >
                {analysisRequestLoadingByPostId[video.id] ? 'Working...' : 'Start analysis'}
              </button>
              <button
                type="button"
                className={GHOST_BTN}
                onClick={() => decideApproval(video.id, false)}
                disabled={analysisRequestLoadingByPostId[video.id]}
              >
                Skip
              </button>
            </>
          ) : null}
        </div>

        {analysisRequestErrorByPostId[video.id] ? (
          <p className={ANALYSIS_ERROR}>{analysisRequestErrorByPostId[video.id]}</p>
        ) : null}

        <div className={`${COMMENTS_PANEL} mt-3 rounded-card p-4 max-h-[min(58vh,560px)] overflow-auto bg-white/85 shadow-[0_10px_28px_rgba(15,23,42,0.08)] backdrop-blur-md max-[640px]:max-h-[52vh] max-[640px]:rounded-card max-[640px]:p-3`}>
          {loadingCommentsByPostId[video.id] ? (
            <p className={`${COMMENTS_EMPTY} py-3 text-muted`}>Loading comments...</p>
          ) : null}

          {!loadingCommentsByPostId[video.id] && (commentsByPostId[video.id] || []).length === 0 ? (
            <p className={`${COMMENTS_EMPTY} py-3 text-muted`}>No comments yet. Be the first to reply.</p>
          ) : null}

          <div className="grid gap-2">
            {(commentsByPostId[video.id] || []).map((comment) => renderCommentNode(comment, video.id))}
          </div>

          <form className={COMMENT_FORM} onSubmit={(event) => handleCommentSubmit(video.id, event)}>
            <textarea
              className={COMMENT_INPUT}
              value={commentDraftsByPostId[video.id] || ''}
              onChange={(event) =>
                setCommentDraftsByPostId((current) => ({
                  ...current,
                  [video.id]: event.target.value,
                }))
              }
              rows="3"
              placeholder="Add a comment..."
            />
            <button type="submit" className={PRIMARY_BTN} disabled={commentLoadingByPostId[video.id]}>
              {commentLoadingByPostId[video.id] ? 'Posting...' : 'Post comment'}
            </button>
          </form>
        </div>
      </section>
    )
  }

  const renderPostVideoPage = () => (
    <section className={PAGE_CONTENT}>
      <div className={PAGE_HEADING}>
        <h2>Post Video</h2>
        <p>Upload a dashcam clip and add details for the feed.</p>
      </div>

      <form className={`${CARD} grid gap-4 p-6 ${UPLOAD_FIELDS}`} onSubmit={handleUploadSubmit}>
        <label>
          <span>Title</span>
          <input
            type="text"
            value={uploadTitle}
            onChange={(event) => setUploadTitle(event.target.value)}
            placeholder="Late-night freeway clip"
          />
        </label>

        <label>
          <span>Description</span>
          <textarea
            value={uploadDescription}
            onChange={(event) => setUploadDescription(event.target.value)}
            placeholder="Tell people what happened..."
            rows="4"
          />
        </label>

        {/* Every upload used to be public, with no way to say otherwise --
            including footage showing another driver's plate and your own GPS
            burned into every frame. */}
        <fieldset className="grid gap-2">
          <legend className="mb-1 font-semibold text-ink">Who can see it</legend>
          {VISIBILITY_OPTIONS.map(([value, label, note]) => (
            <label key={value} className="flex cursor-pointer items-start gap-3 rounded-control border border-ink/10 bg-white/70 px-4 py-3">
              <input
                type="radio"
                name="visibility"
                value={value}
                checked={uploadVisibility === value}
                onChange={() => setUploadVisibility(value)}
                className="mt-1"
              />
              <span className="grid gap-0.5">
                <span className="font-semibold text-ink">{label}</span>
                <span className="text-[0.86rem] font-normal text-muted">{note}</span>
              </span>
            </label>
          ))}
        </fieldset>

          <div className="mt-2 grid gap-2">
            <span className={TAG_FIELD_LABEL}>Tags</span>
            <div className={TAG_ROW}>
              <input
                type="text"
                className={TAG_INPUT}
                value={uploadTagDraft}
                onChange={(event) => updateUploadTagDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter') {
                    event.preventDefault()
                    addUploadTag()
                  }
                }}
                placeholder="Add a tag and press Enter"
              />
              <button type="button" className={SECONDARY_BTN} onClick={addUploadTag}>
                Add
              </button>
            </div>

            {uploadTags.length > 0 ? (
              <div className={CHIP_LIST}>
                {uploadTags.map((tag, index) => (
                  <span key={`${tag.text}-${index}`} className={`${TAG_PILL} ${getTagColorClass(tag.source)}`}>
                    {tag.text}
                    <button type="button" className="cursor-pointer border-none bg-transparent p-0 text-base leading-none text-inherit" onClick={() => removeUploadTag(index)}>
                      ×
                    </button>
                  </span>
                ))}
              </div>
            ) : null}
          </div>

        <label>
          <span>Video file</span>
          <input
            type="file"
            accept="video/*"
            onChange={(event) => {
              const file = event.target.files?.[0] || null
              setUploadFile(file)
              setUploadError(file && file.size > MAX_UPLOAD_BYTES ? oversizedFileMessage(file) : '')
            }}
          />
          <span className="font-normal text-muted">Up to {Math.floor(MAX_UPLOAD_BYTES / 1048576)} MB.</span>
        </label>

        {uploadError ? <p className={FORM_MESSAGE_ERROR}>{uploadError}</p> : null}
        {uploadSuccess ? <p className={FORM_MESSAGE_SUCCESS}>{uploadSuccess}</p> : null}

        <div className={FORM_ACTIONS}>
          <button type="submit" className={PRIMARY_BTN} disabled={uploading}>
            {uploading ? 'Uploading...' : 'Upload'}
          </button>
          <button type="button" className={SECONDARY_BTN} onClick={() => setActivePage('feed')}>
            Back to Feed
          </button>
        </div>
      </form>
    </section>
  )

  return (
    <main className={`${SCREEN} app-canvas items-start`}>
      <header className="mb-[18px] flex w-[min(1040px,100%)] items-center justify-between rounded-panel max-[860px]:grid max-[860px]:justify-items-start max-[860px]:gap-4 border border-ink/10 bg-white/70 px-5 py-3.5 backdrop-blur-md">
        <div>
          <span className={EYEBROW}>CaughtOnDash</span>
          <h1 className="mt-1 font-heading text-[clamp(1.6rem,2.4vw,2.2rem)] tracking-[-0.03em] text-ink">
            Community
          </h1>
        </div>

        <nav className="inline-flex flex-wrap items-center gap-2 max-[860px]:order-3" aria-label="Main navigation">
          <button type="button" className={navButtonClass('feed')} onClick={() => setActivePage('feed')}>
            Feed
          </button>
          <button type="button" className={navButtonClass('search')} onClick={() => setActivePage('search')}>
            Search
          </button>
          <button type="button" className={navButtonClass('post-video')} onClick={() => setActivePage('post-video')}>
            Post Video
          </button>
          {isAdmin ? (
            <button type="button" className={navButtonClass('admin')} onClick={openAdminPanel}>
              Admin
            </button>
          ) : null}
        </nav>

        <div className="flex items-center gap-3">
          {import.meta.env.DEV && getDevAuthUserId() ? (
            <span
              data-testid="dev-auth-badge"
              className="max-w-[12rem] truncate rounded-full bg-ink/[0.06] px-2.5 py-1 text-[0.82rem] text-ink"
            >
              Dev user: {getDevAuthUserId()}
            </span>
          ) : (
            <UserButton afterSignOutUrl="/" />
          )}
          <span>{user?.firstName || user?.emailAddresses?.[0]?.emailAddress}</span>
        </div>
      </header>

      {activePage === 'feed'
        ? renderFeedPage()
        : activePage === 'search'
          ? renderSearchPage()
        : activePage === 'post-video'
          ? renderPostVideoPage()
          : activePage === 'admin'
            ? renderAdminPage()
            : activePage === 'incident' && currentVideo
              ? (
                <IncidentReport
                  videoId={currentVideo.id}
                  videoTitle={currentVideo.title}
                  apiBase={API_BASE}
                  authFetch={authFetch}
                  onBack={() => setActivePage('detail')}
                />
              )
              : renderDetailPage()}
    </main>
  )
}

export default App
