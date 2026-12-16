import { expect, vi, describe, it, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'

vi.mock('@clerk/react', () => ({
  SignIn: () => null,
  UserButton: () => <div data-testid="userbutton" />,
  useUser: () => ({ isLoaded: true, isSignedIn: true, user: { id: 'test-user', firstName: 'Test' } }),
  useAuth: () => ({ getToken: async () => 'test-session-token' }),
}))

import App from '../App'

const LIMIT = 52428800
const TOO_LARGE = 'This video is too large. The limit is 50 MB.'
const TOO_LARGE_60 = `${TOO_LARGE} This one is 60.0 MB.`

const ok = (body) => Promise.resolve({ ok: true, json: async () => body })
const failed = (status, json) => Promise.resolve({ ok: false, status, json })

// A File that claims a size without holding that many bytes.
const videoFile = (size) => {
  const file = new File(['x'], 'clip.mp4', { type: 'video/mp4' })
  Object.defineProperty(file, 'size', { value: size })
  return file
}

describe('Upload size limit', () => {
  let upload
  let srcDescriptor

  beforeEach(() => {
    upload = () => ok({})
    globalThis.fetch = vi.fn((url) => {
      const path = String(url)
      if (path.includes('/api/videos/upload-url/')) return ok({ video: { id: 'v1' } })
      if (path.includes('/api/videos/upload/')) return upload()
      if (path.includes('/api/feed/')) return ok({ items: [] })
      return ok({})
    })
    // jsdom cannot read a video file. Report it unreadable at once, which the
    // form treats as "no duration, no poster" and carries on.
    srcDescriptor = Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype, 'src')
    Object.defineProperty(HTMLMediaElement.prototype, 'src', {
      configurable: true,
      set() { setTimeout(() => this.onerror && this.onerror()) },
      get() { return '' },
    })
    URL.createObjectURL = vi.fn(() => 'blob:test')
    URL.revokeObjectURL = vi.fn()
  })

  afterEach(() => {
    if (srcDescriptor) Object.defineProperty(HTMLMediaElement.prototype, 'src', srcDescriptor)
    vi.restoreAllMocks()
  })

  const openForm = () => {
    render(<App />)
    fireEvent.click(screen.getAllByRole('button', { name: /post video/i })[0])
  }

  const pick = (file) => {
    fireEvent.change(document.querySelector('input[type="file"]'), { target: { files: [file] } })
  }

  const pressUpload = () => fireEvent.click(screen.getByRole('button', { name: 'Upload' }))

  const callsTo = (path) => globalThis.fetch.mock.calls.filter(([url]) => String(url).includes(path))

  const expectOneUpload = async () => {
    // Success moves to the feed.
    await screen.findByRole('heading', { name: 'Feed' })
    expect(callsTo('/api/videos/upload-url/')).toHaveLength(1)
    expect(callsTo('/api/videos/upload/')).toHaveLength(1)
  }

  it('shows the limit beside the file input', () => {
    openForm()
    const hint = screen.getByText('Up to 50 MB.')
    expect(hint.closest('label').querySelector('input[type="file"]')).toBeTruthy()
  })

  it('refuses an oversized file on submit without any request', () => {
    openForm()
    pick(videoFile(60 * 1024 * 1024))
    pressUpload()

    expect(screen.getByText(TOO_LARGE_60)).toBeTruthy()
    // The button never turned into "Uploading...", so nothing was started.
    expect(screen.getByRole('button', { name: 'Upload' }).disabled).toBe(false)
    expect(URL.createObjectURL).not.toHaveBeenCalled()
    expect(callsTo('/api/videos/upload-url/')).toHaveLength(0)
    expect(callsTo('/api/videos/upload/')).toHaveLength(0)
  })

  it('shows the error when the file is picked and clears it for a valid one', () => {
    openForm()
    pick(videoFile(60 * 1024 * 1024))
    expect(screen.getByText(TOO_LARGE_60)).toBeTruthy()

    pick(videoFile(1024))
    expect(screen.queryByText(TOO_LARGE_60)).toBeNull()
  })

  it('refuses a file one byte over the limit', () => {
    openForm()
    pick(videoFile(LIMIT + 1))
    expect(screen.getByText(`${TOO_LARGE} This one is 50.0 MB.`)).toBeTruthy()
  })

  it.each([1, LIMIT])('uploads a file of %i bytes', async (size) => {
    openForm()
    pick(videoFile(size))
    pressUpload()

    await expectOneUpload()
  })

  it('shows the server detail on a 413', async () => {
    // A limit unlike the browser's, to show the text is the server's.
    const detail = 'This video is too large. The limit is 40 MB.'
    upload = () => failed(413, async () => ({ detail }))
    openForm()
    pick(videoFile(1024))
    pressUpload()

    expect(await screen.findByText(detail)).toBeTruthy()
  })

  it.each([
    ['is not JSON', () => Promise.reject(new SyntaxError('Unexpected token <'))],
    ['has no detail', async () => ({})],
  ])('shows the size message on a 413 whose body %s', async (_, json) => {
    upload = () => failed(413, json)
    openForm()
    pick(videoFile(1024))
    pressUpload()

    expect(await screen.findByText(TOO_LARGE)).toBeTruthy()
    expect(screen.queryByText('Upload failed.')).toBeNull()
  })

  it('still shows the detail of any other failure', async () => {
    upload = () => failed(500, async () => ({ detail: 'Upload failed: boom' }))
    openForm()
    pick(videoFile(1024))
    pressUpload()

    expect(await screen.findByText('Upload failed: boom')).toBeTruthy()
  })
})

describe('MAX_UPLOAD_BYTES', () => {
  afterEach(() => {
    vi.unstubAllEnvs()
    vi.resetModules()
  })

  const load = (value) => {
    vi.stubEnv('VITE_MAX_UPLOAD_BYTES', value)
    vi.resetModules()
    return import('../uploadLimits')
  }

  it('takes a positive integer from VITE_MAX_UPLOAD_BYTES', async () => {
    const { MAX_UPLOAD_BYTES, tooLargeMessage } = await load('104857600')
    expect(MAX_UPLOAD_BYTES).toBe(104857600)
    expect(tooLargeMessage(MAX_UPLOAD_BYTES)).toBe('This video is too large. The limit is 100 MB.')
  })

  it.each([undefined, '', '0', '-1', '1.5', '50MB'])('falls back to 50 MB for %j', async (value) => {
    const { MAX_UPLOAD_BYTES } = await load(value)
    expect(MAX_UPLOAD_BYTES).toBe(LIMIT)
  })
})
