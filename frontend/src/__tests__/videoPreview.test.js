import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { readVideoPreview } from '../upload/videoPreview'

// jsdom loads no media, has no canvas and no object URLs, so the video element
// is driven by hand: each test sets what the browser would have read from the
// clip and fires the handlers itself.

const clip = new File(['made up'], 'made-up.mp4', { type: 'video/mp4' })
const posterBlob = new Blob(['made-up poster'], { type: 'image/jpeg' })

let video
let canvas
let drawImage
let toBlob
let createObjectURL
let revokeObjectURL

beforeEach(() => {
  vi.useFakeTimers()
  createObjectURL = vi.fn(() => 'blob:made-up')
  revokeObjectURL = vi.fn()
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL = createObjectURL
    static revokeObjectURL = revokeObjectURL
  })

  video = undefined
  canvas = undefined
  const createElement = document.createElement.bind(document)
  vi.spyOn(document, 'createElement').mockImplementation((tag, options) => {
    const element = createElement(tag, options)
    if (tag === 'video') video = element
    if (tag === 'canvas') canvas = element
    return element
  })
  drawImage = vi.fn()
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(() => ({ drawImage }))
  toBlob = vi.spyOn(HTMLCanvasElement.prototype, 'toBlob')
    .mockImplementation((callback) => callback(posterBlob))
})

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

const loadMetadata = ({ duration, width, height }) => {
  Object.defineProperties(video, {
    duration: { configurable: true, value: duration },
    videoWidth: { configurable: true, value: width },
    videoHeight: { configurable: true, value: height },
    currentTime: { configurable: true, writable: true, value: 0 },
  })
  video.onloadedmetadata()
}

// Runs out the 4 s fallback too, so a second release would show.
const expectReleasedOnce = async () => {
  await vi.runAllTimersAsync()
  expect(revokeObjectURL).toHaveBeenCalledTimes(1)
  expect(revokeObjectURL).toHaveBeenCalledWith('blob:made-up')
}

describe('video previews', () => {
  it('reads the rounded length and a poster from a normal clip', async () => {
    const result = readVideoPreview(clip)
    expect(createObjectURL).toHaveBeenCalledWith(clip)
    expect(video.getAttribute('src')).toBe('blob:made-up')

    loadMetadata({ duration: 12.6, width: 1920, height: 1080 })
    expect(video.currentTime).toBe(1)
    video.onseeked()

    expect(await result).toEqual({ durationSeconds: 13, poster: posterBlob })
    expect([canvas.width, canvas.height]).toEqual([640, 360])
    expect(drawImage).toHaveBeenCalledWith(video, 0, 0, 640, 360)
    expect(toBlob).toHaveBeenCalledWith(expect.any(Function), 'image/jpeg', 0.8)
    await expectReleasedOnce()
  })

  it('seeks to the middle of a very short clip', async () => {
    const result = readVideoPreview(clip)
    loadMetadata({ duration: 1, width: 1280, height: 720 })
    expect(video.currentTime).toBe(0.5)
    video.onseeked()

    expect(await result).toEqual({ durationSeconds: 1, poster: posterBlob })
    await expectReleasedOnce()
  })

  it('shrinks a portrait frame by its longer edge', async () => {
    const result = readVideoPreview(clip)
    loadMetadata({ duration: 5, width: 1080, height: 1920 })
    video.onseeked()

    await result
    expect([canvas.width, canvas.height]).toEqual([360, 640])
    await expectReleasedOnce()
  })

  it.each([Infinity, NaN])('gives a length of 0 when the duration is %s', async (duration) => {
    const result = readVideoPreview(clip)
    loadMetadata({ duration, width: 1280, height: 720 })
    expect(Number.isFinite(video.currentTime)).toBe(true)
    video.onseeked()

    expect(await result).toEqual({ durationSeconds: 0, poster: posterBlob })
    await expectReleasedOnce()
  })

  it.each([[0, 720], [1280, 0]])('gives no poster for a %i x %i frame', async (width, height) => {
    const result = readVideoPreview(clip)
    loadMetadata({ duration: 8, width, height })
    video.onseeked()

    expect(await result).toEqual({ durationSeconds: 8, poster: null })
    expect(canvas).toBeUndefined()
    await expectReleasedOnce()
  })

  it('keeps the length when the canvas throws', async () => {
    drawImage.mockImplementation(() => { throw new Error('made-up canvas failure') })
    const result = readVideoPreview(clip)
    loadMetadata({ duration: 8, width: 1280, height: 720 })
    video.onseeked()

    expect(await result).toEqual({ durationSeconds: 8, poster: null })
    await expectReleasedOnce()
  })

  it('gives nothing for a video the browser cannot open', async () => {
    const result = readVideoPreview(clip)
    video.onerror()

    expect(await result).toEqual({ durationSeconds: 0, poster: null })
    await expectReleasedOnce()
  })

  it('stops waiting after 4 s when the seek never finishes', async () => {
    const settled = vi.fn()
    const result = readVideoPreview(clip)
    result.then(settled)
    loadMetadata({ duration: 8, width: 1280, height: 720 })

    await vi.advanceTimersByTimeAsync(3999)
    expect(settled).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1)

    expect(await result).toEqual({ durationSeconds: 8, poster: null })
    await expectReleasedOnce()
  })
})
