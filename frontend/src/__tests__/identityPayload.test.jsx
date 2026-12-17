import { expect, vi, describe, it, beforeEach, afterEach } from 'vitest'
import { render, waitFor, cleanup } from '@testing-library/react'

// The server derives the username (apps/accounts/usernames.py): the app sends
// only the email, display name and avatar.

const clerk = vi.hoisted(() => ({ user: null }))

vi.mock('@clerk/react', () => ({
  SignIn: () => null,
  UserButton: () => null,
  useUser: () => ({ isLoaded: true, isSignedIn: true, user: clerk.user }),
  useAuth: () => ({ getToken: async () => 'test-session-token' }),
}))

import App from '../App'

const email = (address) => ({ primaryEmailAddress: { emailAddress: address } })

describe('Identity sent at sign-in', () => {
  beforeEach(() => {
    vi.stubEnv('VITE_DEV_AUTH_USER_ID', '')
    window.history.replaceState({}, '', '/')
    globalThis.fetch = vi.fn(() => Promise.resolve({ ok: true, json: async () => ({ items: [] }) }))
  })

  afterEach(() => {
    cleanup()
    vi.unstubAllEnvs()
    vi.restoreAllMocks()
  })

  it.each([
    [
      'a full name',
      { firstName: 'John', lastName: 'Smith', imageUrl: 'https://x.com/a.png', ...email('j@x.com') },
      { email: 'j@x.com', display_name: 'John Smith', avatar_url: 'https://x.com/a.png' },
    ],
    [
      'only an email',
      email('jane.doe@x.com'),
      { email: 'jane.doe@x.com', display_name: 'jane.doe', avatar_url: '' },
    ],
    ['neither', {}, { email: '', display_name: 'Dash User', avatar_url: '' }],
  ])('has no username for a user with %s', async (_label, user, expected) => {
    clerk.user = { id: 'test-user', ...user }
    render(<App />)

    const bootstrapCalls = () =>
      globalThis.fetch.mock.calls.filter(([url]) => new URL(url).pathname === '/api/auth/bootstrap/')
    await waitFor(() => expect(bootstrapCalls()).toHaveLength(1))

    const [, options] = bootstrapCalls()[0]
    expect(options.method).toBe('POST')
    // toEqual is exact for JSON data, so an extra username key fails here.
    expect(JSON.parse(options.body)).toEqual(expected)
  })
})
