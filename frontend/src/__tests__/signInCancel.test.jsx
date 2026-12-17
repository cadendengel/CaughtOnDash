// App's sign-in requests (bootstrap, me, feed, the ?video= detail) stop on
// unmount, sign-out and a change of user, and a late answer is not applied.
import { expect, vi, describe, it, beforeEach, afterEach } from 'vitest'
import { StrictMode } from 'react'
import { render, screen, fireEvent, cleanup, act, waitFor } from '@testing-library/react'

// The signed-in Clerk id ('' when signed out), changed by the tests. Every
// render gets a new user object and a new getToken, as the real hooks may.
const clerk = vi.hoisted(() => ({ userId: 'user_a' }))

vi.mock('@clerk/react', () => ({
  SignIn: () => <div data-testid="signin" />,
  UserButton: () => null,
  useUser: () => ({
    isLoaded: true,
    isSignedIn: Boolean(clerk.userId),
    user: clerk.userId ? { id: clerk.userId, firstName: 'Test' } : null,
  }),
  useAuth: () => {
    const id = clerk.userId
    return { getToken: async () => id }
  },
}))

import App from '../App'

const BOOTSTRAP = '/api/auth/bootstrap/'
const ME = '/api/auth/me/'
const FEED = '/api/feed/'
const DETAIL = '/api/videos/v1/'
const COMMENTS = '/api/videos/v1/comments/'

const ok = (body) => ({ ok: true, status: 200, json: async () => body })
const failed = (status) => ({ ok: false, status, json: async () => ({}) })
const video = (id, title) => ({ id, title, tags: [], created_at: '2026-01-01T00:00:00Z' })

let admins
let holds

// What the server answers when a request is not held. The caller is the user id
// sent as the Clerk token.
const answer = (path, userId) => {
  if (path === ME) return ok({ is_admin: admins.includes(userId) })
  if (path === FEED) return ok({ items: [video(`feed-${userId}`, `Feed of ${userId}`)] })
  if (path === DETAIL) return ok({ payload: { video: video('v1', `Linked video for ${userId}`) } })
  // Left unanswered: the Admin page reloads its tables whenever getToken
  // changes, so with a new one on every render each answer would ask again.
  if (path.startsWith('/api/videos/admin/')) return new Promise(() => {})
  return ok({ items: [] })
}

// Keeps one user's next request to path open until release() or fail().
const hold = (path, userId = 'user_a') => {
  const held = { path, userId, sent: false }
  held.response = new Promise((resolve, reject) => {
    held.resolve = resolve
    held.reject = reject
  })
  holds.push(held)
  return held
}

const tokenOf = (options) => (options?.headers?.Authorization || '').replace('Bearer ', '')
const callsTo = (path, userId) =>
  globalThis.fetch.mock.calls.filter(
    ([url, options]) =>
      new URL(url).pathname === path && (!userId || tokenOf(options) === userId),
  )

const sent = (held) => waitFor(() => expect(held.sent).toBe(true))
// Lets everything that follows from an answer run.
const settle = () => new Promise((resolve) => setTimeout(resolve, 0))
const release = (held, response = answer(held.path, held.userId)) =>
  act(async () => {
    held.resolve(response)
    await settle()
  })
const fail = (held) =>
  act(async () => {
    held.reject(new Error('offline'))
    await settle()
  })

const signInAs = (view, userId) => {
  clerk.userId = userId
  view.rerender(<App />)
}
const linkToVideo = () => window.history.replaceState({}, '', '/?video=v1')
const adminButton = () => screen.queryByRole('button', { name: /^admin$/i })

beforeEach(() => {
  vi.stubEnv('VITE_DEV_AUTH_USER_ID', '')
  clerk.userId = 'user_a'
  admins = []
  holds = []
  globalThis.fetch = vi.fn((url, options) => {
    const path = new URL(url).pathname
    const held = holds.find(
      (item) => !item.sent && item.path === path && item.userId === tokenOf(options),
    )
    if (held) {
      held.sent = true
      return held.response
    }
    return Promise.resolve(answer(path, tokenOf(options)))
  })
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllEnvs()
  window.history.replaceState({}, '', '/')
})

describe('unmounting', () => {
  it.each([BOOTSTRAP, ME, FEED, DETAIL])('stops the chain while %s is in flight', async (path) => {
    linkToVideo()
    const held = hold(path)
    const view = render(<App />)
    await sent(held)

    view.unmount()
    const requests = globalThis.fetch.mock.calls.length
    await release(held)

    expect(globalThis.fetch).toHaveBeenCalledTimes(requests)
  })
})

describe('changing user', () => {
  it('ignores a late is_admin: true for the previous user', async () => {
    const lateMe = hold(ME)
    const view = render(<App />)
    await sent(lateMe)

    signInAs(view, 'user_b')
    await screen.findByText('Feed of user_b')
    await release(lateMe, ok({ is_admin: true }))

    expect(adminButton()).toBeNull()
    expect(callsTo(BOOTSTRAP, 'user_b')).toHaveLength(1)
    expect(callsTo(ME, 'user_b')).toHaveLength(1)
    expect(callsTo(FEED)).toHaveLength(1)
  })

  it.each([
    ['failed', (held) => release(held, failed(403))],
    ['rejected', fail],
  ])('keeps the new admin on the Admin page after a %s late summary', async (_, lateAnswer) => {
    admins = ['user_b']
    const lateMe = hold(ME)
    const view = render(<App />)
    await sent(lateMe)

    signInAs(view, 'user_b')
    fireEvent.click(await screen.findByRole('button', { name: /^admin$/i }))
    await screen.findByRole('heading', { name: 'Admin' })
    await lateAnswer(lateMe)

    expect(adminButton()).toBeTruthy()
    expect(screen.getByRole('heading', { name: 'Admin' })).toBeTruthy()
  })

  it('keeps the new feed when the previous feed answers after it', async () => {
    const lateFeed = hold(FEED)
    const view = render(<App />)
    await sent(lateFeed)

    signInAs(view, 'user_b')
    await screen.findByText('Feed of user_b')
    await release(lateFeed)

    expect(screen.getByText('Feed of user_b')).toBeTruthy()
    expect(screen.queryByText('Feed of user_a')).toBeNull()
  })

  it('drops a previous feed that answers before the new feed is requested', async () => {
    const lateFeed = hold(FEED)
    const newMe = hold(ME, 'user_b')
    const view = render(<App />)
    await sent(lateFeed)

    signInAs(view, 'user_b')
    await sent(newMe)
    await release(lateFeed)

    expect(screen.queryByText('Feed of user_a')).toBeNull()

    await release(newMe)
    expect(await screen.findByText('Feed of user_b')).toBeTruthy()
  })

  it.each([
    ['answers', release],
    ['rejects', fail],
  ])('ignores a previous video detail that %s late', async (_, lateAnswer) => {
    linkToVideo()
    const lateDetail = hold(DETAIL)
    const newDetail = hold(DETAIL, 'user_b')
    const view = render(<App />)
    await sent(lateDetail)

    signInAs(view, 'user_b')
    await sent(newDetail)
    await lateAnswer(lateDetail)

    // Still loading the new user's request, with nothing from the old one.
    expect(screen.getByText('Loading video details…')).toBeTruthy()
    expect(screen.queryByText('Linked video for user_a')).toBeNull()
    expect(callsTo(COMMENTS)).toHaveLength(0)

    await release(newDetail)
    expect(await screen.findByText('Linked video for user_b')).toBeTruthy()
    expect(callsTo(COMMENTS)).toHaveLength(1)
  })
})

describe('signing out', () => {
  it('stops the chain', async () => {
    const lateMe = hold(ME)
    const view = render(<App />)
    await sent(lateMe)

    signInAs(view, '')
    expect(screen.getByTestId('signin')).toBeTruthy()
    await release(lateMe)

    expect(callsTo(FEED)).toHaveLength(0)
  })

  it('cancels a pending feed outage retry', async () => {
    vi.useFakeTimers()
    const outage = hold(FEED)
    outage.resolve(failed(503))
    const view = render(<App />)
    await act(() => vi.advanceTimersByTimeAsync(0))
    expect(callsTo(FEED)).toHaveLength(1)

    signInAs(view, '')
    // The first retry would be due after 2 s.
    await act(() => vi.advanceTimersByTimeAsync(2000))

    expect(callsTo(FEED)).toHaveLength(1)
  })
})

describe('one signed-in user', () => {
  it('runs the chain once although every render has a new user and getToken', async () => {
    linkToVideo()
    const view = render(<App />)
    await screen.findByText('Linked video for user_a')

    signInAs(view, 'user_a')
    await act(settle)

    for (const path of [BOOTSTRAP, ME, FEED, DETAIL]) {
      expect(callsTo(path), path).toHaveLength(1)
    }
  })

  it('completes the chain under StrictMode', async () => {
    render(
      <StrictMode>
        <App />
      </StrictMode>,
    )

    expect(await screen.findByText('Feed of user_a')).toBeTruthy()
  })
})
