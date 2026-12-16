import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderHook } from '@testing-library/react'

const clerk = vi.hoisted(() => ({
  useAuth: vi.fn(),
}))

vi.mock('@clerk/react', () => ({
  useAuth: clerk.useAuth,
  useUser: () => ({ isLoaded: true, isSignedIn: false, user: null }),
}))

import { API_BASE, createAuthFetch, useAuthFetch } from '../api'

describe('createAuthFetch', () => {
  let response

  beforeEach(() => {
    // Vitest runs with import.meta.env.DEV true; keep the dev stub header out.
    vi.stubEnv('VITE_DEV_AUTH_USER_ID', '')
    response = new Response('{}')
    vi.stubGlobal('fetch', vi.fn(async () => response))
  })

  afterEach(() => {
    vi.unstubAllEnvs()
    vi.unstubAllGlobals()
  })

  it('defaults API_BASE to the local backend', () => {
    expect(API_BASE).toBe(import.meta.env.VITE_API_BASE || 'http://localhost:8000')
  })

  it('attaches the Bearer token and keeps caller headers', async () => {
    await createAuthFetch(async () => 'tok')('http://x/api/feed/', { headers: { 'X-A': '1' } })

    expect(fetch).toHaveBeenCalledTimes(1)
    expect(fetch).toHaveBeenCalledWith('http://x/api/feed/', {
      headers: { 'X-A': '1', Authorization: 'Bearer tok' },
    })
  })

  it('sends no Authorization header when getToken returns null', async () => {
    const options = { method: 'POST', body: 'b', headers: { 'X-A': '1' } }

    await expect(createAuthFetch(async () => null)('http://x/api/feed/', options)).resolves.toBe(response)

    expect(fetch).toHaveBeenCalledWith('http://x/api/feed/', { method: 'POST', body: 'b', headers: { 'X-A': '1' } })
    expect(fetch.mock.calls[0][1].headers).not.toHaveProperty('Authorization')
  })

  it('sends no Authorization header when getToken throws', async () => {
    const options = { method: 'POST', body: 'b', headers: { 'X-A': '1' } }
    const getToken = async () => {
      throw new Error('signed out')
    }

    await expect(createAuthFetch(getToken)('http://x/api/feed/', options)).resolves.toBe(response)

    expect(fetch).toHaveBeenCalledWith('http://x/api/feed/', { method: 'POST', body: 'b', headers: { 'X-A': '1' } })
    expect(fetch.mock.calls[0][1].headers).not.toHaveProperty('Authorization')
  })

  it('works with no options at all', async () => {
    await createAuthFetch(async () => null)('http://x/api/feed/')

    expect(fetch).toHaveBeenCalledWith('http://x/api/feed/', { headers: {} })
  })

  it('does not change the caller options object', async () => {
    const options = { headers: { 'X-A': '1' } }

    await createAuthFetch(async () => 'tok')('http://x/api/feed/', options)

    expect(options).toEqual({ headers: { 'X-A': '1' } })
  })

  it('calls onResponse once after the response arrives', async () => {
    const onResponse = vi.fn()

    await createAuthFetch(async () => 'tok', onResponse)('http://x/api/feed/')

    expect(onResponse).toHaveBeenCalledTimes(1)
    expect(fetch.mock.invocationCallOrder[0]).toBeLessThan(onResponse.mock.invocationCallOrder[0])
  })

  it('adds the dev stub X-Clerk-User-Id header when the dev sign-in is set', async () => {
    vi.stubEnv('VITE_DEV_AUTH_USER_ID', 'dev-user-1')

    await createAuthFetch(async () => null)('http://x/api/feed/')

    expect(fetch).toHaveBeenCalledWith('http://x/api/feed/', { headers: { 'X-Clerk-User-Id': 'dev-user-1' } })
  })

  it("keeps a caller's own x-clerk-user-id header over the dev stub", async () => {
    vi.stubEnv('VITE_DEV_AUTH_USER_ID', 'dev-user-1')

    await createAuthFetch(async () => null)('http://x/api/feed/', { headers: { 'x-clerk-user-id': 'caller' } })

    expect(fetch).toHaveBeenCalledWith('http://x/api/feed/', { headers: { 'x-clerk-user-id': 'caller' } })
  })
})

describe('useAuthFetch', () => {
  beforeEach(() => {
    vi.stubEnv('VITE_DEV_AUTH_USER_ID', '')
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{}')))
    clerk.useAuth.mockReset()
  })

  afterEach(() => {
    vi.unstubAllEnvs()
    vi.unstubAllGlobals()
  })

  it("attaches the signed-in user's token", async () => {
    const getToken = async () => 'tok'
    clerk.useAuth.mockReturnValue({ getToken })

    const { result } = renderHook(() => useAuthFetch())
    await result.current('http://x/api/feed/', { headers: { 'X-A': '1' } })

    expect(fetch).toHaveBeenCalledWith('http://x/api/feed/', {
      headers: { 'X-A': '1', Authorization: 'Bearer tok' },
    })
  })

  it('returns the same function across re-renders while getToken is unchanged', () => {
    const getToken = async () => 'tok'
    clerk.useAuth.mockReturnValue({ getToken })
    const onResponse = () => {}

    const { result, rerender } = renderHook(() => useAuthFetch(onResponse))
    const first = result.current
    rerender()
    rerender()

    expect(result.current).toBe(first)
  })
})
