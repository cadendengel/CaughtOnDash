import { expect, vi, describe, it, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'

// Mock Clerk react hooks/components used by App
vi.mock('@clerk/react', () => {
  return {
    SignIn: () => null,
    UserButton: () => <div data-testid="userbutton" />,
    useUser: () => ({ isLoaded: true, isSignedIn: true, user: { id: 'test-user', firstName: 'Test', emailAddresses: [{ emailAddress: 'test@example.com' }], username: 'tester', imageUrl: '' } }),
    useAuth: () => ({ getToken: async () => 'test-session-token' }),
  }
})

// Render App after mocking
import App from '../App'

describe('Search UI', () => {
  beforeEach(() => {
    // Simple fetch mock that returns different payloads based on URL
    globalThis.fetch = vi.fn((url) => {
      if (String(url).includes('/api/videos/search')) {
        return Promise.resolve({
          ok: true,
          json: async () => ({
            payload: {
              items: [
                {
                  id: 'vid-1',
                  title: 'Brake Check Near Miss',
                  playback_url: '',
                  tags: [],
                  owner_clerk_user_id: 'u1',
                  username: 'dashdriver',
                  display_name: 'Dash Driver',
                  likes_count: 0,
                  comments_count: 0,
                  liked: false,
                  created_at: new Date().toISOString(),
                },
              ],
            },
          }),
        })
      }
      if (String(url).includes('/api/videos/vid-1/like/')) {
        return Promise.resolve({ ok: true, json: async () => ({ video: { id: 'vid-1', liked: true, likes_count: 1 } }) })
      }
      if (String(url).includes('/api/feed/')) {
        return Promise.resolve({ ok: true, json: async () => ({ items: [] }) })
      }
      if (String(url).includes('/api/auth/me/')) {
        return Promise.resolve({ ok: true, json: async () => ({ is_admin: false }) })
      }
      return Promise.resolve({ ok: true, json: async () => ({}) })
    })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('renders search page and displays results from the API', async () => {
    render(<App />)

    // Open Search tab
    const searchNav = screen.getByRole('button', { name: /search/i })
    fireEvent.click(searchNav)

    // Ensure search input is present
    const input = screen.getByPlaceholderText(/freeway merge, near miss, brake check/i)
    fireEvent.change(input, { target: { value: 'brake' } })

    const buttons = screen.getAllByRole('button', { name: /search/i })
    // first is nav, second is the form submit
    const searchButton = buttons[1]
    fireEvent.click(searchButton)

    // Wait for async results to appear
    await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled())

    const resultTitle = await screen.findByText(/Brake Check Near Miss/i)
    expect(resultTitle).toBeTruthy()

    expect(await screen.findByText(/Dash Driver/i)).toBeTruthy()
  })

  it('updates the search result like button after clicking it', async () => {
    render(<App />)

    const searchNav = screen.getByRole('button', { name: /search/i })
    fireEvent.click(searchNav)

    const input = screen.getByPlaceholderText(/freeway merge, near miss, brake check/i)
    fireEvent.change(input, { target: { value: 'brake' } })

    const buttons = screen.getAllByRole('button', { name: /search/i })
    fireEvent.click(buttons[1])

    const resultTitle = await screen.findByText(/Brake Check Near Miss/i)
    const resultCard = resultTitle.closest('article')
    expect(resultCard).toBeTruthy()

    const likeButton = within(resultCard).getByRole('button', { name: /like/i })
    fireEvent.click(likeButton)

    await waitFor(() => {
      expect(within(resultCard).getByRole('button', { name: /unlike/i })).toBeTruthy()
    })
  })

  it('clear button resets the input and shows the empty search card', async () => {
    render(<App />)

    // Open Search tab
    const searchNav = screen.getByRole('button', { name: /search/i })
    fireEvent.click(searchNav)

    const input = screen.getByPlaceholderText(/freeway merge, near miss, brake check/i)
    fireEvent.change(input, { target: { value: 'brake' } })

    const buttons = screen.getAllByRole('button', { name: /search/i })
    const searchButton = buttons[1]
    fireEvent.click(searchButton)

    await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled())
    const resultTitle = await screen.findByText(/Brake Check Near Miss/i)
    expect(resultTitle).toBeTruthy()

    // Click Clear and assert reset
    const clearButton = screen.getByRole('button', { name: /clear/i })
    fireEvent.click(clearButton)

    // input should be cleared
    expect(input.value).toBe('')

    // empty search card should be visible
    const emptyHeading = await screen.findByText(/Search the video catalog/i)
    expect(emptyHeading).toBeTruthy()
  })

  it('keeps the query and results after leaving for the Feed and coming back', async () => {
    render(<App />)

    fireEvent.click(screen.getByRole('button', { name: 'Search' }))
    const input = screen.getByPlaceholderText(/freeway merge, near miss, brake check/i)
    fireEvent.change(input, { target: { value: 'brake' } })
    fireEvent.submit(input.closest('form'))
    expect(await screen.findByText(/Brake Check Near Miss/i)).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Feed' }))
    expect(screen.queryByPlaceholderText(/freeway merge/i)).toBe(null)
    expect(screen.queryByText(/Brake Check Near Miss/i)).toBe(null)

    const nav = screen.getByRole('navigation', { name: 'Main navigation' })
    fireEvent.click(within(nav).getByRole('button', { name: 'Search' }))
    expect(screen.getByPlaceholderText(/freeway merge/i).value).toBe('brake')
    expect(screen.getByText(/Brake Check Near Miss/i)).toBeTruthy()
  })

  it('keeps the result line on the searched text while the box is edited', async () => {
    render(<App />)

    fireEvent.click(screen.getByRole('button', { name: 'Search' }))
    const input = screen.getByPlaceholderText(/freeway merge, near miss, brake check/i)
    fireEvent.change(input, { target: { value: '  brake ' } })
    fireEvent.submit(input.closest('form'))
    expect(await screen.findByText(/Brake Check Near Miss/i)).toBeTruthy()
    expect(screen.getByText('for “brake”')).toBeTruthy()

    fireEvent.change(input, { target: { value: 'merge' } })
    expect(screen.getByText('for “brake”')).toBeTruthy()
    expect(screen.queryByText('for “merge”')).toBe(null)
  })

  it('ignores a search answer that arrives after Clear', async () => {
    const searchFetch = globalThis.fetch.getMockImplementation()
    let releaseSearch
    globalThis.fetch = vi.fn((url, init) => {
      if (String(url).includes('/api/videos/search')) {
        return new Promise((resolve) => {
          releaseSearch = () => resolve(searchFetch(url, init))
        })
      }
      return searchFetch(url, init)
    })
    render(<App />)

    fireEvent.click(screen.getByRole('button', { name: 'Search' }))
    const input = screen.getByPlaceholderText(/freeway merge, near miss, brake check/i)
    fireEvent.change(input, { target: { value: 'brake' } })
    fireEvent.submit(input.closest('form'))
    await waitFor(() => expect(releaseSearch).toBeTypeOf('function'))

    fireEvent.click(screen.getByRole('button', { name: /clear/i }))
    expect(input.value).toBe('')

    releaseSearch()
    await new Promise((resolve) => setTimeout(resolve, 50))

    expect(screen.queryByText(/Brake Check Near Miss/i)).toBe(null)
    expect(input.value).toBe('')
    expect(screen.getByText(/Search the video catalog/i)).toBeTruthy()
  })
})
