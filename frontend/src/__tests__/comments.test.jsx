import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, renderHook, screen } from '@testing-library/react'

import App from '../App'
import { CommentNode } from '../comments/CommentNode'
import { useComments } from '../comments/useComments'
import { COMMENT_STYLES } from '../ui'

// Only App (the Admin-list test at the end) reads Clerk; the hook tests do not.
vi.mock('@clerk/react', () => {
  const getToken = async () => 'test-session-token'
  return {
    SignIn: () => null,
    UserButton: () => <div data-testid="userbutton" />,
    useUser: () => ({
      isLoaded: true,
      isSignedIn: true,
      user: { id: 'test-admin', firstName: 'Test', emailAddresses: [], username: 'admin', imageUrl: '' },
    }),
    useAuth: () => ({ getToken }),
  }
})

const API = 'http://api.test'
const identityPayload = {
  email: 'me@example.com',
  username: 'me',
  display_name: 'Me',
  avatar_url: '',
}
const event = () => ({ preventDefault: vi.fn() })
const okJson = (body) => ({ ok: true, status: 200, json: async () => body })

const setup = ({ isAdmin = false, authFetch = vi.fn(async () => okJson({ items: [] })) } = {}) => {
  const onChanged = vi.fn().mockResolvedValue()
  const hook = renderHook(() =>
    useComments({ authFetch, apiBase: API, identityPayload, isAdmin, onChanged }),
  )
  return { ...hook, authFetch, onChanged }
}

// A stand-in for the hook's return value, for rendering CommentNode alone.
const fakeComments = (overrides = {}) => ({
  isAdmin: false,
  commentLikeLoadingByCommentId: {},
  replyComposerOpenByCommentId: {},
  replyDraftsByCommentId: {},
  replyLoadingByCommentId: {},
  toggleCommentLike: vi.fn(),
  openReplyComposer: vi.fn(),
  closeReplyComposer: vi.fn(),
  setReplyDraft: vi.fn(),
  submitReply: vi.fn(),
  deleteComment: vi.fn(),
  ...overrides,
})

const NOW = Date.parse('2026-12-16T12:00:00Z')

describe('CommentNode', () => {
  it('renders a comment with its reply and both handles', () => {
    const comment = {
      id: 'c1',
      text: 'Great dashcam',
      username: 'alice',
      display_name: 'Alice',
      likes_count: 2,
      created_at: '2026-12-16T11:00:00Z',
      replies: [{ id: 'r1', text: 'Thanks!', username: 'bob', likes_count: 0 }],
    }
    render(<CommentNode comment={comment} videoId="v1" comments={fakeComments()} now={NOW} />)
    expect(screen.getByText('Great dashcam')).toBeTruthy()
    expect(screen.getByText('Thanks!')).toBeTruthy()
    expect(screen.getByText('@alice')).toBeTruthy()
    expect(screen.getByText('@bob')).toBeTruthy()
    // Only the top-level comment offers Reply.
    expect(screen.getAllByRole('button', { name: 'Reply' })).toHaveLength(1)
  })

  it('renders an old comment with no username, counts or replies', () => {
    render(<CommentNode comment={{ id: 'c1', text: 'Old one' }} videoId="v1" comments={fakeComments()} now={NOW} />)
    expect(screen.getByText('@dash_user')).toBeTruthy()
    expect(screen.getByText('Dash User')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Like · 0' })).toBeTruthy()
  })

  it('shows Delete only with showAdminActions for an admin, and uses the admin styles', () => {
    const comments = fakeComments({ isAdmin: true })
    const comment = { id: 'c1', text: 'Remove me', username: 'alice' }
    const { container, unmount } = render(
      <CommentNode comment={comment} videoId="v1" showAdminActions comments={comments} now={NOW} />,
    )
    expect(container.querySelector('article').className).toContain(COMMENT_STYLES.admin.card)
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
    expect(comments.deleteComment).toHaveBeenCalledWith('v1', 'c1')
    unmount()

    const detail = render(<CommentNode comment={comment} videoId="v1" comments={comments} now={NOW} />)
    expect(detail.container.querySelector('article').className).toContain(COMMENT_STYLES.detail.card)
    expect(screen.queryByRole('button', { name: 'Delete' })).toBe(null)
  })

  // jsdom does no layout, so this checks the classes that let long words break.
  it.each([
    ['video page', false],
    ['admin list', true],
  ])('wraps a long one-word author and text on the %s', (_, showAdminActions) => {
    const name = `Night_drive_${'x'.repeat(90)}`
    const author = { username: name, display_name: name }
    const comment = {
      id: 'c1',
      text: 'a'.repeat(102),
      ...author,
      replies: [{ id: 'r1', text: 'b'.repeat(102), ...author }],
    }
    render(
      <CommentNode comment={comment} videoId="v1" showAdminActions={showAdminActions} comments={fakeComments()} now={NOW} />,
    )
    const names = screen.getAllByText(name)
    expect(names).toHaveLength(2)
    for (const element of names) {
      expect(element.parentElement.classList.contains('wrap-anywhere')).toBe(true)
      expect(element.parentElement.classList.contains('min-w-0')).toBe(true)
    }
    for (const text of [comment.text, comment.replies[0].text]) {
      expect(screen.getByText(text).classList.contains('wrap-anywhere')).toBe(true)
    }
  })

  it('wires Like, Reply and the open composer to the hook', () => {
    const comments = fakeComments({
      replyComposerOpenByCommentId: { c1: true },
      replyDraftsByCommentId: { c1: '@alice ' },
    })
    render(<CommentNode comment={{ id: 'c1', text: 'Hi', username: 'alice' }} videoId="v1" comments={comments} now={NOW} />)
    fireEvent.click(screen.getByRole('button', { name: 'Like · 0' }))
    expect(comments.toggleCommentLike).toHaveBeenCalledWith('v1', 'c1')
    fireEvent.click(screen.getAllByRole('button', { name: 'Reply' })[0])
    expect(comments.openReplyComposer).toHaveBeenCalledWith('c1', 'alice')
    const box = screen.getByPlaceholderText('Reply to @alice')
    expect(box.value).toBe('@alice ')
    fireEvent.change(box, { target: { value: '@alice yes' } })
    expect(comments.setReplyDraft).toHaveBeenCalledWith('c1', '@alice yes')
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(comments.closeReplyComposer).toHaveBeenCalledWith('c1')
  })
})

describe('useComments', () => {
  it('loads a video’s comments with no identity header', async () => {
    const authFetch = vi.fn(async () => okJson({ items: [{ id: 'c1', text: 'Hi' }] }))
    const { result } = setup({ authFetch })
    await act(() => result.current.loadComments('v1'))
    expect(authFetch).toHaveBeenCalledWith(`${API}/api/videos/v1/comments/`)
    expect(result.current.commentsByPostId.v1).toEqual([{ id: 'c1', text: 'Hi' }])
    expect(result.current.loadingCommentsByPostId.v1).toBe(false)
  })

  it('posts a comment, clears the draft and calls onChanged', async () => {
    const authFetch = vi.fn(async () => okJson({ comment: { id: 'c9' } }))
    const { result, onChanged } = setup({ authFetch })
    act(() => result.current.setCommentDraft('v1', 'Nice clip'))
    const e = event()
    await act(() => result.current.submitComment('v1', e))

    expect(e.preventDefault).toHaveBeenCalled()
    expect(authFetch).toHaveBeenCalledTimes(1)
    const [url, options] = authFetch.mock.calls[0]
    expect(url).toBe(`${API}/api/videos/v1/comments/`)
    expect(options.method).toBe('POST')
    expect(options.headers).toEqual({ 'Content-Type': 'application/json' })
    expect(JSON.parse(options.body)).toEqual({ ...identityPayload, text: 'Nice clip' })
    expect(result.current.commentDraftsByPostId.v1).toBe('')
    expect(onChanged).toHaveBeenCalledWith('v1')
    expect(result.current.commentLoadingByPostId.v1).toBe(false)
  })

  it('sends nothing for a blank draft', async () => {
    const { result, authFetch, onChanged } = setup()
    await act(() => result.current.submitComment('v1', event()))
    act(() => result.current.setCommentDraft('v1', '   '))
    await act(() => result.current.submitComment('v1', event()))
    expect(authFetch).not.toHaveBeenCalled()
    expect(onChanged).not.toHaveBeenCalled()
  })

  it('keeps the draft and unlocks the button when the post fails', async () => {
    const authFetch = vi.fn(async () => ({ ok: false, status: 500, json: async () => ({}) }))
    const { result, onChanged } = setup({ authFetch })
    act(() => result.current.setCommentDraft('v1', 'Nice clip'))
    await act(() => result.current.submitComment('v1', event()))
    expect(authFetch).toHaveBeenCalledTimes(1)
    expect(result.current.commentDraftsByPostId.v1).toBe('Nice clip')
    expect(result.current.commentLoadingByPostId.v1).toBe(false)
    expect(onChanged).not.toHaveBeenCalled()
  })

  it('pre-fills the reply composer and never overwrites a typed draft', () => {
    const { result } = setup()
    act(() => result.current.openReplyComposer('c1', 'alice'))
    expect(result.current.replyComposerOpenByCommentId.c1).toBe(true)
    expect(result.current.replyDraftsByCommentId.c1).toBe('@alice ')
    act(() => result.current.setReplyDraft('c1', 'my words'))
    act(() => result.current.closeReplyComposer('c1'))
    act(() => result.current.openReplyComposer('c1', 'alice'))
    expect(result.current.replyDraftsByCommentId.c1).toBe('my words')
  })

  it('posts a reply with parent_comment_id, closes the composer and calls onChanged', async () => {
    const authFetch = vi.fn(async () => okJson({ comment: { id: 'r1' } }))
    const { result, onChanged } = setup({ authFetch })
    act(() => result.current.openReplyComposer('c1', ''))
    act(() => result.current.setReplyDraft('c1', 'Agreed'))
    await act(() => result.current.submitReply('v1', { id: 'c1' }, event()))

    expect(authFetch).toHaveBeenCalledTimes(1)
    const [url, options] = authFetch.mock.calls[0]
    expect(url).toBe(`${API}/api/videos/v1/comments/`)
    expect(options.method).toBe('POST')
    expect(JSON.parse(options.body)).toEqual({ ...identityPayload, text: 'Agreed', parent_comment_id: 'c1' })
    expect(result.current.replyComposerOpenByCommentId.c1).toBe(false)
    expect(result.current.replyDraftsByCommentId.c1).toBe('')
    expect(result.current.replyLoadingByCommentId.c1).toBe(false)
    expect(onChanged).toHaveBeenCalledWith('v1')
  })

  it('likes a reply inside the tree', async () => {
    const authFetch = vi.fn(async (url) =>
      url.endsWith('/like/')
        ? okJson({ comment: { likes_count: 3, liked: true } })
        : okJson({ items: [{ id: 'c1', likes_count: 0, replies: [{ id: 'r1', likes_count: 2 }] }] }),
    )
    const { result } = setup({ authFetch })
    await act(() => result.current.loadComments('v1'))
    await act(() => result.current.toggleCommentLike('v1', 'r1'))

    const likeCall = authFetch.mock.calls[1]
    expect(likeCall[0]).toBe(`${API}/api/videos/comments/r1/like/`)
    expect(likeCall[1]).toEqual({
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(identityPayload),
    })
    const [top] = result.current.commentsByPostId.v1
    expect(top.likes_count).toBe(0)
    expect(top.replies[0]).toEqual({ id: 'r1', likes_count: 3, liked: true })
    expect(result.current.commentLikeLoadingByCommentId.r1).toBe(false)
  })

  it('makes no request when a non-admin deletes', async () => {
    const { result, authFetch, onChanged } = setup({ isAdmin: false })
    await act(() => result.current.deleteComment('v1', 'c1'))
    expect(authFetch).not.toHaveBeenCalled()
    expect(onChanged).not.toHaveBeenCalled()
  })

  it('deletes as an admin, reloads the comments, then calls onChanged', async () => {
    const order = []
    const authFetch = vi.fn(async (url, options = {}) => {
      order.push(`${options.method || 'GET'} ${url}`)
      return okJson({ items: [] })
    })
    const { result, onChanged } = setup({ isAdmin: true, authFetch })
    onChanged.mockImplementation(async (videoId) => {
      order.push(`onChanged ${videoId}`)
    })
    await act(() => result.current.deleteComment('v1', 'c1'))

    expect(order).toEqual([
      `DELETE ${API}/api/videos/admin/comments/c1/`,
      `GET ${API}/api/videos/v1/comments/`,
      'onChanged v1',
    ])
    expect(authFetch.mock.calls[0][1]).toEqual({ method: 'DELETE' })
  })

  describe('load failures', () => {
    const failing = { ok: false, status: 500, json: async () => ({}) }

    it.each([
      ['a non-OK response', async () => failing],
      ['a rejected request', async () => { throw new Error('offline') }],
      ['an unreadable body', async () => ({ ok: true, status: 200, json: async () => { throw new SyntaxError('bad json') } })],
    ])('flags the video after %s and keeps its earlier comments', async (_name, failure) => {
      const authFetch = vi.fn()
        .mockResolvedValueOnce(okJson({ items: [{ id: 'c1', text: 'Hi' }] }))
        .mockImplementationOnce(failure)
      const { result } = setup({ authFetch })
      await act(() => result.current.loadComments('v1'))
      expect(result.current.commentsErrorByPostId.v1).toBe(false)
      await act(() => result.current.loadComments('v1'))

      expect(result.current.commentsErrorByPostId.v1).toBe(true)
      expect(result.current.loadingCommentsByPostId.v1).toBe(false)
      expect(result.current.commentsErrorByPostId.v2).not.toBe(true)
      expect(result.current.commentsByPostId.v1).toEqual([{ id: 'c1', text: 'Hi' }])
    })

    it('starts with no errors', () => {
      const { result } = setup()
      expect(result.current.commentsErrorByPostId).toEqual({})
    })

    it('clears the error while a retry is pending, then loads the items; a failed retry flags it again', async () => {
      let release
      const authFetch = vi.fn()
        .mockResolvedValueOnce(failing)
        .mockImplementationOnce(() => new Promise((resolve) => { release = resolve }))
        .mockResolvedValueOnce(failing)
      const { result } = setup({ authFetch })
      await act(() => result.current.loadComments('v1'))
      expect(result.current.commentsErrorByPostId.v1).toBe(true)

      let pending
      act(() => { pending = result.current.loadComments('v1') })
      expect(result.current.commentsErrorByPostId.v1).toBe(false)
      expect(result.current.loadingCommentsByPostId.v1).toBe(true)
      await act(async () => {
        release(okJson({ items: [{ id: 'c1', text: 'Back' }] }))
        await pending
      })
      expect(result.current.commentsByPostId.v1).toEqual([{ id: 'c1', text: 'Back' }])
      expect(result.current.commentsErrorByPostId.v1).toBe(false)
      expect(result.current.loadingCommentsByPostId.v1).toBe(false)

      await act(() => result.current.loadComments('v1'))
      expect(result.current.commentsErrorByPostId.v1).toBe(true)
    })

    it('ignores a late failure from an older load of the same video', async () => {
      let failFirst
      const authFetch = vi.fn()
        .mockImplementationOnce(() => new Promise((_resolve, reject) => { failFirst = reject }))
        .mockResolvedValueOnce(okJson({ items: [{ id: 'c2', text: 'Newest' }] }))
      const { result } = setup({ authFetch })
      let first
      act(() => { first = result.current.loadComments('v1') })
      await act(() => result.current.loadComments('v1'))
      await act(async () => {
        failFirst(new Error('late'))
        await first
      })

      expect(result.current.commentsErrorByPostId.v1).toBe(false)
      expect(result.current.commentsByPostId.v1).toEqual([{ id: 'c2', text: 'Newest' }])
      expect(result.current.loadingCommentsByPostId.v1).toBe(false)
    })

    it('ignores a late success from an older load once a newer one has failed', async () => {
      let resolveFirst
      const authFetch = vi.fn()
        .mockImplementationOnce(() => new Promise((resolve) => { resolveFirst = resolve }))
        .mockResolvedValueOnce(failing)
      const { result } = setup({ authFetch })
      let first
      act(() => { first = result.current.loadComments('v1') })
      await act(() => result.current.loadComments('v1'))
      await act(async () => {
        resolveFirst(okJson({ items: [{ id: 'c1', text: 'Old' }] }))
        await first
      })

      expect(result.current.commentsErrorByPostId.v1).toBe(true)
      expect(result.current.commentsByPostId.v1).toBeUndefined()
    })

    it('does not let a load of one video change another', async () => {
      const authFetch = vi.fn()
        .mockResolvedValueOnce(failing)
        .mockResolvedValueOnce(okJson({ items: [] }))
      const { result } = setup({ authFetch })
      await act(() => result.current.loadComments('v1'))
      await act(() => result.current.loadComments('v2'))
      expect(result.current.commentsErrorByPostId.v1).toBe(true)
      expect(result.current.commentsErrorByPostId.v2).toBe(false)
    })

    it('drops a removed video’s error flag', async () => {
      const { result } = setup({ authFetch: vi.fn(async () => failing) })
      await act(() => result.current.loadComments('v1'))
      act(() => result.current.removeVideo('v1'))
      expect('v1' in result.current.commentsErrorByPostId).toBe(false)
    })
  })

  it('drops a removed video’s comments', async () => {
    const authFetch = vi.fn(async () => okJson({ items: [{ id: 'c1' }] }))
    const { result } = setup({ authFetch })
    await act(() => result.current.loadComments('v1'))
    act(() => result.current.removeVideo('v1'))
    expect(result.current.commentsByPostId.v1).toBeUndefined()
  })
})

describe('App: replying from the Admin list', () => {
  afterEach(() => {
    cleanup()
    vi.restoreAllMocks()
    window.history.pushState({}, '', '/')
  })

  // The Admin button only shows once App has awaited POST /api/auth/bootstrap/,
  // then read GET /api/auth/me/. Under a loaded full run that chain can take
  // longer than Testing Library's default 1000 ms, so the waits below are
  // explicit and the test has a timeout that fits them.
  it('reloads that video’s comments so the reply appears', async () => {
    const VIDEO = {
      id: 'v-1',
      video_id: 'v-1',
      title: 'Alpha backroad',
      state: 'done',
      state_label: 'Done',
      created_at: '2026-01-03T00:00:00Z',
    }
    const parent = { id: 'c1', text: 'Original comment', username: 'driver', replies: [] }
    let thread = [parent]
    let meRead = false
    const ok = (body) => Promise.resolve({ ok: true, status: 200, json: async () => body })
    globalThis.fetch = vi.fn((url, options = {}) => {
      const target = String(url)
      if (target.includes('/api/auth/me/')) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => {
            meRead = true
            return { is_admin: true }
          },
        })
      }
      if (target.includes('/api/videos/admin/all/')) return ok({ count: 1, total: 1, items: [VIDEO] })
      if (target.includes('/api/videos/admin/moderation/')) return ok({ counts: { total: 0 }, groups: {} })
      if (target.includes('/api/videos/v-1/comments/')) {
        if (options.method === 'POST') {
          const body = JSON.parse(options.body)
          thread = [{ ...parent, replies: [{ id: 'r1', text: body.text, username: 'admin' }] }]
          return ok({ comment: { id: 'r1' } })
        }
        return ok({ items: thread })
      }
      if (target.includes('/api/videos/v-1/')) return ok({ video: VIDEO })
      return ok({ items: [VIDEO] })
    })

    render(<App />)
    // Wait until the /api/auth/me/ answer has been read before looking for
    // the Admin button it unlocks.
    await vi.waitFor(() => expect(meRead).toBe(true), { timeout: 5000 })
    fireEvent.click(await screen.findByRole('button', { name: /^admin$/i }, { timeout: 5000 }))
    await screen.findByRole('heading', { name: 'Admin' }, { timeout: 5000 })
    await screen.findByText('Original comment', {}, { timeout: 5000 })

    fireEvent.click(screen.getByRole('button', { name: 'Reply' }))
    fireEvent.change(screen.getByPlaceholderText('Reply to @driver'), { target: { value: 'Admin reply' } })
    fireEvent.submit(screen.getByPlaceholderText('Reply to @driver').closest('form'))

    // Wait for the composer to close: React mirrors a textarea's value into
    // its text, so the draft itself would satisfy findByText.
    await vi.waitFor(
      () => expect(screen.queryByPlaceholderText('Reply to @driver')).toBeNull(),
      { timeout: 5000 },
    )
    expect(await screen.findByText('Admin reply', {}, { timeout: 5000 })).toBeTruthy()
    expect(screen.getByRole('heading', { name: 'Admin' })).toBeTruthy()
  }, 15000)
})
