import { expect, vi, describe, it, afterEach } from 'vitest'
import { render, screen, act, cleanup } from '@testing-library/react'

vi.mock('@clerk/react', () => {
  const getToken = async () => 'test-session-token'
  return {
    SignIn: () => null,
    UserButton: () => <div data-testid="userbutton" />,
    useUser: () => ({
      isLoaded: true,
      isSignedIn: true,
      user: { id: 'test-user', firstName: 'Test', emailAddresses: [], username: 'test', imageUrl: '' },
    }),
    useAuth: () => ({ getToken }),
  }
})

import App from '../App'

const MOUNTED_AT = Date.parse('2026-06-15T12:00:00Z')

const ok = (body) => Promise.resolve({ ok: true, json: async () => body })

describe('feed timestamps', () => {
  afterEach(() => {
    cleanup()
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('reads just now for a post newer than the page, then ticks forward each minute', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval'] })
    vi.setSystemTime(MOUNTED_AT)
    globalThis.fetch = vi.fn((url) => {
      if (!String(url).includes('/api/feed/')) return ok({})
      // The feed answers 30 s after the page opened, with a post created just before.
      vi.setSystemTime(MOUNTED_AT + 30_000)
      return ok({ items: [{ id: 'v-1', title: 'Fresh clip', created_at: new Date(Date.now() - 1000).toISOString() }] })
    })

    const view = render(<App />)
    expect(await screen.findByText('just now')).toBeTruthy()

    act(() => {
      vi.advanceTimersByTime(60_000)
    })
    expect(screen.getByText('1 minute ago')).toBeTruthy()

    view.unmount()
    expect(vi.getTimerCount()).toBe(0)
  })
})
