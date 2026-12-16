import React from 'react'
import { expect, describe, it } from 'vitest'

import { isServiceUnavailable, retryDelayMs } from '../serviceStatus'

describe('serviceStatus helpers', () => {
  it('detects a 503 only', () => {
    expect(isServiceUnavailable({ status: 503 })).toBe(true)
    expect(isServiceUnavailable({ status: 500 })).toBe(false)
    expect(isServiceUnavailable({ status: 200 })).toBe(false)
    expect(isServiceUnavailable(undefined)).toBe(false)
    expect(isServiceUnavailable(null)).toBe(false)
  })

  it('honors Retry-After seconds, doubles from 2 s otherwise, and caps at 60 s', () => {
    expect(retryDelayMs(0, '10')).toBe(10000)
    expect(retryDelayMs(3, null)).toBe(16000)
    expect(retryDelayMs(10, null)).toBe(60000)
    expect(retryDelayMs(0, 'abc')).toBe(2000)
    expect(retryDelayMs(0, '600')).toBe(60000)
  })

  it('follows the 2, 4, 8, 16, 32 s schedule and ignores non-integer or zero Retry-After', () => {
    expect([0, 1, 2, 3, 4].map((attempt) => retryDelayMs(attempt, undefined))).toEqual([
      2000, 4000, 8000, 16000, 32000,
    ])
    expect(retryDelayMs(1, '0')).toBe(4000)
    expect(retryDelayMs(1, '10.5')).toBe(4000)
    expect(retryDelayMs(1, '-5')).toBe(4000)
    expect(retryDelayMs(1, 'Wed, 21 Oct 2026 07:28:00 GMT')).toBe(4000)
    expect(retryDelayMs(2, ' 3 ')).toBe(3000)
  })
})
