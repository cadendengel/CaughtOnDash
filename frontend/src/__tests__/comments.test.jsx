import { describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, renderHook, screen } from '@testing-library/react'

import { CommentNode } from '../comments/CommentNode'
import { useComments } from '../comments/useComments'
import { COMMENT_STYLES } from '../ui'

const API = 'http://api.test'
const identityPayload = {
  clerk_user_id: 'user_1',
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
    useComments({ authFetch, apiBase: API, identityPayload, userId: 'user_1', isAdmin, onChanged }),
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
  it('loads a video’s comments with the user header', async () => {
    const authFetch = vi.fn(async () => okJson({ items: [{ id: 'c1', text: 'Hi' }] }))
    const { result } = setup({ authFetch })
    await act(() => result.current.loadComments('v1'))
    expect(authFetch).toHaveBeenCalledWith(`${API}/api/videos/v1/comments/`, {
      headers: { 'X-Clerk-User-Id': 'user_1' },
    })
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
    expect(authFetch.mock.calls[0][1].headers).toEqual({ 'X-Clerk-User-Id': 'user_1' })
  })

  it('drops a removed video’s comments', async () => {
    const authFetch = vi.fn(async () => okJson({ items: [{ id: 'c1' }] }))
    const { result } = setup({ authFetch })
    await act(() => result.current.loadComments('v1'))
    act(() => result.current.removeVideo('v1'))
    expect(result.current.commentsByPostId.v1).toBeUndefined()
  })
})
