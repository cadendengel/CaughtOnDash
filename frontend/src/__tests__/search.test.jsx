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
describe('Search paging', () => {
  const makeItem = (id, title) => ({
    id,
    title,
    playback_url: '',
    tags: [],
    owner_clerk_user_id: 'u1',
    username: 'dashdriver',
    display_name: 'Dash Driver',
    likes_count: 0,
    comments_count: 0,
    liked: false,
    created_at: new Date().toISOString(),
  })
  const makePage = (prefix, page, size) =>
    Array.from({ length: size }, (_, i) => makeItem(`${prefix}-${page}-${i}`, `${prefix} clip ${page}-${i}`))

  // Search answers by q and page: 'brake' has 45 matches (20, 20, 5);
  // 'merge' has 30 (20, 10). pageOverrides[page] replaces the brake answer.
  let pageOverrides
  const searchParams = (url) => new URL(String(url), 'http://localhost').searchParams
  const searchCalls = () =>
    globalThis.fetch.mock.calls
      .map(([url]) => String(url))
      .filter((url) => url.includes('/api/videos/search'))
      .map(searchParams)
  const answer = (body) => Promise.resolve({ ok: true, status: 200, json: async () => body })
  const defaultSearch = (url) => {
    const params = searchParams(url)
    const page = Number(params.get('page') || '1')
    if (params.get('q') === 'merge') {
      return answer({ kind: 'search', query: 'merge', count: 30, items: makePage('merge', page, page === 1 ? 20 : 10) })
    }
    return answer({ kind: 'search', query: 'brake', count: 45, items: makePage('brake', page, page < 3 ? 20 : 5) })
  }

  beforeEach(() => {
    pageOverrides = {}
    globalThis.fetch = vi.fn((url) => {
      const text = String(url)
      if (text.includes('/api/videos/search')) {
        const page = Number(searchParams(url).get('page') || '1')
        const override = pageOverrides[page]
        if (override) return override(url)
        return defaultSearch(url)
      }
      if (text.includes('/api/feed/')) return answer({ items: [] })
      if (text.includes('/api/auth/me/')) return answer({ is_admin: false })
      return answer({})
    })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  const cards = (container) => container.querySelectorAll('article')

  const search = async (text) => {
    const input = screen.getByPlaceholderText(/freeway merge, near miss, brake check/i)
    fireEvent.change(input, { target: { value: text } })
    fireEvent.submit(input.closest('form'))
    return input
  }

  const openAndSearchBrake = async () => {
    const view = render(<App />)
    fireEvent.click(screen.getByRole('button', { name: 'Search' }))
    const input = await search('brake')
    expect(await screen.findByText('45 results')).toBeTruthy()
    return { ...view, input }
  }

  // A page answer the test releases by hand.
  const deferPage = (page) => {
    const deferred = {}
    pageOverrides[page] = (url) =>
      new Promise((resolve) => {
        deferred.release = () => resolve(defaultSearch(url))
      })
    return deferred
  }

  it('shows the total count, loads the next pages of the searched query and stops at the end', async () => {
    const { container, input } = await openAndSearchBrake()
    expect(screen.getByText('for “brake”')).toBeTruthy()
    expect(screen.queryByText('20 results')).toBe(null)
    expect(cards(container)).toHaveLength(20)
    const first = searchCalls()
    expect(first).toHaveLength(1)
    expect(first[0].get('limit')).toBe('20')
    expect(first[0].get('page')).toBe('1')

    // The box text changes after the search; Load more still uses 'brake'.
    fireEvent.change(input, { target: { value: 'merge' } })
    fireEvent.click(screen.getByRole('button', { name: 'Load more' }))
    await waitFor(() => expect(cards(container)).toHaveLength(40))
    let calls = searchCalls()
    expect(calls).toHaveLength(2)
    expect(calls[1].get('q')).toBe('brake')
    expect(calls[1].get('limit')).toBe('20')
    expect(calls[1].get('page')).toBe('2')
    expect(screen.getByText('45 results')).toBeTruthy()
    expect(screen.getByText('for “brake”')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Load more' }))
    await waitFor(() => expect(cards(container)).toHaveLength(45))
    calls = searchCalls()
    expect(calls).toHaveLength(3)
    expect(calls[2].get('q')).toBe('brake')
    expect(calls[2].get('page')).toBe('3')
    expect(screen.getByText('45 results')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /^(Load more|Loading…)$/ })).toBe(null)
  })

  it('lists a card once when a later page repeats an id', async () => {
    pageOverrides[2] = () =>
      answer({ count: 45, items: [makeItem('brake-1-0', 'brake clip 1-0'), ...makePage('brake', 2, 19)] })
    const { container } = await openAndSearchBrake()

    fireEvent.click(screen.getByRole('button', { name: 'Load more' }))
    await waitFor(() => expect(cards(container)).toHaveLength(39))
    expect(screen.getAllByText('brake clip 1-0')).toHaveLength(1)
    expect(screen.getByText('45 results')).toBeTruthy()
  })

  it('sends one request when Load more is clicked twice', async () => {
    const page2 = deferPage(2)
    const { container } = await openAndSearchBrake()

    const button = screen.getByRole('button', { name: 'Load more' })
    fireEvent.click(button)
    fireEvent.click(button)
    await waitFor(() => expect(page2.release).toBeTypeOf('function'))
    expect(screen.getByRole('button', { name: 'Loading…' }).disabled).toBe(true)
    expect(searchCalls().filter((params) => params.get('page') === '2')).toHaveLength(1)

    page2.release()
    await waitFor(() => expect(cards(container)).toHaveLength(40))
    expect(searchCalls().filter((params) => params.get('page') === '2')).toHaveLength(1)
  })

  it.each([
    ['answers 500', () => Promise.resolve({ ok: false, status: 500, json: async () => ({}) })],
    ['answers 503', () => Promise.resolve({ ok: false, status: 503, headers: new Headers(), json: async () => ({}) })],
    ['rejects', () => Promise.reject(new TypeError('Failed to fetch'))],
  ])('keeps the results and offers a retry when the next page %s', async (_label, fail) => {
    pageOverrides[2] = fail
    const { container } = await openAndSearchBrake()

    fireEvent.click(screen.getByRole('button', { name: 'Load more' }))
    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toBe('Couldn’t load more results.')
    expect(cards(container)).toHaveLength(20)
    expect(screen.getByText('45 results')).toBeTruthy()
    expect(screen.queryByText('Could not search videos.')).toBe(null)
    expect(screen.queryByText(/Service unavailable/)).toBe(null)

    delete pageOverrides[2]
    fireEvent.click(screen.getByRole('button', { name: 'Load more' }))
    await waitFor(() => expect(cards(container)).toHaveLength(40))
    const page2Calls = searchCalls().filter((params) => params.get('page') === '2')
    expect(page2Calls).toHaveLength(2)
    expect(screen.queryByRole('alert')).toBe(null)
  })

  it('drops a next page that arrives after Clear', async () => {
    const page2 = deferPage(2)
    const { container, input } = await openAndSearchBrake()

    fireEvent.click(screen.getByRole('button', { name: 'Load more' }))
    await waitFor(() => expect(page2.release).toBeTypeOf('function'))
    fireEvent.click(screen.getByRole('button', { name: /clear/i }))
    expect(input.value).toBe('')

    page2.release()
    await new Promise((resolve) => setTimeout(resolve, 50))

    expect(cards(container)).toHaveLength(0)
    expect(screen.getByText(/Search the video catalog/i)).toBeTruthy()
    expect(screen.queryByText(/^\d+ results?$/)).toBe(null)
    expect(screen.queryByRole('button', { name: /^(Load more|Loading…)$/ })).toBe(null)
  })

  it('drops a next page that arrives after a new search', async () => {
    const page2 = deferPage(2)
    const { container } = await openAndSearchBrake()

    fireEvent.click(screen.getByRole('button', { name: 'Load more' }))
    await waitFor(() => expect(page2.release).toBeTypeOf('function'))
    await search('merge')
    expect(await screen.findByText('30 results')).toBeTruthy()

    page2.release()
    await new Promise((resolve) => setTimeout(resolve, 50))

    expect(cards(container)).toHaveLength(20)
    expect(screen.getByText('30 results')).toBeTruthy()
    expect(screen.getByText('for “merge”')).toBeTruthy()
    expect(screen.queryByText(/brake clip/)).toBe(null)

    // The late answer did not leave the new search's Load more stuck.
    delete pageOverrides[2]
    const button = screen.getByRole('button', { name: 'Load more' })
    expect(button.disabled).toBe(false)
    fireEvent.click(button)
    await waitFor(() => expect(cards(container)).toHaveLength(30))
    const last = searchCalls().at(-1)
    expect(last.get('q')).toBe('merge')
    expect(last.get('page')).toBe('2')
    expect(screen.queryByRole('button', { name: /^(Load more|Loading…)$/ })).toBe(null)
  })

  it('shows the loaded items as the count when the response has none', async () => {
    pageOverrides[1] = () => answer({ payload: { items: makePage('brake', 1, 1) } })
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: 'Search' }))
    await search('brake')
    expect(await screen.findByText('1 result')).toBeTruthy()
    expect(screen.queryByText(/undefined|NaN/)).toBe(null)
    expect(screen.queryByRole('button', { name: 'Load more' })).toBe(null)
  })
})
