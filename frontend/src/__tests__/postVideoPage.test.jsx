import { expect, vi, describe, it, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

vi.mock('@clerk/react', () => ({
  SignIn: () => null,
  UserButton: () => <div data-testid="userbutton" />,
  useUser: () => ({ isLoaded: true, isSignedIn: true, user: { id: 'test-user', firstName: 'Test' } }),
  useAuth: () => ({ getToken: async () => 'test-session-token' }),
}))

import App from '../App'
import PostVideoPage from '../upload/PostVideoPage'
import { useUploadForm } from '../upload/useUploadForm'

const API = 'http://api.test'

function Harness({ authFetch, onUploaded }) {
  const form = useUploadForm({
    authFetch,
    apiBase: API,
    identityPayload: { clerk_user_id: 'u1' },
    userId: 'u1',
    onUploaded,
  })
  return <PostVideoPage form={form} onBack={() => {}} />
}

const ok = (data) => Promise.resolve({ ok: true, json: async () => data })

describe('PostVideoPage', () => {
  let srcDescriptor
  let authFetch
  let onUploaded

  beforeEach(() => {
    authFetch = vi.fn((url) => {
      if (String(url).includes('/api/videos/upload-url/')) return ok({ video: { id: 'v1' } })
      return ok({})
    })
    onUploaded = vi.fn(async () => {})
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

  const renderPage = () => render(<Harness authFetch={authFetch} onUploaded={onUploaded} />)

  const pickFile = () => {
    const fileInput = document.querySelector('input[type="file"]')
    fireEvent.change(fileInput, { target: { files: [new File(['x'], 'dash.mov', { type: 'video/quicktime' })] } })
  }

  it('refuses to submit without a file and sends nothing', async () => {
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'Upload' }))

    expect(await screen.findByText('Choose a video file first.')).toBeTruthy()
    expect(authFetch).not.toHaveBeenCalled()
  })

  it('limits the title to the 255 characters the server stores', () => {
    renderPage()
    expect(screen.getByLabelText('Title').maxLength).toBe(255)
  })

  it('sends the same two requests and resets the form on success', async () => {
    renderPage()
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'T' } })
    fireEvent.click(screen.getByRole('radio', { name: /^Private/ }))
    fireEvent.change(screen.getByPlaceholderText('Add a tag and press Enter'), { target: { value: 'rain' } })
    fireEvent.click(screen.getByRole('button', { name: 'Add' }))
    pickFile()
    fireEvent.click(screen.getByRole('button', { name: 'Upload' }))

    expect(await screen.findByText('Video uploaded successfully.')).toBeTruthy()
    expect(authFetch).toHaveBeenCalledTimes(2)

    const [bootstrapUrl, bootstrapOptions] = authFetch.mock.calls[0]
    expect(bootstrapUrl).toBe(`${API}/api/videos/upload-url/`)
    expect(bootstrapOptions.method).toBe('POST')
    const body = JSON.parse(bootstrapOptions.body)
    expect(body.title).toBe('T')
    expect(body.visibility).toBe('private')
    expect(body.tags).toEqual([{ text: 'rain', source: 'user' }])
    expect(body.clerk_user_id).toBe('u1')
    expect(body.original_filename).toBe('dash.mov')

    const [uploadUrl, uploadOptions] = authFetch.mock.calls[1]
    expect(uploadUrl).toBe(`${API}/api/videos/upload/`)
    expect(uploadOptions.method).toBe('POST')
    expect(uploadOptions.body.get('video_id')).toBe('v1')
    expect(uploadOptions.body.get('file').name).toBe('dash.mov')

    expect(onUploaded).toHaveBeenCalledTimes(1)
    await waitFor(() => expect(screen.getByLabelText('Title').value).toBe(''))
    expect(screen.getByRole('radio', { name: /^Public/ }).checked).toBe(true)
    expect(screen.getByRole('button', { name: 'Upload' }).disabled).toBe(false)
  })

  it("shows the server's detail when the file upload fails", async () => {
    authFetch = vi.fn((url) => {
      if (String(url).includes('/api/videos/upload-url/')) return ok({ video: { id: 'v1' } })
      if (String(url).includes('/api/videos/upload/')) {
        return Promise.resolve({ ok: false, status: 400, json: async () => ({ detail: 'Too big' }) })
      }
      return ok({})
    })
    renderPage()
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Keep me' } })
    pickFile()
    fireEvent.click(screen.getByRole('button', { name: 'Upload' }))

    expect(await screen.findByText('Too big')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Upload' }).disabled).toBe(false)
    expect(screen.getByLabelText('Title').value).toBe('Keep me')
    expect(onUploaded).not.toHaveBeenCalled()
  })

  it('shows "Could not create upload record." when upload-url fails', async () => {
    authFetch = vi.fn(() => Promise.resolve({ ok: false, status: 500, json: async () => ({}) }))
    renderPage()
    pickFile()
    fireEvent.click(screen.getByRole('button', { name: 'Upload' }))

    expect(await screen.findByText('Could not create upload record.')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Upload' }).disabled).toBe(false)
    expect(authFetch).toHaveBeenCalledTimes(1)
    expect(onUploaded).not.toHaveBeenCalled()
  })

  it('keeps a draft when the user leaves the page and comes back', async () => {
    globalThis.fetch = vi.fn((url) => {
      if (String(url).includes('/api/feed/')) return ok({ items: [] })
      return ok({})
    })
    render(<App />)
    fireEvent.click(screen.getAllByRole('button', { name: /post video/i })[0])
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Draft' } })

    fireEvent.click(screen.getByRole('button', { name: 'Feed' }))
    await waitFor(() => expect(screen.queryByLabelText('Title')).toBeNull())

    fireEvent.click(screen.getAllByRole('button', { name: /post video/i })[0])
    expect(screen.getByLabelText('Title').value).toBe('Draft')
  })
})
