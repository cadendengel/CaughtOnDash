import { expect, vi, describe, it, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

vi.mock('@clerk/react', () => ({
  SignIn: () => null,
  UserButton: () => <div data-testid="userbutton" />,
  useUser: () => ({ isLoaded: true, isSignedIn: true, user: { id: 'test-user', firstName: 'Test' } }),
  useAuth: () => ({ getToken: async () => 'test-session-token' }),
}))

import App from '../App'

const ok = (body) => Promise.resolve({ ok: true, json: async () => body })
const serverError = (body) => Promise.resolve({ ok: false, status: 500, json: async () => body })

describe('Upload failure cleanup', () => {
  let responses
  let srcDescriptor

  beforeEach(() => {
    // Each test overrides the request it is about.
    responses = {
      uploadUrl: () => ok({ video: { id: 'v1' } }),
      upload: () => serverError({ detail: 'Upload failed: boom' }),
      cleanup: () => ok({}),
    }
    globalThis.fetch = vi.fn((url) => {
      const path = String(url)
      if (path.includes('/api/videos/upload-url/')) return responses.uploadUrl()
      if (path.includes('/api/videos/upload/')) return responses.upload()
      if (path.includes('/manage/')) return responses.cleanup()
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

  const submitUpload = () => {
    render(<App />)
    fireEvent.click(screen.getAllByRole('button', { name: /post video/i })[0])
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'My clip' } })
    fireEvent.change(screen.getByLabelText('Description'), { target: { value: 'What happened' } })
    fireEvent.click(screen.getByRole('radio', { name: /^Private/ }))
    const tagInput = screen.getByPlaceholderText('Add a tag and press Enter')
    fireEvent.change(tagInput, { target: { value: 'freeway' } })
    fireEvent.keyDown(tagInput, { key: 'Enter' })
    const fileInput = document.querySelector('input[type="file"]')
    fireEvent.change(fileInput, { target: { files: [new File(['x'], 'dash.mov', { type: 'video/quicktime' })] } })
    fireEvent.click(screen.getByRole('button', { name: 'Upload' }))
  }

  const deleteCalls = () => globalThis.fetch.mock.calls.filter(([, options]) => options?.method === 'DELETE')

  const expectOneCleanup = () => {
    expect(deleteCalls()).toHaveLength(1)
    const [url, options] = deleteCalls()[0]
    expect(String(url).endsWith('/api/videos/v1/manage/')).toBe(true)
    expect(options.headers.Authorization).toBe('Bearer test-session-token')
  }

  const expectFormKept = () => {
    expect(screen.getByRole('button', { name: 'Upload' }).disabled).toBe(false)
    expect(screen.getByLabelText('Title').value).toBe('My clip')
    expect(screen.getByLabelText('Description').value).toBe('What happened')
    expect(screen.getByRole('radio', { name: /^Private/ }).checked).toBe(true)
    expect(screen.getByText('freeway')).toBeTruthy()
    expect(document.querySelector('input[type="file"]').files[0].name).toBe('dash.mov')
  }

  it('deletes the record and keeps the form when the file upload is refused', async () => {
    submitUpload()

    await screen.findByText('Upload failed: boom')
    await waitFor(expectOneCleanup)
    expectFormKept()

    // The file is still held in state, so a retry sends it without choosing again.
    responses.upload = () => ok({})
    fireEvent.click(screen.getByRole('button', { name: 'Upload' }))
    await waitFor(() => expect(screen.queryByText('Upload failed: boom')).toBeNull())
    expect(screen.queryByText('Choose a video file first.')).toBeNull()
  })

  it('deletes the record when the file upload hits a network error', async () => {
    responses.upload = () => Promise.reject(new TypeError('Failed to fetch'))
    submitUpload()

    await screen.findByText('Failed to fetch')
    await waitFor(expectOneCleanup)
    expectFormKept()
  })

  it('still shows the upload error when the delete fails too', async () => {
    responses.cleanup = () => Promise.reject(new TypeError('cleanup offline'))
    submitUpload()

    await screen.findByText('Upload failed: boom')
    await waitFor(expectOneCleanup)
    expect(screen.queryByText('cleanup offline')).toBeNull()
    expectFormKept()
  })

  it('does not wait on a delete that never answers', async () => {
    responses.cleanup = () => new Promise(() => {})
    submitUpload()

    await screen.findByText('Upload failed: boom')
    await waitFor(expectOneCleanup)
    expectFormKept()
  })

  it('sends no delete when the upload succeeds', async () => {
    responses.upload = () => ok({})
    submitUpload()

    // Success moves to the feed; the message is on the form we return to.
    await screen.findByRole('heading', { name: 'Feed' })
    fireEvent.click(screen.getAllByRole('button', { name: /post video/i })[0])
    expect(screen.getByText('Video uploaded successfully.')).toBeTruthy()
    expect(deleteCalls()).toHaveLength(0)
  })

  it('sends no delete when no record was created', async () => {
    responses.uploadUrl = () => serverError({})
    submitUpload()

    await screen.findByText('Could not create upload record.')
    expect(deleteCalls()).toHaveLength(0)
    expectFormKept()
  })
})
