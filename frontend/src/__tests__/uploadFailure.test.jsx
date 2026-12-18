import { expect, vi, describe, it, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

vi.mock('@clerk/react', () => import('./helpers/clerkStub'))

import App from '../App'
import { installVideoStub, restoreVideoStub } from './helpers/videoStub'

const ok = (body) => Promise.resolve({ ok: true, json: async () => body })
const serverError = (body) => Promise.resolve({ ok: false, status: 500, json: async () => body })

describe('Upload failure cleanup', () => {
  let responses

  beforeEach(() => {
    // Each test overrides the request it is about.
    responses = {
      uploadUrl: () => ok({ video: { id: 'v1' } }),
      upload: () => serverError({ detail: 'Upload failed: boom' }),
      cleanup: () => ok({}),
      feed: () => ok({ items: [] }),
    }
    globalThis.fetch = vi.fn((url) => {
      const path = String(url)
      if (path.includes('/api/videos/upload-url/')) return responses.uploadUrl()
      if (path.includes('/api/videos/upload/')) return responses.upload()
      if (path.includes('/manage/')) return responses.cleanup()
      if (path.includes('/api/feed/')) return responses.feed()
      return ok({})
    })
    installVideoStub()
    // jsdom has no scrollTo; the Feed calls it when it opens after an upload.
    vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
  })

  afterEach(() => {
    restoreVideoStub()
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

    // Success moves to the feed; opening Post Video again shows a clean form.
    await screen.findByRole('heading', { name: 'Feed' })
    fireEvent.click(screen.getAllByRole('button', { name: /post video/i })[0])
    expect(screen.getByLabelText('Title').value).toBe('')
    expect(screen.queryByText('Video uploaded successfully.')).toBeNull()
    expect(deleteCalls()).toHaveLength(0)
  })

  it('sends no delete when no record was created', async () => {
    responses.uploadUrl = () => serverError({})
    submitUpload()

    await screen.findByText('Could not create upload record.')
    expect(deleteCalls()).toHaveLength(0)
    expectFormKept()
  })

  it("shows the server's detail when upload-url refuses", async () => {
    responses.uploadUrl = () => Promise.resolve({
      ok: false,
      status: 409,
      json: async () => ({ detail: 'That username is taken. Please try again.' }),
    })
    submitUpload()

    await screen.findByText('That username is taken. Please try again.')
    expect(screen.queryByText('Could not create upload record.')).toBeNull()
    expect(deleteCalls()).toHaveLength(0)
    expectFormKept()
  })

  it.each([
    ['a page that is not JSON', () => Promise.reject(new SyntaxError('Unexpected token <'))],
    ['a null detail', async () => ({ detail: null })],
    ['a number as detail', async () => ({ detail: 42 })],
    ['an object as detail', async () => ({ detail: { message: 'nope' } })],
    ['a blank detail', async () => ({ detail: '   ' })],
    ['a null body', async () => null],
  ])('shows the fixed text when upload-url refuses with %s', async (_name, json) => {
    responses.uploadUrl = () => Promise.resolve({ ok: false, status: 502, json })
    submitUpload()

    await screen.findByText('Could not create upload record.')
    expect(screen.queryByText(/Unexpected token/)).toBeNull()
    expect(deleteCalls()).toHaveLength(0)
    expectFormKept()
  })
})

describe('Upload notice on the Feed', () => {
  const NOTICE = 'Video uploaded successfully.'
  let uploadResponse
  let feedItems

  beforeEach(() => {
    uploadResponse = () => ok({})
    feedItems = []
    globalThis.fetch = vi.fn((url) => {
      const path = String(url)
      if (path.includes('/api/videos/upload-url/')) return ok({ video: { id: 'v1' } })
      if (path.includes('/api/videos/upload/')) return uploadResponse()
      if (path.includes('/api/feed/')) return ok({ items: feedItems })
      return ok({})
    })
    installVideoStub()
    vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
  })

  afterEach(() => {
    restoreVideoStub()
    vi.restoreAllMocks()
    // Opening a video pushes ?video=... into the URL; the next App would open it.
    window.history.replaceState({}, '', '/')
  })

  const clickNav = (name) => fireEvent.click(screen.getAllByRole('button', { name })[0])

  const upload = () => {
    render(<App />)
    clickNav(/post video/i)
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'My clip' } })
    fireEvent.click(screen.getByRole('radio', { name: /^Private/ }))
    const fileInput = document.querySelector('input[type="file"]')
    fireEvent.change(fileInput, { target: { files: [new File(['x'], 'dash.mov', { type: 'video/quicktime' })] } })
    fireEvent.click(screen.getByRole('button', { name: 'Upload' }))
  }

  // Wait for the Feed heading first: the form shows its own success message
  // for a moment, and this must not pass on that.
  const uploadAndReachFeed = async () => {
    upload()
    await screen.findByRole('heading', { name: 'Feed' })
  }

  const noticeOnFeed = () => screen.queryByText(NOTICE)

  it('shows the notice under the Feed heading after an upload, though a private video is not in the feed', async () => {
    await uploadAndReachFeed()

    expect(screen.queryByLabelText('Title')).toBeNull()
    const notice = screen.getByRole('status')
    expect(notice.textContent).toBe(NOTICE)
    expect(screen.getByText('Your feed is empty')).toBeTruthy()
  })

  // jsdom has no layout, so these check the scroll call, not what is visible.
  it('opens the Feed at the top after an upload', async () => {
    feedItems = [{ id: 'v9', title: 'Other clip', created_at: '2026-12-16T11:00:00Z' }]
    upload()
    expect(window.scrollTo).not.toHaveBeenCalled()

    await screen.findByRole('heading', { name: 'Feed' })
    expect(window.scrollTo).toHaveBeenCalledWith(0, 0)
  })

  it('does not scroll a user who is already on the Feed when the upload finishes', async () => {
    let finishUpload
    uploadResponse = () => new Promise((resolve) => {
      finishUpload = () => resolve({ ok: true, json: async () => ({}) })
    })
    upload()
    await waitFor(() => expect(finishUpload).toBeTypeOf('function'))
    clickNav('Feed')
    await screen.findByRole('heading', { name: 'Feed' })

    finishUpload()
    await screen.findByText(NOTICE)
    expect(window.scrollTo).not.toHaveBeenCalled()
  })

  it('keeps the notice while the user stays on the Feed', async () => {
    feedItems = [{ id: 'v9', title: 'Other clip', created_at: '2026-12-16T11:00:00Z' }]
    await uploadAndReachFeed()
    await screen.findByText('Other clip')

    clickNav('Feed')
    expect(noticeOnFeed()).toBeTruthy()
  })

  it('removes the notice after Search and back', async () => {
    await uploadAndReachFeed()

    clickNav('Search')
    expect(noticeOnFeed()).toBeNull()
    clickNav('Feed')
    await screen.findByRole('heading', { name: 'Feed' })
    expect(noticeOnFeed()).toBeNull()
  })

  it('removes the notice after Post Video and back', async () => {
    await uploadAndReachFeed()

    clickNav(/post video/i)
    clickNav('Feed')
    await screen.findByRole('heading', { name: 'Feed' })
    expect(noticeOnFeed()).toBeNull()
  })

  it('removes the notice after Go to Post Video and back', async () => {
    await uploadAndReachFeed()

    fireEvent.click(screen.getByRole('button', { name: 'Go to Post Video' }))
    fireEvent.click(screen.getByRole('button', { name: 'Back to Feed' }))
    await screen.findByRole('heading', { name: 'Feed' })
    expect(noticeOnFeed()).toBeNull()
  })

  it('removes the notice after opening a video and going back', async () => {
    feedItems = [{ id: 'v9', title: 'Other clip', created_at: '2026-12-16T11:00:00Z' }]
    await uploadAndReachFeed()
    fireEvent.click(await screen.findByRole('button', { name: 'Other clip' }))
    expect(noticeOnFeed()).toBeNull()

    // The detail request answers {}: the page offers a way back to the Feed.
    fireEvent.click(await screen.findByRole('button', { name: /back to feed/i }))
    await screen.findByRole('heading', { name: 'Feed' })
    expect(noticeOnFeed()).toBeNull()
  })

  it('shows no notice after a failed upload, on the form or on the Feed', async () => {
    uploadResponse = () => serverError({ detail: 'Upload failed: boom' })
    upload()

    await screen.findByText('Upload failed: boom')
    expect(screen.getByLabelText('Title')).toBeTruthy()

    clickNav('Feed')
    await screen.findByRole('heading', { name: 'Feed' })
    expect(noticeOnFeed()).toBeNull()
    expect(window.scrollTo).not.toHaveBeenCalled()
  })
})
