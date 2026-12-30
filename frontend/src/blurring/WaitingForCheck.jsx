// The signed-in user's own clips that visitors cannot watch until the user has
// checked the blurring and approved the copy. It asks each time it is shown,
// and shows nothing when no clip waits or the list cannot be loaded.
import { useEffect, useEffectEvent, useState } from 'react'
import { CARD, SECONDARY_BTN } from '../ui'

export function WaitingForCheck({ apiBase, authFetch, onCheck }) {
  const [videos, setVideos] = useState([])
  const load = useEffectEvent(async (isCancelled) => {
    try {
      const response = await authFetch(`${apiBase}/api/videos/waiting-for-check/`)
      if (!response.ok) return
      const data = await response.json()
      if (!isCancelled() && Array.isArray(data.videos)) setVideos(data.videos)
    } catch {
      // The feed below says when the server cannot be reached.
    }
  })

  useEffect(() => {
    let cancelled = false
    const timer = window.setTimeout(() => load(() => cancelled), 0)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [])

  if (!videos.length) return null

  return (
    <section aria-labelledby="waiting-for-check" className={`${CARD} min-w-0 p-5 max-[640px]:p-4`}>
      <h3 id="waiting-for-check" className="font-heading text-xl text-ink">
        Waiting for your check ({videos.length})
      </h3>
      <p className="mt-1 max-w-[70ch] text-[0.92rem] text-body">
        Visitors cannot watch these videos until you have checked the blurring and approved the copy.
      </p>
      <ul className="mt-2">
        {videos.map((video) => (
          <li key={video.id} className="flex flex-wrap items-center gap-2 border-t border-ink/10 py-2">
            <span className="min-w-0 flex-[1_1_200px] text-ink wrap-anywhere">{video.title || 'Untitled video'}</span>
            <button
              type="button"
              className={SECONDARY_BTN}
              aria-label={`Check the blurring of ${video.title || 'Untitled video'}`}
              onClick={() => onCheck(video.id)}
            >
              Check the blurring
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}
