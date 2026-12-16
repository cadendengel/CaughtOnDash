import { describe, expect, it } from 'vitest'
import { formatTimestamp } from '../time'

const NOW = Date.parse('2026-06-15T12:00:00Z')
const at = (offsetSeconds) => new Date(NOW + offsetSeconds * 1000).toISOString()

const MINUTE = 60
const HOUR = 60 * MINUTE
const DAY = 24 * HOUR

describe('formatTimestamp', () => {
  it('returns an empty string for an empty value', () => {
    expect(formatTimestamp('', NOW)).toBe('')
    expect(formatTimestamp(null, NOW)).toBe('')
    expect(formatTimestamp(undefined, NOW)).toBe('')
  })

  it('returns an unparseable value as it is', () => {
    expect(formatTimestamp('not a date', NOW)).toBe('not a date')
  })

  it('says just now or in a moment under a minute', () => {
    expect(formatTimestamp(at(-30), NOW)).toBe('just now')
    expect(formatTimestamp(at(30), NOW)).toBe('in a moment')
    expect(formatTimestamp(at(0), NOW)).toBe('in a moment')
  })

  it('counts past times, singular and plural', () => {
    expect(formatTimestamp(at(-MINUTE), NOW)).toBe('1 minute ago')
    expect(formatTimestamp(at(-2 * HOUR), NOW)).toBe('2 hours ago')
    expect(formatTimestamp(at(-3 * DAY), NOW)).toBe('3 days ago')
    expect(formatTimestamp(at(-60 * DAY), NOW)).toBe('2 months ago')
    expect(formatTimestamp(at(-365 * DAY), NOW)).toBe('1 year ago')
  })

  it('counts future times', () => {
    expect(formatTimestamp(at(MINUTE), NOW)).toBe('in 1 minute')
    expect(formatTimestamp(at(3 * DAY), NOW)).toBe('in 3 days')
  })
})
