// A signed-in Clerk: the five test files pass this module to vi.mock('@clerk/react').
import { createElement } from 'react'

export const SignIn = () => null
export const UserButton = () => createElement('div', { 'data-testid': 'userbutton' })
export const useUser = () => ({ isLoaded: true, isSignedIn: true, user: { id: 'test-user', firstName: 'Test' } })
export const useAuth = () => ({ getToken: async () => 'test-session-token' })
