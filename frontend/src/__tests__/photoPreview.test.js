import { afterEach, beforeEach, expect, describe, it, vi } from 'vitest'

import { makePreview, previewSize, PREVIEW_MAX_SIDE } from '../photoPreview'

const { heicTo } = vi.hoisted(() => ({ heicTo: vi.fn() }))
vi.mock('heic-to', () => ({ heicTo }))

// A made-up JPEG: an Exif APP1 segment holding a camera name and a GPS IFD, in
// big-endian TIFF. It has no image data, as nothing here decodes it.
const u16 = (value) => [(value >>> 8) & 0xff, value & 0xff]
const u32 = (value) => [...u16(value >>> 16), ...u16(value & 0xffff)]
const ascii = (text) => [...text].map((character) => character.charCodeAt(0))
const entry = (tag, type, count, value) => [...u16(tag), ...u16(type), ...u32(count), ...value]
const degrees = (d, m, hundredthSeconds) =>
  [...u32(d), ...u32(1), ...u32(m), ...u32(1), ...u32(hundredthSeconds), ...u32(100)]

const CAMERA = ascii('Testcam Z9\0\0') // padded to an even length
const LATITUDE = degrees(12, 34, 5678)
const LONGITUDE = degrees(98, 45, 4321)

// Offsets count from the start of the TIFF header.
const CAMERA_AT = 8 + 2 + 2 * 12 + 4
const GPS_AT = CAMERA_AT + CAMERA.length
const LATITUDE_AT = GPS_AT + 2 + 4 * 12 + 4
const LONGITUDE_AT = LATITUDE_AT + LATITUDE.length

const TIFF = [
  ...ascii('MM'), ...u16(42), ...u32(8),
  ...u16(2),
  ...entry(0x0110, 2, CAMERA.length, u32(CAMERA_AT)), // Model
  ...entry(0x8825, 4, 1, u32(GPS_AT)), // GPS IFD
  ...u32(0),
  ...CAMERA,
  ...u16(4),
  ...entry(1, 2, 2, ascii('N\0\0\0')),
  ...entry(2, 5, 3, u32(LATITUDE_AT)),
  ...entry(3, 2, 2, ascii('W\0\0\0')),
  ...entry(4, 5, 3, u32(LONGITUDE_AT)),
  ...u32(0),
  ...LATITUDE,
  ...LONGITUDE,
]
const APP1 = [...ascii('Exif\0\0'), ...TIFF]
const PHOTO = new Uint8Array([0xff, 0xd8, 0xff, 0xe1, ...u16(APP1.length + 2), ...APP1, 0xff, 0xd9])

// jsdom's Blob has no arrayBuffer().
const bytesOf = (blob) => new Promise((resolve, reject) => {
  const reader = new FileReader()
  reader.onload = () => resolve(new Uint8Array(reader.result))
  reader.onerror = () => reject(reader.error)
  reader.readAsArrayBuffer(blob)
})
const contains = (bytes, part) => String.fromCharCode(...bytes).includes(String.fromCharCode(...part))

describe('photo previews', () => {
  it('shrinks the case photo to the server limit, keeping its shape', () => {
    // IMG_3110.HEIC, upright: 4284 x 5712.
    expect(previewSize(4284, 5712)).toEqual([1536, 2048])
    expect(Math.max(...previewSize(8000, 3000))).toBe(PREVIEW_MAX_SIDE)
  })

  it('never enlarges a small photo', () => {
    expect(previewSize(640, 480)).toEqual([640, 480])
  })

  it('gives up quietly where the browser cannot decode, so the server makes it', async () => {
    // jsdom has no createImageBitmap, like a very old browser.
    expect(await makePreview(new File(['x'], 'IMG_1.HEIC', { type: 'image/heic' }))).toBeNull()
  })
})

describe('making a photo preview', () => {
  let bitmap
  let decode
  let drawImage
  let getContext
  let toBlob
  let canvas
  let exported

  beforeEach(() => {
    bitmap = { width: 4000, height: 3000, close: vi.fn() }
    decode = vi.fn(async () => bitmap)
    vi.stubGlobal('createImageBitmap', decode)
    heicTo.mockReset()

    canvas = undefined
    drawImage = vi.fn()
    getContext = vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(function () {
      canvas = this
      return { drawImage }
    })
    exported = new Blob([new Uint8Array([0xff, 0xd8, 0xff, 0xd9])], { type: 'image/jpeg' })
    toBlob = vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation((callback) => callback(exported))
  })

  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  const photo = (name = 'made-up.jpg', type = 'image/jpeg') => new File([PHOTO], name, { type })

  it('gives the canvas export, with none of the GPS data of the original', async () => {
    const original = photo()
    const before = await bytesOf(original)
    for (const secret of [ascii('Exif'), CAMERA, LATITUDE, LONGITUDE]) {
      expect(contains(before, secret)).toBe(true)
    }

    const preview = await makePreview(original)

    expect(preview).toBe(exported)
    const after = await bytesOf(preview)
    for (const secret of [ascii('Exif'), CAMERA, LATITUDE, LONGITUDE]) {
      expect(contains(after, secret)).toBe(false)
    }
    expect(drawImage).toHaveBeenCalledWith(bitmap, 0, 0, 2048, 1536)
    expect(toBlob).toHaveBeenCalledWith(expect.any(Function), 'image/jpeg', 0.85)
  })

  it('decodes upright, sizes the canvas and frees the bitmap', async () => {
    const original = photo()
    await makePreview(original)

    expect(decode).toHaveBeenCalledWith(original, { imageOrientation: 'from-image' })
    expect([canvas.width, canvas.height]).toEqual(previewSize(4000, 3000))
    expect(bitmap.close).toHaveBeenCalledTimes(1)
    expect(heicTo).not.toHaveBeenCalled()
  })

  it.each([
    ['MIME type', 'made-up', 'image/heic'],
    ['file extension', 'made-up.HEIF', ''],
  ])('decodes a HEIC the browser cannot, found by %s', async (_by, name, type) => {
    decode.mockRejectedValue(new Error('cannot decode'))
    heicTo.mockResolvedValue(bitmap)
    const original = photo(name, type)

    expect(await makePreview(original)).toBe(exported)
    expect(heicTo).toHaveBeenCalledWith({ blob: original, type: 'bitmap' })
    expect(drawImage).toHaveBeenCalledWith(bitmap, 0, 0, 2048, 1536)
    expect(bitmap.close).toHaveBeenCalledTimes(1)
  })

  it('gives nothing when the HEIC decoder fails too', async () => {
    decode.mockRejectedValue(new Error('cannot decode'))
    heicTo.mockRejectedValue(new Error('cannot decode either'))

    expect(await makePreview(photo('made-up.heic', 'image/heic'))).toBeNull()
    expect(heicTo).toHaveBeenCalledTimes(1)
  })

  it('gives nothing for an unreadable photo that is not a HEIC', async () => {
    decode.mockRejectedValue(new Error('cannot decode'))

    expect(await makePreview(photo())).toBeNull()
    expect(heicTo).not.toHaveBeenCalled()
  })

  it('gives nothing without a 2d context, and still frees the bitmap', async () => {
    getContext.mockImplementation(() => null)

    expect(await makePreview(photo())).toBeNull()
    expect(toBlob).not.toHaveBeenCalled()
    expect(bitmap.close).toHaveBeenCalledTimes(1)
  })
})
