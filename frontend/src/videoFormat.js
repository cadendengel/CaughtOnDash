// Formatting, tag and status helpers shared by the feed card, search results,
// the detail page, the admin page and the Post Video page. Pure functions:
// everything they need comes in as an argument.
import { TAG_VARIANT } from './ui'

export { formatTimestamp } from './time'

// Re-analysis is only offered on your own videos, and only from a state the
// backend will accept, so the button mirrors its rules rather than inviting a
// request that will 409.
export const REQUEUEABLE_ANALYSIS_STATUSES = ['complete', 'failed', 'cancelled']

// Keep in step with STALE_PROCESSING_MINUTES in worker_services.py. A job whose
// worker has gone quiet for longer than this is wedged, not running, and its
// owner needs a way to re-queue it.
export const STALE_PROCESSING_MS = 5 * 60 * 1000

export const isStaleProcessing = (post, now) => {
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

export const normalizeTagText = (value) => {
  return String(value || '').trim()
}

export const normalizeTagSource = (value, fallback = 'user') => {
  const source = String(value || fallback).trim().toLowerCase()
  return ['user', 'admin', 'ai'].includes(source) ? source : fallback
}

export const getDisplayName = (item) => {
  return item?.display_name || item?.username || 'Dash User'
}

export const getHandle = (item) => {
  return item?.username || 'dash_user'
}

export const normalizeTagObjects = (tags, fallbackSource = 'user') => {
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

export const addTagToList = (tags, value, source = 'user') => {
  return normalizeTagObjects([...(tags || []), { text: value, source }], source)
}

export const removeTagAtIndex = (tags, index) => {
  return (tags || []).filter((_, tagIndex) => tagIndex !== index)
}

export const getTagColorClass = (source) => {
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
export const STATUS_TONE = {
  complete: 'bg-emerald-500',
  processing: 'bg-amber-500',
  failed: 'bg-red-500',
  cancelled: 'bg-slate-500',
  pending: 'bg-slate-400',
}

export const statusTone = (status) => STATUS_TONE[status] || STATUS_TONE.pending

// m:ss, matching how the player itself shows time. A viewer comparing a
// marker against the scrubber should not have to convert anything.
export const formatClipTime = (seconds) => {
  const total = Math.max(0, Math.floor(Number(seconds) || 0))
  const minutes = Math.floor(total / 60)
  return `${minutes}:${String(total % 60).padStart(2, '0')}`
}

// Shown in place of the player until the copy that visitors watch is made.
export const VIDEO_PREPARING = 'This video is being prepared.'
