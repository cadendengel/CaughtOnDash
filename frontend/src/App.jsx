import { useCallback, useEffect, useEffectEvent, useRef, useState } from 'react'
import { SignIn, UserButton } from '@clerk/react'
import { API_BASE, useAuthFetch } from './api'
import { getDevAuthUserId, useAppUser } from './devAuth'
import { BlurReviewPage } from './blurring/BlurReviewPage'
import { WaitingForCheck } from './blurring/WaitingForCheck'
import IncidentReport from './IncidentReport'
import { FeedPage } from './feed/FeedPage'
import { PostCard } from './feed/PostCard'
import { SearchPage } from './search/SearchPage'
import { VideoDetailPage } from './detail/VideoDetailPage'
import { useAnalysisUpdates } from './useAnalysisUpdates'
import PostVideoPage from './upload/PostVideoPage'
import { useUploadForm } from './upload/useUploadForm'
import { isServiceUnavailable, retryDelayMs } from './serviceStatus'
import { AdminPage } from './admin/AdminPage'
import { useAdminPosts } from './admin/useAdminPosts'
import { useAdminQueues } from './admin/useAdminQueues'
import { useComments } from './comments/useComments'
import { canCheckBlurring, canMuteVoices, canOpenIncident, canOpenOriginal, canRequestAnalysis, canReview, canShareSounds } from './permissions'
import { EYEBROW, SCREEN } from './ui'

// Videos per feed page; Load more fetches the next page of the same size.
const FEED_PAGE_SIZE = 24
// Results per search page; Load more on the Search page fetches the next page.
const SEARCH_PAGE_SIZE = 20

// The total number of matches in a search response, or null when it is missing
// or not a number (older mocks and responses send none).
function readSearchCount(data) {
  const isCount = (value) => typeof value === 'number' && Number.isFinite(value)
  if (isCount(data?.count)) return data.count
  if (isCount(data?.payload?.count)) return data.payload.count
  return null
}

// Keyed on the signed-in user id, so a change of account without a page reload
// remounts the app and drops the previous account's feed, search results,
// admin flag and other per-user state.
function App() {
  const { user } = useAppUser()
  return <AppContent key={user?.id ?? 'signed-out'} />
}

function AppContent() {
  const { isLoaded, isSignedIn, user } = useAppUser()
  const userId = user?.id
  const [activePage, setActivePage] = useState('feed')
  // The "uploaded" notice shown on the Feed. It lives until the user leaves
  // the Feed: goToPage and openDetail clear it in the handlers (an effect in
  // FeedPage would erase it as soon as it mounts under StrictMode).
  const [feedNotice, setFeedNotice] = useState('')
  const [isAdmin, setIsAdmin] = useState(false)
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
  const [searchQuery, setSearchQuery] = useState('')
  // The text of the search the results belong to; the box can change after it.
  const [searchedQuery, setSearchedQuery] = useState('')
  const [searchResults, setSearchResults] = useState([])
  const [searchLoading, setSearchLoading] = useState(false)
  const [searchError, setSearchError] = useState('')
  const [searchHasSearched, setSearchHasSearched] = useState(false)
  // The server's total match count (null: unknown), the last page loaded and
  // whether Load more can fetch another page of the searched query.
  const [searchTotalCount, setSearchTotalCount] = useState(null)
  const [searchPage, setSearchPage] = useState(0)
  const [searchHasMore, setSearchHasMore] = useState(false)
  const [searchLoadingMore, setSearchLoadingMore] = useState(false)
  const [searchLoadMoreError, setSearchLoadMoreError] = useState('')
  const searchLoadMoreInFlightRef = useRef(false)
  const [likeLoadingByPostId, setLikeLoadingByPostId] = useState({})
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
  const searchRequestSeqRef = useRef(0)
  const mountedRef = useRef(false)
  const [currentVideo, setCurrentVideo] = useState(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailReturnPage, setDetailReturnPage] = useState('feed')
  const [shareStatusByPostId, setShareStatusByPostId] = useState({})
  const [analysisRequestLoadingByPostId, setAnalysisRequestLoadingByPostId] = useState({})
  const [analysisRequestErrorByPostId, setAnalysisRequestErrorByPostId] = useState({})
  const [originalErrorByPostId, setOriginalErrorByPostId] = useState({})
  const [shareSoundsLoadingByPostId, setShareSoundsLoadingByPostId] = useState({})
  const [shareSoundsErrorByPostId, setShareSoundsErrorByPostId] = useState({})
  const [voicesLoadingByPostId, setVoicesLoadingByPostId] = useState({})
  const [voicesErrorByPostId, setVoicesErrorByPostId] = useState({})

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
  // consistently (see api.js). Each response also refreshes the clock above.
  const authFetch = useAuthFetch(refreshNow)

  const {
    moderation,
    moderationError,
    setModerationError,
    allVideos,
    allVideosError,
    allVideosLoading,
    allVideosSort,
    loadModeration,
    loadAllVideos,
    toggleAllVideosSort,
  } = useAdminQueues({ authFetch, apiBase: API_BASE, active: activePage === 'admin' && isAdmin })

  // Live analysis updates (see useAnalysisUpdates.js): merge each update into
  // the feed, search results and the open video.
  const applyUpdate = (update) => {
    const merge = (item) =>
      item && item.id === update.video_id
        ? {
            ...item,
            approval_status: update.approval_status ?? item.approval_status,
            analysis_status: update.analysis_status ?? item.analysis_status,
            analysis_stage: update.analysis_stage ?? item.analysis_stage,
            analysis_progress: update.analysis_progress ?? item.analysis_progress,
            state: update.state ?? item.state,
            state_label: update.state_label ?? item.state_label,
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

  useAnalysisUpdates(API_BASE, applyUpdate)

  const clerkEmail = user?.primaryEmailAddress?.emailAddress || user?.emailAddresses?.[0]?.emailAddress || ''
  const clerkFullName = [user?.firstName, user?.lastName].filter(Boolean).join(' ').trim() || user?.fullName || ''
  const clerkDisplayName = clerkFullName || clerkEmail.split('@')[0] || 'Dash User'

  const identityPayload = {
    email: clerkEmail,
    display_name: clerkDisplayName,
    avatar_url: user?.imageUrl || '',
  }

  const comments = useComments({
    authFetch,
    apiBase: API_BASE,
    identityPayload,
    isAdmin,
    // An arrow, so it reads handleCommentsChanged (declared further down) at call time.
    onChanged: (videoId) => handleCommentsChanged(videoId),
  })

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

    let res
    try {
      res = await authFetch(`${API_BASE}/api/feed/?limit=${FEED_PAGE_SIZE}`)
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

  // Switches page; leaving the Feed drops its upload notice.
  const goToPage = (page) => {
    if (page !== 'feed') {
      setFeedNotice('')
    }
    setActivePage(page)
  }

  // Called here rather than in PostVideoPage so a draft survives switching pages.
  const uploadForm = useUploadForm({
    authFetch,
    apiBase: API_BASE,
    identityPayload,
    userId: user?.id,
    onUploaded: async () => {
      await loadFeed()
      setFeedNotice('Video uploaded successfully.')
      setActivePage('feed')
    },
  })

  // Both buttons that lead to Post Video: drop the last upload's success
  // message (the draft and any upload error stay), then show the page.
  const openPostVideo = () => {
    uploadForm.clearUploadSuccess()
    goToPage('post-video')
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
      const res = await authFetch(
        `${API_BASE}/api/feed/?limit=${FEED_PAGE_SIZE}&cursor=` + encodeURIComponent(cursor),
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

  // Forgets the count, the loaded page and any Load more in flight or failed;
  // a new search, Refresh results and Clear call it.
  const resetSearchPaging = () => {
    searchLoadMoreInFlightRef.current = false
    setSearchTotalCount(null)
    setSearchPage(0)
    setSearchHasMore(false)
    setSearchLoadingMore(false)
    setSearchLoadMoreError('')
  }

  const loadSearchResults = async (query) => {
    const normalizedQuery = String(query || '').trim()
    searchRequestSeqRef.current += 1
    const requestSeq = searchRequestSeqRef.current
    const isSuperseded = () => requestSeq !== searchRequestSeqRef.current

    setSearchError('')
    resetSearchPaging()
    setSearchHasSearched(true)
    setSearchedQuery(normalizedQuery)

    if (!normalizedQuery) {
      setSearchResults([])
      setSearchLoading(false)
      return []
    }

    setSearchLoading(true)
    try {
      const response = await authFetch(
        `${API_BASE}/api/videos/search/?q=${encodeURIComponent(normalizedQuery)}&limit=${SEARCH_PAGE_SIZE}&page=1`,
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
      if (isSuperseded()) return []
      const count = readSearchCount(data)
      setSearchResults(items)
      setSearchTotalCount(count)
      setSearchPage(1)
      setSearchHasMore(items.length > 0 && count !== null && SEARCH_PAGE_SIZE < count)
      return items
    } catch (err) {
      if (isSuperseded()) return []
      setSearchResults([])
      setSearchError(err.message || 'Search failed.')
      return []
    } finally {
      if (!isSuperseded()) setSearchLoading(false)
    }
  }

  // Appends the next page of the searched query (not the box text). It does
  // not bump searchRequestSeqRef: a new search, Refresh results or Clear bumps
  // it, and the late page is then dropped. A failure only shows an inline
  // message; a click retries the same page.
  const loadMoreSearchResults = async () => {
    if (!searchHasMore || searchLoadMoreInFlightRef.current) {
      return
    }
    searchLoadMoreInFlightRef.current = true
    const requestSeq = searchRequestSeqRef.current
    const isSuperseded = () => requestSeq !== searchRequestSeqRef.current
    const query = searchedQuery
    const nextPage = searchPage + 1
    const previousCount = searchTotalCount
    setSearchLoadingMore(true)
    setSearchLoadMoreError('')
    try {
      const res = await authFetch(
        `${API_BASE}/api/videos/search/?q=${encodeURIComponent(query)}&limit=${SEARCH_PAGE_SIZE}&page=${nextPage}`,
      )
      if (!res.ok) {
        throw new Error('Could not load more results.')
      }
      const data = await res.json()
      if (isSuperseded()) return
      const payload = data.payload || {}
      const items = payload.items || data.items || []
      setSearchResults((current) => {
        const seen = new Set(current.map((post) => post.id))
        return [...current, ...items.filter((post) => !seen.has(post.id))]
      })
      const count = readSearchCount(data) ?? previousCount
      setSearchTotalCount(count)
      setSearchPage(nextPage)
      setSearchHasMore(items.length > 0 && count !== null && nextPage * SEARCH_PAGE_SIZE < count)
    } catch {
      if (!isSuperseded()) setSearchLoadMoreError('Couldn’t load more results.')
    } finally {
      // A superseded call must not clear the state of a newer one; the reset
      // in loadSearchResults and Clear already cleared it.
      if (!isSuperseded()) {
        searchLoadMoreInFlightRef.current = false
        setSearchLoadingMore(false)
      }
    }
  }

  // Losing admin status also moves the user off the Admin page.
  const revokeAdmin = () => {
    setIsAdmin(false)
    setActivePage((current) => (current === 'admin' ? 'feed' : current))
  }

  // isCancelled: true once the caller no longer wants the answer applied.
  const loadCurrentUserSummary = async (isCancelled = () => false) => {
    if (!user?.id) {
      revokeAdmin()
      return
    }

    try {
      const res = await authFetch(`${API_BASE}/api/auth/me/`)
      if (isCancelled()) return

      if (!res.ok) {
        revokeAdmin()
        return
      }

      const data = await res.json()
      if (isCancelled()) return
      if (data.is_admin) {
        setIsAdmin(true)
      } else {
        revokeAdmin()
      }
    } catch {
      if (!isCancelled()) revokeAdmin()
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
    const { skipViewCount = false, isCancelled = () => false } = options
    if (!videoId) return
    if (!skipViewCount) {
      setDetailLoading(true)
      setCurrentVideo(null)
    }
    try {
      const headers = skipViewCount ? { 'X-Skip-View-Count': '1' } : {}
      const res = await authFetch(`${API_BASE}/api/videos/${videoId}/`, { headers })
      if (isCancelled() || !res.ok) return
      const data = await res.json()
      if (isCancelled()) return
      // Response envelope: payload.video
      const video = (data.payload && data.payload.video) || data.video || null
      setCurrentVideo(video)
      // preload comments for the detail page
      await comments.loadComments(videoId)
    } catch {
      // ignore
    } finally {
      if (!skipViewCount && !isCancelled()) {
        setDetailLoading(false)
      }
    }
  }

  // After a comment is posted, replied to or deleted: refresh the open detail
  // (without counting a view) and the feed.
  const handleCommentsChanged = async (videoId) => {
    if (currentVideo?.id === videoId) {
      await loadVideoDetail(videoId, { skipViewCount: true })
    } else {
      // Not the open detail (the Admin list): loadVideoDetail would have
      // reloaded the thread, so reload it here.
      await comments.loadComments(videoId)
    }
    await loadFeed()
  }

  const openDetail = async (videoId, options = {}) => {
    const { updateHistory = true, isCancelled } = options
    const returnPage = activePage === 'detail' ? detailReturnPage : activePage

    setDetailReturnPage(returnPage || 'feed')
    goToPage('detail')
    if (updateHistory && typeof window !== 'undefined') {
      window.history.pushState({}, '', getDetailUrl(videoId))
    }
    await loadVideoDetail(videoId, { isCancelled })
  }

  // From the list of clips waiting for a check: the checking page needs the
  // clip's page loaded first, and Back returns there.
  const openBlurCheck = async (videoId) => {
    await openDetail(videoId)
    setActivePage((page) => (page === 'detail' ? 'blurring' : page))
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

  const adminPosts = useAdminPosts({
    authFetch,
    apiBase: API_BASE,
    isAdmin,
    userId: user?.id,
    comments,
    loadFeed,
    setPosts,
    setCurrentVideo,
    currentVideoId: currentVideo?.id,
    closeDetail,
  })

  const openAdminPanel = async () => {
    if (!isAdmin) {
      return
    }

    goToPage('admin')
    await Promise.all([adminPosts.loadAdminOverview(), loadAllVideos()])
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
    } catch {
      // ignore for now
    } finally {
      setLikeLoadingByPostId((current) => ({ ...current, [videoId]: false }))
    }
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

  // The link to the uploaded file is signed for each click and never kept.
  const openOriginal = async (videoId) => {
    setOriginalErrorByPostId((current) => ({ ...current, [videoId]: '' }))
    // Opened before the request: a browser blocks a tab opened later than the click.
    const tab = window.open('', '_blank')
    try {
      const response = await authFetch(`${API_BASE}/api/videos/${videoId}/original/`)
      const data = response.ok ? await response.json() : null
      if (!data?.url || !tab) {
        throw new Error('no original')
      }
      tab.opener = null
      tab.location.replace(data.url)
    } catch {
      tab?.close()
      setOriginalErrorByPostId((current) => ({
        ...current,
        [videoId]: 'Could not open the original. Please try again.',
      }))
    }
  }

  // Answers whether the choice was saved, so that the controls keep it otherwise.
  const saveVoices = async (videoId, voices) => {
    if (!videoId || voicesLoadingByPostId[videoId]) {
      return false
    }

    setVoicesLoadingByPostId((current) => ({ ...current, [videoId]: true }))
    setVoicesErrorByPostId((current) => ({ ...current, [videoId]: '' }))
    try {
      const response = await authFetch(`${API_BASE}/api/videos/${videoId}/manage/`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ voices }),
      })
      const body = await response.json().catch(() => null)
      if (!response.ok || !body?.video?.voices) {
        setVoicesErrorByPostId((current) => ({
          ...current,
          [videoId]: (!response.ok && body?.detail) || 'Could not save that choice.',
        }))
        return false
      }
      setCurrentVideo((current) =>
        current?.id === videoId ? { ...current, voices: body.video.voices } : current,
      )
      return true
    } catch {
      setVoicesErrorByPostId((current) => ({
        ...current,
        [videoId]: 'Could not reach the server. Please try again.',
      }))
      return false
    } finally {
      setVoicesLoadingByPostId((current) => ({ ...current, [videoId]: false }))
    }
  }

  const shareSounds = async (videoId, share) => {
    if (!videoId || shareSoundsLoadingByPostId[videoId]) {
      return
    }

    setShareSoundsLoadingByPostId((current) => ({ ...current, [videoId]: true }))
    setShareSoundsErrorByPostId((current) => ({ ...current, [videoId]: '' }))
    try {
      const response = await authFetch(`${API_BASE}/api/videos/${videoId}/manage/`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ share_sounds: share }),
      })
      if (!response.ok) {
        setShareSoundsErrorByPostId((current) => ({ ...current, [videoId]: 'Could not save that choice.' }))
        return
      }
      // The answer does not carry the sounds, so only the choice is changed here.
      setCurrentVideo((current) =>
        current?.id === videoId && current.sounds
          ? { ...current, sounds: { ...current.sounds, shared: share } }
          : current,
      )
    } catch {
      setShareSoundsErrorByPostId((current) => ({
        ...current,
        [videoId]: 'Could not reach the server. Please try again.',
      }))
    } finally {
      setShareSoundsLoadingByPostId((current) => ({ ...current, [videoId]: false }))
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

  // The sign-in steps as effect events: the effect below reruns only when the
  // signed-in user changes, not when the loaders or authFetch do.
  const syncProfileStep = useEffectEvent(() => syncProfile())
  const loadSummaryStep = useEffectEvent((isCancelled) => loadCurrentUserSummary(isCancelled))
  const loadFeedStep = useEffectEvent(() => loadFeed())
  const openDetailStep = useEffectEvent((videoId, options) => openDetail(videoId, options))

  useEffect(() => {
    if (!isSignedIn || !userId) {
      return
    }

    let cancelled = false
    const isCancelled = () => cancelled

    const syncAndLoad = async () => {
      await syncProfileStep()
      if (cancelled) return
      await loadSummaryStep(isCancelled)
      if (cancelled) return
      await loadFeedStep()
      if (cancelled) return

      const videoIdFromUrl = typeof window === 'undefined'
        ? ''
        : new URL(window.location.href).searchParams.get('video') || ''

      if (videoIdFromUrl) {
        await openDetailStep(videoIdFromUrl, { updateHistory: false, isCancelled })
      }
    }

    syncAndLoad()

    // Runs on unmount, sign-out and a change of user.
    return () => {
      cancelled = true
      // Supersede any feed request in flight and drop a pending outage retry.
      feedRequestSeqRef.current += 1
      window.clearTimeout(feedRetryTimerRef.current)
      feedRetryTimerRef.current = null
    }
  }, [isSignedIn, userId])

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

  // One feed or search card, keyed by the post, with its per-post state.
  const renderPost = (post) => (
    <PostCard
      key={post.id}
      post={post}
      now={now}
      tagsExpanded={tagsExpandedByPostId[post.id]}
      onToggleTags={(id) => toggleTagExpansion(id)}
      onOpenDetail={(id) => openDetail(id)}
      onPlay={(id) => markVideoViewed(id)}
      onToggleLike={(id) => toggleLike(id)}
      likeLoading={likeLoadingByPostId[post.id]}
      shareStatus={shareStatusByPostId[post.id]}
      onShare={(item) => shareVideo(item)}
      canRequestAnalysis={canRequestAnalysis(post, user?.id, isAdmin, now)}
      canReview={canReview(post, user?.id, isAdmin)}
      analysisLoading={analysisRequestLoadingByPostId[post.id]}
      analysisError={analysisRequestErrorByPostId[post.id]}
      onRequestAnalysis={(id) => requestAnalysis(id)}
      onDecideApproval={(id, approve) => decideApproval(id, approve)}
    />
  )

  // Nav buttons: one class string rather than four copies that drift apart.
  const navButtonClass = (page) =>
    [
      'whitespace-nowrap rounded-full border px-4 py-2 cursor-pointer transition-transform duration-150',
      'hover:-translate-y-px',
      activePage === page
        ? 'border-transparent bg-gradient-to-br from-ink to-brand text-white'
        : 'border-ink/15 bg-white/65 text-ink',
    ].join(' ')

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
          <button type="button" className={navButtonClass('search')} onClick={() => goToPage('search')}>
            Search
          </button>
          <button type="button" className={navButtonClass('post-video')} onClick={openPostVideo}>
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
        ? (
          <FeedPage
            posts={posts}
            feedStatus={feedStatus}
            onRetry={() => loadFeed()}
            onGoToPostVideo={openPostVideo}
            notice={feedNotice}
            waiting={(
              <WaitingForCheck apiBase={API_BASE} authFetch={authFetch} onCheck={(id) => openBlurCheck(id)} />
            )}
            renderPost={renderPost}
            hasMore={Boolean(feedNextCursor)}
            loadingMore={feedLoadingMore}
            loadMoreError={feedLoadMoreError}
            onLoadMore={() => loadMoreFeed()}
          />
        )
        : activePage === 'search'
          ? (
            <SearchPage
              query={searchQuery}
              searchedQuery={searchedQuery}
              results={searchResults}
              loading={searchLoading}
              error={searchError}
              hasSearched={searchHasSearched}
              totalCount={searchTotalCount}
              hasMore={searchHasMore}
              loadingMore={searchLoadingMore}
              loadMoreError={searchLoadMoreError}
              onLoadMore={() => loadMoreSearchResults()}
              onQueryChange={(value) => setSearchQuery(value)}
              onSearch={() => loadSearchResults(searchQuery)}
              onClear={() => {
                searchRequestSeqRef.current += 1
                setSearchLoading(false)
                setSearchQuery('')
                setSearchedQuery('')
                setSearchResults([])
                setSearchError('')
                resetSearchPaging()
                setSearchHasSearched(false)
              }}
              renderPost={renderPost}
            />
          )
        : activePage === 'post-video'
          ? <PostVideoPage form={uploadForm} onBack={() => setActivePage('feed')} />
          : activePage === 'admin'
            ? (
              <AdminPage
                posts={posts}
                now={now}
                comments={comments}
                adminPosts={adminPosts}
                tagsExpandedByPostId={tagsExpandedByPostId}
                onToggleTags={(id) => toggleTagExpansion(id)}
                onOpenDetail={(id) => openDetail(id)}
                moderation={moderation}
                moderationError={moderationError}
                onRetryAnalysis={retryAnalysis}
                onDecideModeration={async (id, approve) => {
                  await decideApproval(id, approve)
                  await loadModeration()
                }}
                busyById={analysisRequestLoadingByPostId}
                allVideos={allVideos}
                allVideosError={allVideosError}
                allVideosLoading={allVideosLoading}
                allVideosSort={allVideosSort}
                onSortAllVideos={toggleAllVideosSort}
              />
            )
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
            : activePage === 'blurring' && canCheckBlurring(currentVideo, user?.id)
              ? (
                <BlurReviewPage
                  videoId={currentVideo.id}
                  videoTitle={currentVideo.title}
                  isPrivate={currentVideo.visibility === 'private'}
                  apiBase={API_BASE}
                  authFetch={authFetch}
                  onBack={() => {
                    setActivePage('detail')
                    // The copy may be approved or gone by now, and its address with it.
                    loadVideoDetail(currentVideo.id, { skipViewCount: true })
                  }}
                />
              )
              : (
                <VideoDetailPage
                  video={currentVideo}
                  loading={detailLoading}
                  comments={comments}
                  now={now}
                  onBack={() => closeDetail()}
                  onBackToFeed={() => setActivePage('feed')}
                  onOpenIncident={() => setActivePage('incident')}
                  canOpenIncident={canOpenIncident(currentVideo, user?.id, isAdmin)}
                  onCheckBlurring={() => setActivePage('blurring')}
                  canCheckBlurring={canCheckBlurring(currentVideo, user?.id)}
                  onOpenOriginal={(id) => openOriginal(id)}
                  canOpenOriginal={canOpenOriginal(currentVideo, user?.id, isAdmin)}
                  originalError={originalErrorByPostId[currentVideo?.id]}
                  canRequestAnalysis={canRequestAnalysis(currentVideo, user?.id, isAdmin, now)}
                  canReview={canReview(currentVideo, user?.id, isAdmin)}
                  analysisLoading={analysisRequestLoadingByPostId[currentVideo?.id]}
                  analysisError={analysisRequestErrorByPostId[currentVideo?.id]}
                  onRequestAnalysis={(id) => requestAnalysis(id)}
                  onDecideApproval={(id, approve) => decideApproval(id, approve)}
                  canShareSounds={canShareSounds(currentVideo, user?.id)}
                  shareSoundsLoading={shareSoundsLoadingByPostId[currentVideo?.id]}
                  shareSoundsError={shareSoundsErrorByPostId[currentVideo?.id]}
                  onShareSounds={(id, share) => shareSounds(id, share)}
                  canMuteVoices={canMuteVoices(currentVideo, user?.id)}
                  voicesLoading={voicesLoadingByPostId[currentVideo?.id]}
                  voicesError={voicesErrorByPostId[currentVideo?.id]}
                  onSaveVoices={(id, voices) => saveVoices(id, voices)}
                  tagsExpanded={tagsExpandedByPostId[currentVideo?.id]}
                  onToggleTags={(id) => toggleTagExpansion(id)}
                />
              )}
    </main>
  )
}

export default App
