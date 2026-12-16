import { useAuth, useUser } from '@clerk/react'

// Dev-only stub sign-in. Under the Vite dev server (and Vitest), setting
// VITE_DEV_AUTH_USER_ID signs the app in as that id without Clerk; requests
// reach the local backend through its X-Clerk-User-Id fallback, which only
// works while REQUIRE_CLERK_JWT is off.
//
// import.meta.env.DEV is read inside the function, not at module load, so a
// production build replaces it with `false` and drops the branch, the variable
// name and its value from dist/. The minifier does not inline this function,
// so callers also test `import.meta.env.DEV &&` first: that makes their dev
// branch (and the stub objects below) dead code a production build removes.
export const getDevAuthUserId = () =>
  import.meta.env.DEV ? (import.meta.env.VITE_DEV_AUTH_USER_ID || '').trim() : ''

const devUser = (id) => {
  const email = `${id}@example.com`
  return {
    isLoaded: true,
    isSignedIn: true,
    user: {
      id,
      firstName: 'Dev',
      lastName: 'User',
      fullName: 'Dev User',
      username: 'devuser',
      imageUrl: '',
      primaryEmailAddress: { emailAddress: email },
      emailAddresses: [{ emailAddress: email }],
    },
  }
}

const devAuth = {
  isLoaded: true,
  isSignedIn: true,
  getToken: async () => null,
}

// The dev id is fixed for the life of the process, so each hook always takes
// the same branch and the hook call order never changes between renders.
export function useAppUser() {
  const id = import.meta.env.DEV && getDevAuthUserId()
  if (id) return devUser(id)
  // eslint-disable-next-line react-hooks/rules-of-hooks -- branch is constant per process
  return useUser()
}

export function useAppAuth() {
  if (import.meta.env.DEV && getDevAuthUserId()) return devAuth
  // eslint-disable-next-line react-hooks/rules-of-hooks -- branch is constant per process
  return useAuth()
}
