import React from 'react'
import { expect, vi, describe, it, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, act } from '@testing-library/react'

import { isServiceUnavailable, retryDelayMs } from '../serviceStatus'
import App from '../App'

describe('serviceStatus helpers', () => {
  it('detects a 503 only', () => {
    expect(isServiceUnavailable({ status: 503 })).toBe(true)
    expect(isServiceUnavailable({ status: 500 })).toBe(false)
    expect(isServiceUnavailable({ status: 200 })).toBe(false)
    expect(isServiceUnavailable(undefined)).toBe(false)
    expect(isServiceUnavailable(null)).toBe(false)
  })

  it('honors Retry-After seconds, doubles from 2 s otherwise, and caps at 60 s', () => {
    expect(retryDelayMs(0, '10')).toBe(10000)
    expect(retryDelayMs(3, null)).toBe(16000)
    expect(retryDelayMs(10, null)).toBe(60000)
    expect(retryDelayMs(0, 'abc')).toBe(2000)
    expect(retryDelayMs(0, '600')).toBe(60000)
  })

  it('follows the 2, 4, 8, 16, 32 s schedule and ignores non-integer or zero Retry-After', () => {
    expect([0, 1, 2, 3, 4].map((attempt) => retryDelayMs(attempt, undefined))).toEqual([
      2000, 4000, 8000, 16000, 32000,
    ])
    expect(retryDelayMs(1, '0')).toBe(4000)
    expect(retryDelayMs(1, '10.5')).toBe(4000)
    expect(retryDelayMs(1, '-5')).toBe(4000)
    expect(retryDelayMs(1, 'Wed, 21 Oct 2026 07:28:00 GMT')).toBe(4000)
    expect(retryDelayMs(2, ' 3 ')).toBe(3000)
  })
})

// ---------------------------------------------------------------------------
// Feed outage behavior, driven through the rendered App with fake timers.
// RTL's waitFor/findBy don't see Vitest's fake timers, so time is advanced
// explicitly and the DOM is read with synchronous queries.
// ---------------------------------------------------------------------------

vi.mock('@clerk/react', () => {
  return {
    SignIn: () => null,
    UserButton: () => <div data-testid="userbutton" />,
    useUser: () => ({
      isLoaded: true,
      isSignedIn: true,
      user: {
        id: 'test-user',
        firstName: 'Test',
        emailAddresses: [{ emailAddress: 'test@example.com' }],
        username: 'tester',
        imageUrl: '',
      },
    }),
    useAuth: () => ({ getToken: async () => 'test-session-token' }),
  }
})

const POST = {
  id: 'vid-1',
  title: 'Brake Check Near Miss',
  playback_url: '',
  tags: [],
  owner_clerk_user_id: 'u1',
  username: 'dashdriver',
  display_name: 'Dash Driver',
  likes_count: 0,
  comments_count: 0,
  liked: false,
  created_at: '2026-01-01T00:00:00Z',
}

const unavailable = () => ({ ok: false, status: 503, headers: { get: () => null }, json: async () => ({}) })
// A bare 503 as a proxy would send it: no headers object, no JSON body.
const bareUnavailable = () => ({ ok: false, status: 503, json: async () => { throw new SyntaxError('no body') } })
const okFeed = (items) => ({ ok: true, status: 200, json: async () => ({ items }) })

// feedResponses: a queue of functions answering successive /api/feed/ calls;
// the last one repeats once the queue runs dry.
const mockFetch = (feedResponses, overrides = {}) => {
  const queue = [...feedResponses]
  global.fetch = vi.fn((url, options = {}) => {
    const u = String(url)
    for (const [fragment, answer] of Object.entries(overrides)) {
      if (u.includes(fragment)) {
        return Promise.resolve().then(() => answer(u, options))
      }
    }
    if (u.includes('/api/feed/')) {
      const next = queue.length > 1 ? queue.shift() : queue[0]
      return Promise.resolve().then(() => next())
    }
    if (u.includes('/api/auth/me/')) {
      return Promise.resolve({ ok: true, status: 200, json: async () => ({ is_admin: false }) })
    }
    return Promise.resolve({ ok: true, status: 200, json: async () => ({}) })
  })
}

const feedCalls = () => global.fetch.mock.calls.filter(([u]) => String(u).includes('/api/feed/')).length
const searchCalls = () => global.fetch.mock.calls.filter(([u]) => String(u).includes('/api/videos/search/')).length

const advance = async (ms) => {
  await act(() => vi.advanceTimersByTimeAsync(ms))
}

describe('Feed during a service outage', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    window.history.replaceState({}, '', '/')
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
    window.history.replaceState({}, '', '/')
  })

  it('shows the reconnecting card on a 503 first load (AC-1)', async () => {
    mockFetch([unavailable])
    render(<App />)
    await advance(0)

    expect(feedCalls()).toBe(1)
    expect(screen.getByRole('heading', { name: 'Service unavailable, retrying' })).toBeTruthy()
    expect(screen.getByText("We'll reconnect automatically.")).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy()
    expect(screen.queryByText(/Couldn’t load the feed/)).toBeNull()
  })

  it('retries at 2 s then 4 s and recovers when the feed returns (AC-2)', async () => {
    mockFetch([unavailable, unavailable, () => okFeed([POST])])
    render(<App />)
    await advance(0)
    expect(feedCalls()).toBe(1)

    await advance(1999)
    expect(feedCalls()).toBe(1)
    await advance(1)
    expect(feedCalls()).toBe(2)
    expect(screen.getByRole('heading', { name: 'Service unavailable, retrying' })).toBeTruthy()

    await advance(3999)
    expect(feedCalls()).toBe(2)
    await advance(1)
    expect(feedCalls()).toBe(3)

    expect(screen.getByText('Brake Check Near Miss')).toBeTruthy()
    expect(screen.queryByText('Service unavailable, retrying')).toBeNull()
    expect(screen.queryByRole('status')).toBeNull()

    // No more retries after a success.
    await advance(120000)
    expect(feedCalls()).toBe(3)
  })

  it('honors a Retry-After header on the feed', async () => {
    mockFetch([
      () => ({ ok: false, status: 503, headers: { get: (name) => (name === 'Retry-After' ? '5' : null) }, json: async () => ({}) }),
      () => okFeed([POST]),
    ])
    render(<App />)
    await advance(0)

    await advance(4999)
    expect(feedCalls()).toBe(1)
    await advance(1)
    expect(feedCalls()).toBe(2)
    expect(screen.getByText('Brake Check Near Miss')).toBeTruthy()
  })

  it('treats a bare 503 as an outage and retries at 2 s (AC-4)', async () => {
    mockFetch([bareUnavailable])
    render(<App />)
    await advance(0)

    expect(screen.getByRole('heading', { name: 'Service unavailable, retrying' })).toBeTruthy()
    await advance(1999)
    expect(feedCalls()).toBe(1)
    await advance(1)
    expect(feedCalls()).toBe(2)
  })

  it('treats a network failure as an outage and retries at 2 s (AC-4)', async () => {
    mockFetch([() => Promise.reject(new TypeError('Failed to fetch'))])
    render(<App />)
    await advance(0)

    expect(screen.getByRole('heading', { name: 'Service unavailable, retrying' })).toBeTruthy()
    expect(screen.queryByText(/Couldn’t load the feed/)).toBeNull()
    await advance(1999)
    expect(feedCalls()).toBe(1)
    await advance(1)
    expect(feedCalls()).toBe(2)
  })

  it('keeps loaded posts on screen with a status notice when a refresh gets a 503 (AC-5)', async () => {
    mockFetch([() => okFeed([POST]), unavailable, () => okFeed([POST])], {
      '/api/videos/vid-1/comments/': (u, options) =>
        options.method === 'POST'
          ? { ok: true, status: 201, json: async () => ({ comment: { id: 'c1', text: 'Nice' } }) }
          : { ok: true, status: 200, json: async () => ({ items: [] }) },
      '/api/videos/vid-1/': () => ({ ok: true, status: 200, json: async () => ({ payload: { video: POST } }) }),
    })
    render(<App />)
    await advance(0)
    expect(screen.getByText('Brake Check Near Miss')).toBeTruthy()
    expect(feedCalls()).toBe(1)

    // Posting a comment refreshes the feed; that refresh hits the outage.
    fireEvent.click(screen.getByRole('button', { name: 'Brake Check Near Miss' }))
    await advance(0)
    fireEvent.change(screen.getByPlaceholderText('Add a comment...'), { target: { value: 'Nice' } })
    fireEvent.click(screen.getByRole('button', { name: 'Post comment' }))
    await advance(0)
    expect(feedCalls()).toBe(2)

    fireEvent.click(screen.getAllByRole('button', { name: 'Back to Feed' })[0])
    await advance(0)

    expect(screen.getByText('Brake Check Near Miss')).toBeTruthy()
    expect(screen.getByRole('status').textContent).toBe('Service unavailable, retrying')
    expect(screen.queryByText("We'll reconnect automatically.")).toBeNull()
    expect(screen.queryByText(/Your feed is empty/)).toBeNull()

    // The retry recovers and the notice goes away.
    await advance(2000)
    expect(feedCalls()).toBe(3)
    expect(screen.queryByRole('status')).toBeNull()
    expect(screen.getByText('Brake Check Near Miss')).toBeTruthy()
  })

  it('keeps the error card and does not retry on a 500 (AC-6)', async () => {
    mockFetch([() => ({ ok: false, status: 500, headers: { get: () => null }, json: async () => ({}) })])
    render(<App />)
    await advance(0)

    expect(screen.getByText(/Couldn’t load the feed/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy()
    expect(screen.queryByText('Service unavailable, retrying')).toBeNull()

    await advance(60000)
    expect(feedCalls()).toBe(1)
  })

  it('shows the error card and does not retry when a 200 body is not JSON (AC-6)', async () => {
    mockFetch([
      () => ({ ok: true, status: 200, json: async () => { throw new SyntaxError('Unexpected token <') } }),
    ])
    render(<App />)
    await advance(0)

    expect(screen.getByText(/Couldn’t load the feed/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy()
    expect(screen.queryByText('Service unavailable, retrying')).toBeNull()

    await advance(62000)
    expect(feedCalls()).toBe(1)
  })

  it('cancels the pending timer on a manual Try again (AC-7)', async () => {
    mockFetch([unavailable, unavailable, () => okFeed([POST])])
    render(<App />)
    await advance(0)
    expect(feedCalls()).toBe(1)

    await advance(1000)
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    // authFetch awaits the token first, so flush microtasks (no time passes).
    await advance(0)
    expect(feedCalls()).toBe(2)

    // The original 2 s timer (due at t=2000) must not fire; the new one is
    // the next backoff step (4 s after the manual retry), and only one fires.
    await advance(3999)
    expect(feedCalls()).toBe(2)
    await advance(1)
    expect(feedCalls()).toBe(3)
    expect(screen.getByText('Brake Check Near Miss')).toBeTruthy()

    await advance(120000)
    expect(feedCalls()).toBe(3)
  })

  // A feed request held open until the test resolves it, to overlap loads.
  const heldResponse = () => {
    let release
    const promise = new Promise((resolve) => {
      release = resolve
    })
    return { respond: () => promise, release: (answer) => release(answer) }
  }

  it('ignores a superseded retry that succeeds after a newer load got a 503 (AC-2)', async () => {
    const held = heldResponse()
    mockFetch([unavailable, held.respond, unavailable, () => okFeed([POST])])
    render(<App />)
    await advance(0)
    expect(feedCalls()).toBe(1)

    // The 2 s retry starts and stays in flight; "Try again" overtakes it.
    await advance(2000)
    expect(feedCalls()).toBe(2)
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    await advance(0)
    expect(feedCalls()).toBe(3)

    // The older request now succeeds, but the newer 503 owns the state.
    await act(async () => {
      held.release(okFeed([{ ...POST, title: 'Stale Feed' }]))
    })
    await advance(0)
    expect(screen.queryByText('Stale Feed')).toBeNull()
    expect(screen.getByRole('heading', { name: 'Service unavailable, retrying' })).toBeTruthy()

    // Only the newer load's single timer fires (next backoff step, 4 s).
    await advance(4000)
    expect(feedCalls()).toBe(4)
    expect(screen.getByText('Brake Check Near Miss')).toBeTruthy()
    expect(screen.queryByText('Service unavailable, retrying')).toBeNull()

    await advance(120000)
    expect(feedCalls()).toBe(4)
  })

  it('ignores a superseded retry that gets a 503 after a newer load succeeded (AC-2)', async () => {
    const held = heldResponse()
    mockFetch([unavailable, held.respond, () => okFeed([POST])])
    render(<App />)
    await advance(0)

    await advance(2000)
    expect(feedCalls()).toBe(2)
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    await advance(0)
    expect(feedCalls()).toBe(3)
    expect(screen.getByText('Brake Check Near Miss')).toBeTruthy()

    // The older request now answers 503: no notice, no new retry.
    await act(async () => {
      held.release(unavailable())
    })
    await advance(0)
    expect(screen.getByText('Brake Check Near Miss')).toBeTruthy()
    expect(screen.queryByRole('status')).toBeNull()
    expect(screen.queryByText('Service unavailable, retrying')).toBeNull()

    await advance(120000)
    expect(feedCalls()).toBe(3)
  })

  it('clears the retry timer on unmount (AC-7)', async () => {
    mockFetch([unavailable])
    const { unmount } = render(<App />)
    await advance(0)
    expect(feedCalls()).toBe(1)

    unmount()
    await advance(120000)
    expect(feedCalls()).toBe(1)
  })

  it('shows a 503-specific search message and does not retry the search (AC-8)', async () => {
    mockFetch([() => okFeed([])], {
      '/api/videos/search/': () => ({ ok: false, status: 503, headers: { get: () => null }, json: async () => ({}) }),
    })
    render(<App />)
    await advance(0)

    fireEvent.click(screen.getByRole('button', { name: /search/i }))
    fireEvent.change(screen.getByPlaceholderText(/freeway merge, near miss, brake check/i), {
      target: { value: 'brake' },
    })
    fireEvent.click(screen.getAllByRole('button', { name: /search/i })[1])
    await advance(0)

    expect(searchCalls()).toBe(1)
    expect(screen.getByText('Service unavailable, please try again shortly.')).toBeTruthy()
    expect(screen.queryByText('Could not search videos.')).toBeNull()

    await advance(120000)
    expect(searchCalls()).toBe(1)
  })

  it('keeps the generic search message for other failures', async () => {
    mockFetch([() => okFeed([])], {
      '/api/videos/search/': () => ({ ok: false, status: 500, json: async () => ({}) }),
    })
    render(<App />)
    await advance(0)

    fireEvent.click(screen.getByRole('button', { name: /search/i }))
    fireEvent.change(screen.getByPlaceholderText(/freeway merge, near miss, brake check/i), {
      target: { value: 'brake' },
    })
    fireEvent.click(screen.getAllByRole('button', { name: /search/i })[1])
    await advance(0)

    expect(screen.getByText('Could not search videos.')).toBeTruthy()
  })
})
