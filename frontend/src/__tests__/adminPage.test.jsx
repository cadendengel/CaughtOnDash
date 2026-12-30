import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from '@testing-library/react'

import { AdminPage } from '../admin/AdminPage'
import { useAdminPosts } from '../admin/useAdminPosts'

afterEach(() => {
  cleanup()
})

const API = 'http://api.test'
const NOW = Date.parse('2026-12-16T12:00:00Z')
const okJson = (body) => ({ ok: true, status: 200, json: async () => body })

// A row saved by an older version: no tags, counts, duration or author.
const OLD_POST = { id: 'p1', title: 'Old upload', created_at: '2026-01-01T00:00:00Z' }

// A stand-in for the useComments return value (the shape CommentNode reads,
// plus what the admin list and useAdminPosts use).
const fakeComments = (overrides = {}) => ({
  isAdmin: true,
  commentsByPostId: {},
  commentsErrorByPostId: {},
  loadingCommentsByPostId: {},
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
  loadComments: vi.fn(async () => {}),
  removeVideo: vi.fn(),
  ...overrides,
})

// Holds posts and the tag expansion the way App does and calls the real hook.
function Harness({ initialPosts, authFetch, loadFeed, comments, closeDetail, setCurrentVideo, currentVideoId }) {
  const [posts, setPosts] = useState(initialPosts)
  const [tagsExpandedByPostId, setTagsExpandedByPostId] = useState({})
  const adminPosts = useAdminPosts({
    authFetch,
    apiBase: API,
    isAdmin: true,
    userId: 'test-admin',
    comments,
    loadFeed,
    setPosts,
    setCurrentVideo,
    currentVideoId,
    closeDetail,
  })

  return (
    <AdminPage
      posts={posts}
      now={NOW}
      comments={comments}
      adminPosts={adminPosts}
      tagsExpandedByPostId={tagsExpandedByPostId}
      onToggleTags={(id) => setTagsExpandedByPostId((current) => ({ ...current, [id]: !current[id] }))}
      onOpenDetail={vi.fn()}
      moderation={{ counts: { total: 0 }, groups: {} }}
      moderationError=""
      onRetryAnalysis={vi.fn()}
      onDecideModeration={vi.fn()}
      busyById={{}}
      allVideos={null}
      allVideosError=""
      allVideosLoading={false}
      allVideosSort={{ key: 'created_at', direction: 'desc' }}
      onSortAllVideos={vi.fn()}
    />
  )
}

const setup = ({
  posts = [OLD_POST],
  authFetch = vi.fn(async () => okJson({})),
  currentVideoId = null,
  comments = fakeComments(),
} = {}) => {
  const props = {
    initialPosts: posts,
    authFetch,
    loadFeed: vi.fn(async () => []),
    comments,
    closeDetail: vi.fn(),
    setCurrentVideo: vi.fn(),
    currentVideoId,
  }
  const view = render(<Harness {...props} />)
  return { ...view, ...props }
}

const editor = () => screen.getByText('Edit tags').parentElement.parentElement

describe('AdminPage', () => {
  it('shows the heading and the empty state with no posts', () => {
    setup({ posts: [] })

    expect(screen.getByRole('heading', { name: 'Admin' })).toBeTruthy()
    expect(screen.getByText('No posts available')).toBeTruthy()
  })

  it('renders a post saved with only id, title and created_at', () => {
    setup()

    expect(screen.getByText('Old upload')).toBeTruthy()
    for (const text of ['Duration unavailable', '0 views', '0 likes', '0 comments', 'No tags yet', 'No comments yet.']) {
      expect(screen.getByText(text)).toBeTruthy()
    }
    expect(screen.getByRole('button', { name: 'Add tags' })).toBeTruthy()
    expect(screen.queryByText('No posts available')).toBeNull()
  })

  it.each([
    [0, ['0 views', '0 likes', '0 comments']],
    [1, ['1 view', '1 like', '1 comment']],
    [2, ['2 views', '2 likes', '2 comments']],
    [null, ['0 views', '0 likes', '0 comments']],
  ])('words the counts of a post for a count of %s', (count, texts) => {
    setup({ posts: [{ ...OLD_POST, views: count, likes_count: count, comments_count: count }] })

    for (const text of texts) {
      expect(screen.getByText(text)).toBeTruthy()
    }
  })

  it('adds, removes and saves tags with one PATCH', async () => {
    let resolvePatch
    const authFetch = vi.fn(
      () =>
        new Promise((resolve) => {
          resolvePatch = resolve
        }),
    )
    setup({ authFetch })

    fireEvent.click(screen.getByRole('button', { name: 'Add tags' }))
    expect(screen.getByText('Edit tags')).toBeTruthy()

    const input = screen.getByPlaceholderText('Add an admin tag')
    fireEvent.change(input, { target: { value: 'night' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(within(editor()).getByText('night')).toBeTruthy()
    expect(input.value).toBe('')

    fireEvent.click(within(editor()).getByRole('button', { name: '×' }))
    expect(within(editor()).queryByText('night')).toBeNull()

    fireEvent.change(input, { target: { value: 'night' } })
    fireEvent.click(within(editor()).getByRole('button', { name: 'Add' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save tags' }))

    const saving = screen.getByRole('button', { name: 'Saving...' })
    expect(saving.disabled).toBe(true)
    fireEvent.click(saving)

    expect(authFetch).toHaveBeenCalledTimes(1)
    const [url, init] = authFetch.mock.calls[0]
    expect(url).toBe(`${API}/api/videos/admin/videos/p1/tags/`)
    expect(init.method).toBe('PATCH')
    const body = JSON.parse(init.body)
    expect(Object.keys(body)).toEqual(['tags'])
    expect(body.tags.map((tag) => tag.text)).toEqual(['night'])

    await act(async () => {
      resolvePatch(okJson({ video: { id: 'p1', tags: [{ text: 'night', source: 'admin' }] } }))
    })

    await screen.findByRole('button', { name: 'Save tags' })
    expect(authFetch).toHaveBeenCalledTimes(1)
  })

  it('deletes a post, drops its comments and reloads the feed', async () => {
    const { authFetch, loadFeed, comments, closeDetail } = setup()

    fireEvent.click(screen.getByRole('button', { name: 'Delete post' }))

    await screen.findByText('No posts available')
    expect(authFetch).toHaveBeenCalledWith(`${API}/api/videos/admin/videos/p1/`, { method: 'DELETE' })
    expect(comments.removeVideo).toHaveBeenCalledWith('p1')
    expect(loadFeed).toHaveBeenCalledTimes(1)
    expect(closeDetail).not.toHaveBeenCalled()
  })

  it('closes the detail when the deleted post is the open video', async () => {
    const { closeDetail } = setup({ currentVideoId: 'p1' })

    fireEvent.click(screen.getByRole('button', { name: 'Delete post' }))

    await waitFor(() => expect(closeDetail).toHaveBeenCalledTimes(1))
  })

  describe('action errors', () => {
    const SAVE_ERROR = 'Could not save tags. Please try again.'
    const DELETE_ERROR = 'Could not delete this post. Please try again.'
    const failures = [
      ['answers with an error status', (status) => vi.fn(async () => ({ ok: false, status }))],
      ['rejects', () => vi.fn(async () => { throw new Error('offline') })],
    ]

    const addNightTag = () => {
      fireEvent.click(screen.getByRole('button', { name: 'Add tags' }))
      const input = screen.getByPlaceholderText('Add an admin tag')
      fireEvent.change(input, { target: { value: 'night' } })
      fireEvent.keyDown(input, { key: 'Enter' })
    }

    it.each(failures)('shows an error and keeps the tag edits when the save %s', async (_name, makeFetch) => {
      setup({ authFetch: makeFetch(500) })
      addNightTag()

      fireEvent.click(screen.getByRole('button', { name: 'Save tags' }))

      const alert = await screen.findByRole('alert')
      expect(alert.textContent).toBe(SAVE_ERROR)
      expect(screen.getByRole('button', { name: 'Save tags' }).disabled).toBe(false)
      expect(within(editor()).getByText('night')).toBeTruthy()
    })

    it.each(failures)('shows an error and keeps the post when the delete %s', async (_name, makeFetch) => {
      const { loadFeed, comments } = setup({ authFetch: makeFetch(502) })

      fireEvent.click(screen.getByRole('button', { name: 'Delete post' }))

      const alert = await screen.findByRole('alert')
      expect(alert.textContent).toBe(DELETE_ERROR)
      expect(screen.getByText('Old upload')).toBeTruthy()
      expect(loadFeed).not.toHaveBeenCalled()
      expect(comments.removeVideo).not.toHaveBeenCalled()
    })

    it('shows the error only on the post that failed', async () => {
      const posts = [OLD_POST, { id: 'p2', title: 'Second upload', created_at: '2026-01-02T00:00:00Z' }]
      const authFetch = vi.fn(async () => ({ ok: false, status: 502 }))
      const { container } = setup({ posts, authFetch })
      const [first, second] = container.querySelectorAll('article')

      fireEvent.click(within(first).getByRole('button', { name: 'Delete post' }))

      await within(first).findByRole('alert')
      expect(screen.getAllByRole('alert')).toHaveLength(1)
      expect(within(second).queryByRole('alert')).toBeNull()
    })

    it('puts the error between the Delete post row and the comments panel', async () => {
      setup({ authFetch: vi.fn(async () => ({ ok: false, status: 502 })) })

      fireEvent.click(screen.getByRole('button', { name: 'Delete post' }))

      const alert = await screen.findByRole('alert')
      const row = screen.getByRole('button', { name: 'Delete post' }).parentElement
      expect(row.nextElementSibling).toBe(alert)
      expect(alert.nextElementSibling.textContent).toContain('No comments yet.')
    })

    it('clears a save error while the retry is pending and after it succeeds', async () => {
      let resolvePatch
      const authFetch = vi
        .fn()
        .mockResolvedValueOnce({ ok: false, status: 500 })
        .mockImplementationOnce(() => new Promise((resolve) => { resolvePatch = resolve }))
      setup({ authFetch })
      addNightTag()

      fireEvent.click(screen.getByRole('button', { name: 'Save tags' }))
      await screen.findByRole('alert')

      fireEvent.click(screen.getByRole('button', { name: 'Save tags' }))
      expect(screen.queryByRole('alert')).toBeNull()

      await act(async () => {
        resolvePatch(okJson({ video: { id: 'p1', tags: [{ text: 'night', source: 'admin' }] } }))
      })
      await screen.findByRole('button', { name: 'Save tags' })
      expect(screen.queryByRole('alert')).toBeNull()
    })

    it('clears a delete error on retry and removes the post when the retry succeeds', async () => {
      let resolveDelete
      const authFetch = vi
        .fn()
        .mockResolvedValueOnce({ ok: false, status: 502 })
        .mockImplementationOnce(() => new Promise((resolve) => { resolveDelete = resolve }))
      setup({ authFetch })

      fireEvent.click(screen.getByRole('button', { name: 'Delete post' }))
      await screen.findByRole('alert')

      fireEvent.click(screen.getByRole('button', { name: 'Delete post' }))
      expect(screen.queryByRole('alert')).toBeNull()

      await act(async () => {
        resolveDelete(okJson({}))
      })
      await screen.findByText('No posts available')
      expect(screen.queryByRole('alert')).toBeNull()
    })

    it('shows no error after a successful save or delete', async () => {
      const authFetch = vi.fn(async () => okJson({ video: { id: 'p1', tags: [{ text: 'night', source: 'admin' }] } }))
      const { loadFeed } = setup({ authFetch })
      expect(screen.queryByRole('alert')).toBeNull()
      addNightTag()

      fireEvent.click(screen.getByRole('button', { name: 'Save tags' }))
      await waitFor(() => expect(authFetch).toHaveBeenCalledTimes(1))
      await screen.findByRole('button', { name: 'Save tags' })
      expect(screen.queryByRole('alert')).toBeNull()

      fireEvent.click(screen.getByRole('button', { name: 'Delete post' }))
      await waitFor(() => expect(loadFeed).toHaveBeenCalledTimes(1))
      expect(screen.queryByRole('alert')).toBeNull()
    })
  })

  // jsdom does no layout, so this checks the class that stops the page's grid
  // column growing to the all-videos table's width.
  it('keeps the page column from growing past the screen', () => {
    setup()

    const page = screen.getByRole('heading', { name: 'Admin' }).closest('section')
    expect(page.className.split(' ')).toContain('grid-cols-1')
  })

  it('wraps a file-name title instead of letting it widen the card', () => {
    const title = '20261216_142233_front_camera_export_final_version_highway_12.mp4'
    const { container } = setup({ posts: [{ ...OLD_POST, title }] })

    expect(screen.getByRole('button', { name: title }).className.split(' ')).toContain('wrap-anywhere')
    expect(container.querySelector('article').className.split(' ')).toContain('grid-cols-1')
  })

  it('wraps a one-word poster name instead of letting it widen the card', () => {
    const name = `Night_drive_${'x'.repeat(90)}`
    setup({ posts: [{ ...OLD_POST, display_name: name, username: name }] })

    for (const text of [name, `@${name}`]) {
      expect(screen.getByText(text).parentElement.className.split(' ')).toContain('wrap-anywhere')
    }
    // The time beside the name keeps its one line.
    expect(screen.getByText(name).parentElement.nextElementSibling.className.split(' ')).toContain('shrink-0')
  })

  it('shows the load error only on the post whose comments failed, and retries just that post', () => {
    const comments = fakeComments({ commentsErrorByPostId: { p1: true } })
    const { container } = setup({
      posts: [OLD_POST, { id: 'p2', title: 'Second upload', created_at: '2026-01-02T00:00:00Z' }],
      comments,
    })

    const [first, second] = container.querySelectorAll('article')
    expect(within(first).getByRole('alert').textContent).toBe('Couldn’t load comments.')
    expect(within(first).queryByText('No comments yet.')).toBeNull()
    expect(within(second).queryByRole('alert')).toBeNull()
    expect(within(second).queryByRole('button', { name: 'Try again' })).toBeNull()
    expect(within(second).getByText('No comments yet.')).toBeTruthy()

    fireEvent.click(within(first).getByRole('button', { name: 'Try again' }))
    expect(comments.loadComments).toHaveBeenCalledTimes(1)
    expect(comments.loadComments).toHaveBeenCalledWith('p1')
  })

  it('keeps loaded comments below the error, and shows no error while loading or after an empty load', () => {
    const failed = fakeComments({
      commentsErrorByPostId: { p1: true },
      commentsByPostId: { p1: [{ id: 'c1', text: 'Still here', username: 'alice' }] },
    })
    const first = setup({ comments: failed })
    expect(screen.getByRole('alert')).toBeTruthy()
    expect(screen.getByText('Still here')).toBeTruthy()
    first.unmount()

    const loading = setup({
      comments: fakeComments({ commentsErrorByPostId: { p1: true }, loadingCommentsByPostId: { p1: true } }),
    })
    expect(screen.getByText('Loading comments...')).toBeTruthy()
    expect(screen.queryByRole('alert')).toBeNull()
    loading.unmount()

    setup({ comments: fakeComments({ commentsByPostId: { p1: [] }, commentsErrorByPostId: { p1: false } }) })
    expect(screen.getByText('No comments yet.')).toBeTruthy()
    expect(screen.queryByRole('alert')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull()
  })

  it('keeps the narrow-screen padding on the card and its comment panel', () => {
    const { container } = setup()

    const cards = container.querySelectorAll('article')
    expect(cards).toHaveLength(1)
    for (const card of cards) {
      expect(card.className).toContain('max-[640px]:p-5')
      expect(within(card).getByText('No comments yet.').parentElement.className).toContain('max-[640px]:p-3')
    }
  })
})

describe('useAdminPosts', () => {
  const hookProps = (overrides = {}) => ({
    authFetch: vi.fn(async () => okJson({})),
    apiBase: API,
    isAdmin: true,
    userId: 'test-admin',
    comments: fakeComments(),
    loadFeed: vi.fn(async () => []),
    setPosts: vi.fn(),
    setCurrentVideo: vi.fn(),
    currentVideoId: null,
    closeDetail: vi.fn(),
    ...overrides,
  })

  it('sends nothing when a non-admin deletes or saves', async () => {
    const props = hookProps({ isAdmin: false })
    const { result } = renderHook(() => useAdminPosts(props))

    await act(async () => {
      await result.current.deleteAdminVideo('p1')
      await result.current.saveAdminTags('p1')
    })

    expect(props.authFetch).not.toHaveBeenCalled()
    expect(props.setPosts).not.toHaveBeenCalled()
    expect(result.current.adminErrorByPostId).toEqual({})
  })

  it('loadAdminOverview clears the error messages', async () => {
    const props = hookProps({ authFetch: vi.fn(async () => ({ ok: false, status: 500 })) })
    const { result } = renderHook(() => useAdminPosts(props))
    expect(result.current.adminErrorByPostId).toEqual({})

    await act(async () => {
      await result.current.deleteAdminVideo('p1')
      await result.current.saveAdminTags('p2')
    })
    expect(result.current.adminErrorByPostId).toEqual({
      p1: 'Could not delete this post. Please try again.',
      p2: 'Could not save tags. Please try again.',
    })

    await act(async () => {
      await result.current.loadAdminOverview()
    })
    expect(result.current.adminErrorByPostId).toEqual({})
  })

  it('loadAdminOverview seeds the tag edits from the feed and loads each post\'s comments', async () => {
    const props = hookProps({
      loadFeed: vi.fn(async () => [{ id: 'p1', tags: ['rain'] }, { id: 'p2' }]),
    })
    const { result } = renderHook(() => useAdminPosts(props))

    await act(async () => {
      await result.current.loadAdminOverview()
    })

    expect(result.current.adminTagEditsByPostId.p1.map((tag) => tag.text)).toEqual(['rain'])
    expect(result.current.adminTagEditsByPostId.p2).toEqual([])
    expect(result.current.adminTagDraftsByPostId).toEqual({ p1: '', p2: '' })
    expect(props.comments.loadComments.mock.calls.map(([id]) => id)).toEqual(['p1', 'p2'])
  })

  it('saving tags updates the post and the open video', async () => {
    const props = hookProps({
      authFetch: vi.fn(async () => okJson({ video: { id: 'p1', tags: [{ text: 'rain', source: 'admin' }] } })),
    })
    const { result } = renderHook(() => useAdminPosts(props))

    await act(async () => {
      await result.current.saveAdminTags('p1')
    })

    const [postsUpdater] = props.setPosts.mock.calls[0]
    expect(postsUpdater([{ id: 'p1', title: 'A' }, { id: 'p2' }])).toEqual([
      { id: 'p1', title: 'A', tags: [{ text: 'rain', source: 'admin' }] },
      { id: 'p2' },
    ])
    const [videoUpdater] = props.setCurrentVideo.mock.calls[0]
    expect(videoUpdater({ id: 'p1' }).tags).toEqual([{ text: 'rain', source: 'admin' }])
    expect(videoUpdater({ id: 'p9' })).toEqual({ id: 'p9' })
    expect(videoUpdater(null)).toBeNull()
  })
})
