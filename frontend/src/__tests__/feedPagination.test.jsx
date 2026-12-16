import { expect, vi, describe, it, afterEach } from 'vitest'
import { render, screen, fireEvent, act, waitFor } from '@testing-library/react'

vi.mock('@clerk/react', () => {
  return {
    SignIn: () => null,
    UserButton: () => <div data-testid="userbutton" />,
    useUser: () => ({ isLoaded: true, isSignedIn: true, user: { id: 'test-user', firstName: 'Test' } }),
    useAuth: () => ({ getToken: async () => 'test-session-token' }),
  }
})

import App from '../App'

const post = (id) => ({
  id,
  title: `Video ${id}`,
  tags: [],
  playback_url: '',
  owner_clerk_user_id: 'u1',
  created_at: new Date().toISOString(),
})

const okJson = (body) => Promise.resolve({ ok: true, json: async () => body })

// feedPage answers the first-page request, cursorPage(url, n) the n-th cursor request.
const mockFetch = ({ feedPage, cursorPage }) => {
  let cursorCalls = 0
  globalThis.fetch = vi.fn((url) => {
    const u = String(url)
    if (u.includes('/api/feed/') && u.includes('cursor=')) {
      cursorCalls += 1
      return cursorPage(u, cursorCalls)
    }
    if (u.includes('/api/feed/')) {
      return feedPage(u)
    }
    if (u.includes('/api/auth/me/')) {
      return okJson({ is_admin: false })
    }
    return okJson({})
  })
}

const feedUrls = () => globalThis.fetch.mock.calls.map(([url]) => String(url)).filter((u) => u.includes('/api/feed/'))
const cursorUrls = () => feedUrls().filter((u) => u.includes('cursor='))
const titles = () => screen.queryAllByText(/^Video [A-Z]$/).map((node) => node.textContent)
const loadMoreButton = () => screen.queryByRole('button', { name: 'Load more' })

describe('Feed pagination', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('shows every video and no Load more when next_cursor is null', async () => {
    mockFetch({
      feedPage: () => okJson({ items: [post('A'), post('B'), post('C')], next_cursor: null }),
      cursorPage: () => okJson({ items: [] }),
    })
    render(<App />)
    await screen.findByText('Video C')
    expect(titles()).toEqual(['Video A', 'Video B', 'Video C'])
    expect(loadMoreButton()).toBeNull()
  })

  it('shows every video and no Load more when next_cursor is missing (older backend)', async () => {
    mockFetch({
      feedPage: () => okJson({ items: [post('A'), post('B'), post('C')] }),
      cursorPage: () => okJson({ items: [] }),
    })
    render(<App />)
    await screen.findByText('Video C')
    expect(titles()).toEqual(['Video A', 'Video B', 'Video C'])
    expect(loadMoreButton()).toBeNull()
    expect(cursorUrls()).toHaveLength(0)
  })

  it('requests limit=24 and appends the next page in order until the cursor runs out', async () => {
    mockFetch({
      feedPage: () => okJson({ items: [post('A'), post('B')], next_cursor: 'c1' }),
      cursorPage: () => okJson({ items: [post('C'), post('D')], next_cursor: null }),
    })
    render(<App />)
    await screen.findByText('Video B')
    expect(feedUrls()[0]).toContain('limit=24')
    expect(feedUrls()[0]).not.toContain('cursor=')
    expect(titles()).toEqual(['Video A', 'Video B'])

    fireEvent.click(loadMoreButton())
    await screen.findByText('Video D')

    expect(titles()).toEqual(['Video A', 'Video B', 'Video C', 'Video D'])
    expect(cursorUrls()).toHaveLength(1)
    expect(cursorUrls()[0]).toContain('limit=24')
    expect(cursorUrls()[0]).toContain('cursor=c1')
    expect(loadMoreButton()).toBeNull()
  })

  it('url-encodes the cursor and sends the same user header as the first page', async () => {
    mockFetch({
      feedPage: () => okJson({ items: [post('A')], next_cursor: 'a+b/c=' }),
      cursorPage: () => okJson({ items: [post('B')], next_cursor: null }),
    })
    render(<App />)
    fireEvent.click(await screen.findByRole('button', { name: 'Load more' }))
    await screen.findByText('Video B')

    expect(cursorUrls()[0]).toContain('cursor=' + encodeURIComponent('a+b/c='))
    const feedCalls = globalThis.fetch.mock.calls.filter(([url]) => String(url).includes('/api/feed/'))
    for (const [, options] of feedCalls) {
      expect(new Headers(options?.headers).get('X-Clerk-User-Id')).toBe('test-user')
    }
  })

  it('shows one card per video when pages overlap', async () => {
    mockFetch({
      feedPage: () => okJson({ items: [post('A'), post('B')], next_cursor: 'c1' }),
      cursorPage: () => okJson({ items: [post('B'), post('C')], next_cursor: null }),
    })
    render(<App />)
    fireEvent.click(await screen.findByRole('button', { name: 'Load more' }))
    await screen.findByText('Video C')
    expect(titles()).toEqual(['Video A', 'Video B', 'Video C'])
  })

  it('keeps the list on a failed Load more and retries with the same cursor', async () => {
    mockFetch({
      feedPage: () => okJson({ items: [post('A'), post('B')], next_cursor: 'c1' }),
      cursorPage: (url, n) =>
        n === 1
          ? Promise.resolve({ ok: false, status: 500, json: async () => ({}) })
          : okJson({ items: [post('C')], next_cursor: null }),
    })
    render(<App />)
    fireEvent.click(await screen.findByRole('button', { name: 'Load more' }))

    await screen.findByText('Couldn’t load more videos.')
    expect(titles()).toEqual(['Video A', 'Video B'])
    expect(screen.queryByText('Couldn’t load the feed')).toBeNull()
    const retryButton = loadMoreButton()
    expect(retryButton).not.toBeNull()
    expect(retryButton.disabled).toBe(false)

    fireEvent.click(retryButton)
    await screen.findByText('Video C')
    expect(cursorUrls()).toHaveLength(2)
    expect(cursorUrls()[1]).toContain('cursor=c1')
    expect(titles()).toEqual(['Video A', 'Video B', 'Video C'])
    expect(screen.queryByText('Couldn’t load more videos.')).toBeNull()
  })

  it('treats a thrown fetch on Load more like a failed response', async () => {
    mockFetch({
      feedPage: () => okJson({ items: [post('A')], next_cursor: 'c1' }),
      cursorPage: () => Promise.reject(new Error('network down')),
    })
    render(<App />)
    fireEvent.click(await screen.findByRole('button', { name: 'Load more' }))
    await screen.findByText('Couldn’t load more videos.')
    expect(titles()).toEqual(['Video A'])
    expect(loadMoreButton().disabled).toBe(false)
  })

  it('disables the button while loading and sends one request for a double click', async () => {
    let resolveCursor
    mockFetch({
      feedPage: () => okJson({ items: [post('A'), post('B')], next_cursor: 'c1' }),
      cursorPage: () =>
        new Promise((resolve) => {
          resolveCursor = resolve
        }),
    })
    render(<App />)
    const button = await screen.findByRole('button', { name: 'Load more' })
    fireEvent.click(button)
    fireEvent.click(button)

    const loading = await screen.findByRole('button', { name: 'Loading…' })
    expect(loading.disabled).toBe(true)
    fireEvent.click(loading)
    expect(cursorUrls()).toHaveLength(1)

    await act(async () => {
      resolveCursor({ ok: true, json: async () => ({ items: [post('C')], next_cursor: null }) })
    })
    await screen.findByText('Video C')
    expect(cursorUrls()).toHaveLength(1)
    expect(screen.queryByRole('button', { name: 'Loading…' })).toBeNull()
  })

  it('keeps the empty state with no Load more', async () => {
    mockFetch({
      feedPage: () => okJson({ items: [], next_cursor: null }),
      cursorPage: () => okJson({ items: [] }),
    })
    render(<App />)
    await screen.findByText('Your feed is empty')
    expect(loadMoreButton()).toBeNull()
  })

  it('keeps the first-load error card with Try again', async () => {
    mockFetch({
      feedPage: () => Promise.resolve({ ok: false, status: 500, json: async () => ({}) }),
      cursorPage: () => okJson({ items: [] }),
    })
    render(<App />)
    await screen.findByText('Couldn’t load the feed')
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy()
    expect(loadMoreButton()).toBeNull()
  })

  it('gives the Load more button the full width of the list', async () => {
    mockFetch({
      feedPage: () => okJson({ items: [post('A')], next_cursor: 'c1' }),
      cursorPage: () => okJson({ items: [] }),
    })
    render(<App />)
    const button = await screen.findByRole('button', { name: 'Load more' })
    expect(button.className).toContain('w-full')
    await waitFor(() => expect(button.parentElement.className).toContain('w-full'))
  })
})
