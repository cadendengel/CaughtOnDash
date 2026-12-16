import { expect, vi, describe, it, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within, cleanup } from '@testing-library/react'

// A Clerk sign-in identifies itself by the Bearer token alone: no request may
// carry an X-Clerk-User-Id header or a clerk_user_id body field.

vi.mock('@clerk/react', () => ({
  SignIn: () => null,
  UserButton: () => <div data-testid="userbutton" />,
  useUser: () => ({ isLoaded: true, isSignedIn: true, user: { id: 'test-user', firstName: 'Test' } }),
  useAuth: () => ({ getToken: async () => 'test-session-token' }),
}))

import App from '../App'

const post = {
  id: 'v1',
  title: 'Brake Check Near Miss',
  playback_url: '',
  tags: ['one', 'two', 'three', 'four'],
  owner_clerk_user_id: 'u1',
  created_at: new Date().toISOString(),
}
const comment = { id: 'c1', text: 'Close one', replies: [], created_at: new Date().toISOString() }

const calls = (path, method = 'GET') =>
  globalThis.fetch.mock.calls.filter(
    ([url, options = {}]) => new URL(url).pathname === path && (options.method || 'GET') === method,
  )

const expectTokenOnly = () => {
  for (const [url, options = {}] of globalThis.fetch.mock.calls) {
    const headers = new Headers(options.headers)
    expect(headers.has('X-Clerk-User-Id'), url).toBe(false)
    expect(headers.get('Authorization'), url).toBe('Bearer test-session-token')

    if (typeof options.body === 'string') {
      expect(headers.get('Content-Type'), url).toBe('application/json')
      expect(JSON.parse(options.body), url).not.toHaveProperty('clerk_user_id')
    } else if (options.body) {
      expect(options.body.has('clerk_user_id'), url).toBe(false)
    }
  }
}

describe('Signed-in requests', () => {
  let srcDescriptor

  beforeEach(() => {
    vi.stubEnv('VITE_DEV_AUTH_USER_ID', '')
    window.history.replaceState({}, '', '/')
    globalThis.fetch = vi.fn((url) => {
      const { pathname } = new URL(url)
      let data = {}
      if (pathname === '/api/feed/') data = { items: [post] }
      if (pathname === '/api/auth/me/') data = { is_admin: true }
      if (pathname === '/api/videos/search/') data = { items: [] }
      if (pathname === '/api/videos/v1/') data = { video: post }
      if (pathname === '/api/videos/v1/comments/') data = { items: [comment] }
      if (pathname === '/api/videos/upload-url/') data = { video: { id: 'v2' } }
      return Promise.resolve({ ok: true, json: async () => data })
    })
    // jsdom cannot read a video file; report it unreadable at once so the
    // upload carries on (as in uploadVisibility.test.jsx).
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
    cleanup()
    Object.defineProperty(HTMLMediaElement.prototype, 'src', srcDescriptor)
    vi.unstubAllEnvs()
    vi.restoreAllMocks()
    window.history.replaceState({}, '', '/')
  })

  it('send only the Bearer token while the app loads', async () => {
    render(<App />)

    expect(await screen.findByText(post.title)).toBeTruthy()
    expect(await screen.findByRole('button', { name: /^admin$/i })).toBeTruthy()

    expect(calls('/api/auth/bootstrap/', 'POST')).toHaveLength(1)
    expect(calls('/api/auth/me/')).toHaveLength(1)
    expect(calls('/api/feed/')).toHaveLength(1)
    expectTokenOnly()
  })

  it('send only the Bearer token from search, video detail, likes and comments', async () => {
    render(<App />)
    await screen.findByText(post.title)

    fireEvent.click(screen.getByRole('button', { name: /^search$/i }))
    fireEvent.change(screen.getByPlaceholderText(/freeway merge, near miss/i), { target: { value: 'brake' } })
    fireEvent.click(screen.getAllByRole('button', { name: /^search$/i })[1])
    await waitFor(() => expect(calls('/api/videos/search/')).toHaveLength(1))

    fireEvent.click(screen.getByRole('button', { name: /^feed$/i }))
    fireEvent.click(screen.getByRole('button', { name: /^like · /i }))
    await waitFor(() => expect(calls('/api/videos/v1/like/', 'POST')).toHaveLength(1))

    fireEvent.click(screen.getByRole('button', { name: post.title }))
    const commentNode = (await screen.findByText(comment.text)).closest('article')
    expect(calls('/api/videos/v1/')).toHaveLength(1)
    expect(calls('/api/videos/v1/comments/')).toHaveLength(1)

    fireEvent.click(within(commentNode).getByRole('button', { name: /^like · /i }))
    await waitFor(() => expect(calls('/api/videos/comments/c1/like/', 'POST')).toHaveLength(1))

    fireEvent.change(screen.getByPlaceholderText('Add a comment...'), { target: { value: 'Wow' } })
    fireEvent.click(screen.getByRole('button', { name: 'Post comment' }))
    await waitFor(() => expect(calls('/api/videos/v1/')).toHaveLength(2))
    // The refetch after commenting must still not count as a view.
    expect(calls('/api/videos/v1/')[1][1].headers['X-Skip-View-Count']).toBe('1')

    fireEvent.click(within(commentNode).getByRole('button', { name: 'Reply' }))
    fireEvent.submit(within(commentNode).getByRole('textbox').closest('form'))
    await waitFor(() => expect(calls('/api/videos/v1/comments/', 'POST')).toHaveLength(2))

    expectTokenOnly()
  })

  it('send only the Bearer token from the admin tools', async () => {
    render(<App />)
    fireEvent.click(await screen.findByRole('button', { name: /^admin$/i }))

    const commentNode = (await screen.findByText(comment.text)).closest('article')
    fireEvent.click(screen.getByRole('button', { name: '+1 more' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save tags' }))
    await waitFor(() => expect(calls('/api/videos/admin/videos/v1/tags/', 'PATCH')).toHaveLength(1))

    fireEvent.click(within(commentNode).getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(calls('/api/videos/admin/comments/c1/', 'DELETE')).toHaveLength(1))

    fireEvent.click(screen.getByRole('button', { name: 'Delete post' }))
    await waitFor(() => expect(calls('/api/videos/admin/videos/v1/', 'DELETE')).toHaveLength(1))

    expectTokenOnly()
  })

  it('send only the Bearer token when uploading', async () => {
    render(<App />)
    await screen.findByText(post.title)

    fireEvent.click(screen.getAllByRole('button', { name: /post video/i })[0])
    const fileInput = document.querySelector('input[type="file"]')
    fireEvent.change(fileInput, { target: { files: [new File(['x'], 'dash.mov', { type: 'video/quicktime' })] } })
    fireEvent.click(screen.getByRole('button', { name: 'Upload' }))

    await waitFor(() => expect(calls('/api/videos/upload/', 'POST')).toHaveLength(1))
    expect(calls('/api/videos/upload-url/', 'POST')).toHaveLength(1)

    expectTokenOnly()
  })
})
