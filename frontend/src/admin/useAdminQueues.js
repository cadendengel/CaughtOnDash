import { useCallback, useEffect, useState } from 'react'
import { ALL_VIDEO_COLUMNS } from './adminFormat'

// State and loaders for the Admin page's moderation queue and all-videos
// table. `active` is true while an admin is on the Admin page.
export function useAdminQueues({ authFetch, apiBase, active }) {
  const [moderation, setModeration] = useState(null)
  const [moderationError, setModerationError] = useState('')
  const [allVideos, setAllVideos] = useState(null)
  const [allVideosError, setAllVideosError] = useState('')
  const [allVideosLoading, setAllVideosLoading] = useState(false)
  // Newest first by default: the video you just uploaded is the one you are
  // most likely looking for.
  const [allVideosSort, setAllVideosSort] = useState({ key: 'created_at', direction: 'desc' })

  // Everything waiting on a moderator, in three groups.
  //
  // Fetched separately from the feed rather than derived from it: the feed is
  // capped and ordered for reading, while this needs every video in a given
  // state regardless of age -- a video stuck three weeks ago is exactly the
  // one worth surfacing.
  const loadModeration = useCallback(async () => {
    try {
      const response = await authFetch(`${apiBase}/api/videos/admin/moderation/`)
      if (!response.ok) {
        setModerationError('Could not load the moderation queue.')
        return
      }
      setModeration(await response.json())
      setModerationError('')
    } catch {
      setModerationError('Could not reach the server.')
    }
  }, [authFetch, apiBase])

  // Every video and its state, for the all-videos table. Separate from both the
  // feed (capped, ordered for reading) and the moderation groups (only things
  // needing a decision): this one is deliberately unfiltered, because the
  // question it answers is "where does everything stand", including the videos
  // that are perfectly fine.
  const loadAllVideos = useCallback(async () => {
    setAllVideosLoading(true)
    try {
      const response = await authFetch(`${apiBase}/api/videos/admin/all/`)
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
  }, [authFetch, apiBase])

  // Clicking a column sorts by it; clicking the same one again reverses it.
  const toggleAllVideosSort = (key) => {
    setAllVideosSort((current) =>
      current.key === key
        ? { key, direction: current.direction === 'asc' ? 'desc' : 'asc' }
        : { key, direction: ALL_VIDEO_COLUMNS.find((c) => c.key === key)?.defaultDirection || 'asc' },
    )
  }

  // Load the queue when the admin page opens, and again on each visit rather
  // than once: what is stuck or awaiting review changes while you are away,
  // and a stale queue is worse than none -- it says "nothing to do" when
  // there is.
  useEffect(() => {
    if (!active) {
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
  }, [active, loadModeration])

  return {
    moderation,
    moderationError,
    // retryAnalysis (in App) reports its failures in the moderation panel.
    setModerationError,
    allVideos,
    allVideosError,
    allVideosLoading,
    allVideosSort,
    loadModeration,
    loadAllVideos,
    toggleAllVideosSort,
  }
}
