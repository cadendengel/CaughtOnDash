import { expect, vi, describe, it, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, cleanup } from '@testing-library/react'

// The signed-in id is mutable: App asks for the summary again when it changes,
// which is how a later answer can take admin status away.
const auth = vi.hoisted(() => ({ userId: 'test-admin' }))

vi.mock('@clerk/react', () => {
  const getToken = async () => 'test-session-token'
  return {
    SignIn: () => null,
    UserButton: () => <div data-testid="userbutton" />,
    useUser: () => ({
      isLoaded: true,
      isSignedIn: true,
      user: { id: auth.userId, firstName: 'Test', emailAddresses: [], username: 'admin', imageUrl: '' },
    }),
    useAuth: () => ({ getToken }),
  }
})

import App from '../App'

const VIDEO = {
  video_id: 'v-1',
  id: 'v-1',
  title: 'Alpha backroad',
  state: 'done',
  state_label: 'Done',
  created_at: '2026-01-03T00:00:00Z',
}

const ok = (body) => Promise.resolve({ ok: true, json: async () => body })

let summary

const adminHeading = () => screen.queryByRole('heading', { name: 'Admin' })
const feedHeading = () => screen.queryByRole('heading', { name: 'Feed' })

const openAdmin = async () => {
  const view = render(<App />)
  fireEvent.click(await screen.findByRole('button', { name: /^admin$/i }))
  await screen.findByRole('table')
  expect(adminHeading()).toBeTruthy()
  return view
}

const signInAs = (view, userId) => {
  auth.userId = userId
  view.rerender(<App />)
}

describe('losing admin status', () => {
  beforeEach(() => {
    auth.userId = 'test-admin'
    summary = () => ok({ is_admin: true })
    globalThis.fetch = vi.fn((url) => {
      const target = String(url)
      if (target.includes('/api/auth/me/')) return summary()
      if (target.includes('/api/videos/admin/all/')) return ok({ count: 1, total: 1, items: [VIDEO] })
      if (target.includes('/api/videos/admin/moderation/')) return ok({ counts: { total: 0 }, groups: {} })
      if (target.includes('/comments/')) return ok({ items: [] })
      if (target.includes('/api/videos/v-1/')) return ok({ video: VIDEO })
      return ok({ items: [VIDEO] })
    })
  })

  afterEach(() => {
    cleanup()
    vi.restoreAllMocks()
    window.history.pushState({}, '', '/')
  })

  it.each([
    ['answers is_admin: false', () => ok({ is_admin: false })],
    ['answers with an error status', () => Promise.resolve({ ok: false, status: 403 })],
    ['rejects', () => Promise.reject(new Error('offline'))],
  ])('replaces the Admin page with the feed when the summary %s', async (_, later) => {
    const view = await openAdmin()

    summary = later
    signInAs(view, 'someone-else')

    expect(await screen.findByRole('heading', { name: 'Feed' })).toBeTruthy()
    expect(adminHeading()).toBeNull()
    expect(screen.queryByRole('button', { name: /^admin$/i })).toBeNull()
  })

  it('does not return to the Admin page from a video opened there', async () => {
    const view = await openAdmin()
    fireEvent.click(await screen.findByRole('button', { name: VIDEO.title }))
    await screen.findByRole('button', { name: 'Back to Feed' })

    summary = () => ok({ is_admin: false })
    signInAs(view, 'someone-else')
    await vi.waitFor(() => expect(screen.queryByRole('button', { name: /^admin$/i })).toBeNull())
    // The sign-in sync reopens the video named in the URL; wait for that too.
    await vi.waitFor(() => expect(globalThis.fetch.mock.calls.filter(([url]) => String(url).endsWith('/api/videos/v-1/'))).toHaveLength(2))
    fireEvent.click(await screen.findByRole('button', { name: 'Back to Feed' }))

    expect(feedHeading()).toBeTruthy()
    expect(adminHeading()).toBeNull()
  })
})
