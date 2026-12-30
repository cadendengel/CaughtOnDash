import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'

vi.mock('@clerk/react', () => {
  return {
    SignIn: () => null,
    UserButton: () => <div data-testid="userbutton" />,
    useUser: () => ({ isLoaded: true, isSignedIn: true, user: { id: 'owner', firstName: 'Test' } }),
    useAuth: () => ({ getToken: async () => 'test-session-token' }),
  }
})

import App from '../App'

const video = (owner) => ({
  id: 'v1',
  title: 'My clip',
  status: 'ready',
  tags: [],
  playback_url: '',
  preparing: true,
  owner_clerk_user_id: owner,
  created_at: new Date().toISOString(),
})

const answer = (body, ok = true) => Promise.resolve({ ok, status: ok ? 200 : 502, json: async () => body })

// Opens the clip's page; `original` answers the request for the original.
const openClip = async (owner, original) => {
  globalThis.fetch = vi.fn((url) => {
    const path = String(url)
    if (path.includes('/original/')) return original()
    if (path.includes('/api/feed/')) return answer({ items: [video(owner)] })
    if (path.includes('/api/videos/v1/')) return answer({ video: video(owner), items: [] })
    return answer({})
  })
  render(<App />)
  fireEvent.click(await screen.findByRole('button', { name: 'My clip' }))
  await screen.findByRole('button', { name: 'Post comment' })
}

describe('Open original', () => {
  let tab

  beforeEach(() => {
    window.scrollTo = vi.fn()
    window.history.replaceState({}, '', '/')
    tab = { opener: window, close: vi.fn(), location: { replace: vi.fn() } }
    vi.spyOn(window, 'open').mockReturnValue(tab)
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('opens the signed link in a new tab for the owner', async () => {
    await openClip('owner', () => answer({ url: 'http://localhost/signed' }))
    fireEvent.click(screen.getByRole('button', { name: 'Open original' }))
    await waitFor(() => expect(tab.location.replace).toHaveBeenCalledWith('http://localhost/signed'))
    expect(tab.opener).toBe(null)
  })

  it('closes the tab and says so when the backend refuses', async () => {
    await openClip('owner', () => answer({}, false))
    fireEvent.click(screen.getByRole('button', { name: 'Open original' }))
    expect(await screen.findByText('Could not open the original. Please try again.')).toBeTruthy()
    expect(tab.close).toHaveBeenCalled()
    expect(tab.location.replace).not.toHaveBeenCalled()
  })

  it('is not offered to someone else', async () => {
    await openClip('another-user', () => answer({}))
    expect(screen.queryByRole('button', { name: 'Open original' })).toBe(null)
  })
})
