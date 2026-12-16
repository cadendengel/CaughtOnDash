import { useMemo } from 'react'
import { getDevAuthUserId, useAppAuth } from './devAuth'

export const API_BASE = import.meta.env.VITE_API_BASE || 'http://localhost:8000'

// Every backend call goes through this so the Clerk session token is attached
// consistently. The backend treats the token as the authoritative identity;
// the X-Clerk-User-Id header some callers still send is ignored once
// REQUIRE_CLERK_JWT is enabled server-side.
//
// onResponse (optional) runs after every response; App uses it to refresh its
// clock so something the server has only just created never reads as being
// in the future.
export function createAuthFetch(getToken, onResponse) {
  return async (url, options = {}) => {
    let token
    try {
      token = await getToken()
    } catch {
      // Signed out, or the token could not be refreshed. Fall through as an
      // anonymous request rather than breaking public reads like the feed.
      token = null
    }

    const headers = { ...(options.headers || {}) }
    if (token) {
      headers.Authorization = `Bearer ${token}`
    }
    // Dev sign-in stub (Vite dev server only): the local backend identifies
    // the caller from this header while REQUIRE_CLERK_JWT is off.
    const devAuthUserId = import.meta.env.DEV && getDevAuthUserId()
    if (devAuthUserId && !Object.keys(headers).some((name) => name.toLowerCase() === 'x-clerk-user-id')) {
      headers['X-Clerk-User-Id'] = devAuthUserId
    }

    const response = await fetch(url, { ...options, headers })
    onResponse?.()
    return response
  }
}

// The sign-in-aware fetch for components. It goes through useAppAuth() rather
// than Clerk's useAuth() directly so the dev sign-in stub keeps working. The
// returned function keeps its identity while getToken and onResponse do, so
// callbacks and effects that depend on it do not rerun on every render.
export function useAuthFetch(onResponse) {
  const { getToken } = useAppAuth()
  return useMemo(() => createAuthFetch(getToken, onResponse), [getToken, onResponse])
}
