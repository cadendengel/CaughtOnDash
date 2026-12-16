import { expect, vi, describe, it, beforeEach, afterEach } from 'vitest'
import { render, screen, waitFor, cleanup, act } from '@testing-library/react'

// Clerk mode's mocked hooks. Dev mode must never call them: with no
// ClerkProvider the real ones throw.
const clerk = vi.hoisted(() => ({
  useUser: vi.fn(() => ({ isLoaded: true, isSignedIn: true, user: { id: 'clerk-user', firstName: 'Clerk' } })),
  useAuth: vi.fn(() => ({ isLoaded: true, isSignedIn: true, getToken: async () => 'test-session-token' })),
}))

vi.mock('@clerk/react', () => ({
  SignIn: () => <div data-testid="signin" />,
  UserButton: () => <div data-testid="userbutton" />,
  ClerkProvider: ({ children }) => <div data-testid="clerk-provider">{children}</div>,
  useUser: clerk.useUser,
  useAuth: clerk.useAuth,
}))

import App from '../App'
import { getDevAuthUserId } from '../devAuth'

const headersOf = (call) => call[1]?.headers || {}
const callsTo = (path) => globalThis.fetch.mock.calls.filter(([url]) => String(url).includes(path))

describe('getDevAuthUserId', () => {
  afterEach(() => vi.unstubAllEnvs())

  it('returns the id when set under the dev server', () => {
    vi.stubEnv('VITE_DEV_AUTH_USER_ID', 'dev-qa')
    expect(getDevAuthUserId()).toBe('dev-qa')
  })

  it('trims surrounding spaces', () => {
    vi.stubEnv('VITE_DEV_AUTH_USER_ID', ' dev-qa ')
    expect(getDevAuthUserId()).toBe('dev-qa')
  })

  it('is empty when the variable is unset', () => {
    vi.stubEnv('VITE_DEV_AUTH_USER_ID', undefined)
    expect(getDevAuthUserId()).toBe('')
  })

  it('is empty when the variable is blank', () => {
    vi.stubEnv('VITE_DEV_AUTH_USER_ID', '   ')
    expect(getDevAuthUserId()).toBe('')
  })

  it('is empty outside the dev server even when the variable is set', () => {
    vi.stubEnv('VITE_DEV_AUTH_USER_ID', 'dev-qa')
    vi.stubEnv('DEV', false)
    expect(getDevAuthUserId()).toBe('')
  })
})

describe('App sign-in', () => {
  // Roots created by src/main.jsx, which exports nothing to unmount.
  const mainRoots = []

  beforeEach(() => {
    clerk.useUser.mockClear()
    clerk.useAuth.mockClear()
    globalThis.fetch = vi.fn((url) => {
      if (String(url).includes('/api/feed/')) {
        return Promise.resolve({ ok: true, json: async () => ({ items: [] }) })
      }
      return Promise.resolve({ ok: true, json: async () => ({}) })
    })
  })

  afterEach(async () => {
    // A root left mounted keeps running into the next test and calls its fetch
    // mock. Unmounting does not cancel App's sign-in requests, so the timeout
    // lets them finish against this test's mock and env.
    await act(async () => {
      mainRoots.splice(0).forEach((mainRoot) => mainRoot.unmount())
      await new Promise((resolve) => setTimeout(resolve, 0))
    })
    vi.doUnmock('react-dom/client')
    cleanup()
    vi.unstubAllEnvs()
    vi.restoreAllMocks()
    document.body.innerHTML = ''
  })

  it('dev mode shows the feed and the dev badge without Clerk', async () => {
    vi.stubEnv('VITE_DEV_AUTH_USER_ID', 'dev-qa')
    render(<App />)

    expect((await screen.findByTestId('dev-auth-badge')).textContent).toBe('Dev user: dev-qa')
    expect(screen.getAllByRole('button', { name: /^feed$/i }).length).toBeGreaterThan(0)
    await waitFor(() => expect(callsTo('/api/feed/').length).toBeGreaterThan(0))

    expect(screen.queryByTestId('signin')).toBeNull()
    expect(screen.queryByTestId('userbutton')).toBeNull()
    expect(screen.queryByTestId('clerk-provider')).toBeNull()
    expect(screen.queryByText('Loading authentication…')).toBeNull()
    expect(screen.queryByText('Sign in to continue')).toBeNull()
    expect(clerk.useUser).not.toHaveBeenCalled()
    expect(clerk.useAuth).not.toHaveBeenCalled()
  })

  it('dev mode sends the dev id as X-Clerk-User-Id and no Authorization', async () => {
    vi.stubEnv('VITE_DEV_AUTH_USER_ID', 'dev-qa')
    render(<App />)
    await waitFor(() => expect(callsTo('/api/feed/').length).toBeGreaterThan(0))

    const bootstrap = callsTo('/api/auth/bootstrap/')
    const calls = [...bootstrap, ...callsTo('/api/feed/')]
    expect(bootstrap.length).toBeGreaterThan(0)
    for (const call of calls) {
      const headers = headersOf(call)
      expect(headers['X-Clerk-User-Id']).toBe('dev-qa')
      expect(Object.keys(headers).some((name) => name.toLowerCase() === 'authorization')).toBe(false)
    }

    const body = JSON.parse(bootstrap[0][1].body)
    expect(body.clerk_user_id).toBe('dev-qa')
    expect(body.email).toBe('dev-qa@example.com')
  })

  it('main.jsx mounts the app without ClerkProvider in dev mode and warns once', async () => {
    vi.stubEnv('VITE_DEV_AUTH_USER_ID', 'dev-qa')
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    const root = document.createElement('div')
    root.id = 'root'
    document.body.appendChild(root)

    vi.resetModules()
    vi.doMock('react-dom/client', async (importOriginal) => {
      const actual = await importOriginal()
      return {
        ...actual,
        createRoot: (element, options) => {
          const mainRoot = actual.createRoot(element, options)
          mainRoots.push(mainRoot)
          return mainRoot
        },
      }
    })
    await import('../main.jsx')
    expect(mainRoots).toHaveLength(1)

    await waitFor(() => expect(root.querySelector('[data-testid="dev-auth-badge"]')).not.toBeNull())
    expect(root.querySelector('[data-testid="clerk-provider"]')).toBeNull()
    expect(warn).toHaveBeenCalledTimes(1)
    expect(warn.mock.calls[0][0]).toContain('dev-qa')
  })

  it('Clerk mode is unchanged when the variable is unset', async () => {
    vi.stubEnv('VITE_DEV_AUTH_USER_ID', '')
    render(<App />)

    expect(await screen.findByTestId('userbutton')).toBeTruthy()
    expect(screen.queryByTestId('dev-auth-badge')).toBeNull()
    await waitFor(() => expect(callsTo('/api/feed/').length).toBeGreaterThan(0))

    for (const call of callsTo('/api/feed/')) {
      const headers = headersOf(call)
      expect(headers.Authorization).toBe('Bearer test-session-token')
      // loadFeed already sends the Clerk user's id; authFetch adds nothing.
      expect(headers['X-Clerk-User-Id']).toBe('clerk-user')
    }
    for (const call of callsTo('/api/auth/bootstrap/')) {
      expect(headersOf(call).Authorization).toBe('Bearer test-session-token')
      expect(headersOf(call)['X-Clerk-User-Id']).toBeUndefined()
    }
  })
})
