import { describe, expect, it } from 'vitest'
import {
  addTagToList,
  formatClipTime,
  formatTimestamp,
  getDisplayName,
  getHandle,
  getTagColorClass,
  isStaleProcessing,
  normalizeTagObjects,
  removeTagAtIndex,
  STALE_PROCESSING_MS,
  statusTone,
  STATUS_TONE,
} from '../videoFormat'
import { canCheckBlurring, canOpenIncident, canRequestAnalysis, canReview, canShareSounds } from '../permissions'
import { TAG_VARIANT } from '../ui'

const NOW = Date.parse('2026-06-15T12:00:00Z')
const ago = (seconds) => new Date(NOW - seconds * 1000).toISOString()

describe('formatTimestamp', () => {
  it('returns an empty string for null and an unparseable value as it is', () => {
    expect(formatTimestamp(null, NOW)).toBe('')
    expect(formatTimestamp('not a date', NOW)).toBe('not a date')
  })

  it('reads 30 seconds ago as just now and 2 hours ago as 2 hours ago', () => {
    expect(formatTimestamp(ago(30), NOW)).toBe('just now')
    expect(formatTimestamp(ago(2 * 60 * 60), NOW)).toBe('2 hours ago')
  })
})

describe('tag helpers', () => {
  it('normalizes, dedupes and drops blank tags, and falls back to user for an unknown source', () => {
    expect(
      normalizeTagObjects(['Crash', { name: 'crash' }, { text: ' ', source: 'ai' }, { text: 'Rain', source: 'bogus' }]),
    ).toEqual([
      { text: 'Crash', source: 'user' },
      { text: 'Rain', source: 'user' },
    ])
  })

  it('returns an empty list for a missing value', () => {
    expect(normalizeTagObjects(undefined)).toEqual([])
    expect(normalizeTagObjects(null)).toEqual([])
  })

  it('keeps a known source and reads label as text', () => {
    expect(normalizeTagObjects([{ label: 'Night', source: 'AI' }])).toEqual([{ text: 'Night', source: 'ai' }])
  })

  it('adds a tag without duplicating one already there', () => {
    expect(addTagToList([{ text: 'Crash', source: 'user' }], 'crash', 'admin')).toEqual([
      { text: 'Crash', source: 'user' },
    ])
    expect(addTagToList(undefined, 'Rain', 'admin')).toEqual([{ text: 'Rain', source: 'admin' }])
  })

  it('removes the tag at an index and tolerates a missing list', () => {
    expect(removeTagAtIndex(['a', 'b', 'c'], 1)).toEqual(['a', 'c'])
    expect(removeTagAtIndex(undefined, 0)).toEqual([])
  })

  it('colours a tag by its source, defaulting to user', () => {
    expect(getTagColorClass('admin')).toBe(TAG_VARIANT.admin)
    expect(getTagColorClass('ai')).toBe(TAG_VARIANT.ai)
    expect(getTagColorClass('user')).toBe(TAG_VARIANT.user)
    expect(getTagColorClass(undefined)).toBe(TAG_VARIANT.user)
  })
})

describe('names, clip times and status tones', () => {
  it('falls back to Dash User and dash_user', () => {
    expect(getDisplayName({})).toBe('Dash User')
    expect(getDisplayName({ username: 'kim' })).toBe('kim')
    expect(getDisplayName({ display_name: 'Kim L', username: 'kim' })).toBe('Kim L')
    expect(getHandle(null)).toBe('dash_user')
    expect(getHandle({ username: 'kim' })).toBe('kim')
  })

  it('formats clip time as m:ss and clamps bad values to 0:00', () => {
    expect(formatClipTime(65)).toBe('1:05')
    expect(formatClipTime(0)).toBe('0:00')
    expect(formatClipTime(-3)).toBe('0:00')
    expect(formatClipTime('nope')).toBe('0:00')
  })

  it('maps an unknown status to the pending tone', () => {
    expect(statusTone('failed')).toBe(STATUS_TONE.failed)
    expect(statusTone('whatever')).toBe(STATUS_TONE.pending)
  })

  it('treats a processing job as stale when its worker is missing or quiet too long', () => {
    expect(isStaleProcessing({ analysis_status: 'processing' }, NOW)).toBe(true)
    expect(isStaleProcessing({ analysis_status: 'processing', worker_last_seen_at: ago(60) }, NOW)).toBe(false)
    expect(
      isStaleProcessing(
        { analysis_status: 'processing', worker_last_seen_at: ago(STALE_PROCESSING_MS / 1000 + 1) },
        NOW,
      ),
    ).toBe(true)
    expect(isStaleProcessing({ analysis_status: 'complete' }, NOW)).toBe(false)
    expect(isStaleProcessing(null, NOW)).toBe(false)
  })
})

describe('permissions', () => {
  const OWNER = 'user_owner'
  const OTHER = 'user_other'
  const video = (fields = {}) => ({
    owner_clerk_user_id: OWNER,
    status: 'ready',
    analysis_status: 'failed',
    approval_status: 'approved',
    ...fields,
  })

  it('offers re-analysis to the owner of a ready, failed video and to an admin', () => {
    expect(canRequestAnalysis(video(), OWNER, false, NOW)).toBe(true)
    expect(canRequestAnalysis(video(), OTHER, true, NOW)).toBe(true)
  })

  it('refuses re-analysis to a non-owner non-admin and for a video that is not ready', () => {
    expect(canRequestAnalysis(video(), OTHER, false, NOW)).toBe(false)
    expect(canRequestAnalysis(video({ status: 'uploading' }), OWNER, false, NOW)).toBe(false)
  })

  it('offers re-analysis for a processing job with no worker heartbeat, with or without now', () => {
    const stuck = video({ analysis_status: 'processing', worker_last_seen_at: undefined })
    expect(canRequestAnalysis(stuck, OWNER, false, NOW)).toBe(true)
    expect(canRequestAnalysis(stuck, OWNER, false)).toBe(true)
    expect(canRequestAnalysis(video({ analysis_status: 'processing', worker_last_seen_at: ago(60) }), OWNER, false, NOW)).toBe(false)
  })

  it('offers review only for a pending_review video, to its owner or an admin', () => {
    const pending = video({ approval_status: 'pending_review' })
    expect(canReview(pending, OWNER, false)).toBe(true)
    expect(canReview(pending, OTHER, true)).toBe(true)
    expect(canReview(pending, OTHER, false)).toBe(false)
    expect(canReview(video({ approval_status: 'approved' }), OWNER, false)).toBe(false)
    expect(canReview(video({ approval_status: 'approved' }), OTHER, true)).toBe(false)
  })

  it('opens the incident report for the owner or an admin only', () => {
    expect(canOpenIncident(video(), OWNER, false)).toBe(true)
    expect(canOpenIncident(video(), OTHER, true)).toBe(true)
    expect(canOpenIncident(video(), OTHER, false)).toBe(false)
    expect(canOpenIncident(null, OWNER, true)).toBe(false)
  })

  it('offers the choice to share the sounds to the owner only', () => {
    expect(canShareSounds(video(), OWNER)).toBe(true)
    expect(canShareSounds(video(), OTHER)).toBe(false)
    expect(canShareSounds({}, undefined)).toBe(false)
  })

  it('offers the blurring check to the owner only, and only when the server says so', () => {
    expect(canCheckBlurring(video({ can_review_copy: true }), OWNER)).toBe(true)
    expect(canCheckBlurring(video({ can_review_copy: true }), OTHER)).toBe(false)
    expect(canCheckBlurring(video({ can_review_copy: false }), OWNER)).toBe(false)
    expect(canCheckBlurring(video(), OWNER)).toBe(false)
    expect(canCheckBlurring({ can_review_copy: true }, undefined)).toBe(false)
    expect(canCheckBlurring(null, OWNER)).toBe(false)
  })

  it('returns false from all three when there is no user id', () => {
    const pending = video({ approval_status: 'pending_review' })
    expect(canRequestAnalysis(pending, undefined, true, NOW)).toBe(false)
    expect(canOpenIncident(pending, undefined, true)).toBe(false)
    expect(canReview(pending, undefined, true)).toBe(false)
  })
})
