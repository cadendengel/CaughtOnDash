// When the signed-in account changes without a page reload, nothing of the
// previous account (feed, Admin button, search results) stays on screen.
import { expect, vi, describe, it, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, cleanup, act, waitFor } from '@testing-library/react'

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

const ok = (body) => ({ ok: true, status: 200, json: async () => body })
const video = (id, title) => ({ id, title, tags: [], created_at: '2026-01-01T00:00:00Z' })
const tokenOf = (options) => (options?.headers?.Authorization || '').replace('Bearer ', '')
const adminButton = () => screen.queryByRole('button', { name: /^admin$/i })

// Requests of user_b stay pending, so only user_a's data could be on screen.
beforeEach(() => {
  vi.stubEnv('VITE_DEV_AUTH_USER_ID', '')
  clerk.userId = 'user_a'
  globalThis.fetch = vi.fn((url, options) => {
    const path = new URL(url).pathname
    if (tokenOf(options) === 'user_b') return new Promise(() => {})
    if (path === '/api/auth/me/') return Promise.resolve(ok({ is_admin: true }))
    if (path === '/api/feed/') {
      return Promise.resolve(ok({ items: [video('a1', 'Private clip of a')] }))
    }
    if (path.startsWith('/api/videos/search')) {
      return Promise.resolve(ok({ payload: { items: [video('a2', 'Search hit of a')] } }))
    }
    return Promise.resolve(ok({ items: [] }))
  })
})

afterEach(() => {
  cleanup()
  vi.unstubAllEnvs()
})

const changeUser = (view, userId) => {
  clerk.userId = userId
  view.rerender(<App />)
}

describe('changing account without a reload', () => {
  it("drops the previous account's feed and Admin button on sign-out and sign-in as another user", async () => {
    const view = render(<App />)
    await screen.findByText('Private clip of a')
    await waitFor(() => expect(adminButton()).toBeTruthy())

    changeUser(view, '')
    changeUser(view, 'user_b')
    await act(() => new Promise((resolve) => setTimeout(resolve, 0)))

    expect(screen.queryByText('Private clip of a')).toBeNull()
    expect(adminButton()).toBeNull()
  })

  it("drops the previous account's feed and Admin button when the user changes directly", async () => {
    const view = render(<App />)
    await screen.findByText('Private clip of a')
    await waitFor(() => expect(adminButton()).toBeTruthy())

    changeUser(view, 'user_b')
    await act(() => new Promise((resolve) => setTimeout(resolve, 0)))

    expect(screen.queryByText('Private clip of a')).toBeNull()
    expect(adminButton()).toBeNull()
  })

  it("drops the previous account's search results", async () => {
    const view = render(<App />)
    await screen.findByText('Private clip of a')

    fireEvent.click(screen.getByRole('button', { name: /search/i }))
    fireEvent.change(screen.getByPlaceholderText(/freeway merge, near miss, brake check/i), {
      target: { value: 'brake' },
    })
    fireEvent.click(screen.getAllByRole('button', { name: /search/i })[1])
    await screen.findByText('Search hit of a')

    changeUser(view, 'user_b')
    await act(() => new Promise((resolve) => setTimeout(resolve, 0)))

    expect(screen.queryByText('Search hit of a')).toBeNull()
    expect(screen.queryByText('Private clip of a')).toBeNull()
  })
})
