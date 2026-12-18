import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import { SearchPage } from '../search/SearchPage'

const renderPost = (post) => <article key={post.id}>{post.title}</article>

const renderSearch = (props = {}) => {
  const callbacks = {
    onQueryChange: vi.fn(),
    onSearch: vi.fn(),
    onClear: vi.fn(),
  }
  const result = render(
    <SearchPage
      query=""
      results={[]}
      loading={false}
      error=""
      hasSearched={false}
      renderPost={renderPost}
      {...callbacks}
      {...props}
    />,
  )
  return { ...result, callbacks }
}

const resultCount = () => screen.queryByText(/^\d+ results?$/)

const twoPosts = [
  { id: 'p1', title: 'First clip' },
  { id: 'p2', title: 'Second clip' },
]

describe('SearchPage', () => {
  it('shows the start card before any search', () => {
    renderSearch()
    expect(screen.getByRole('heading', { name: 'Search the video catalog' })).toBeTruthy()
    expect(resultCount()).toBe(null)
    expect(screen.queryByText('Nothing matched your search')).toBe(null)
  })

  it('shows progress and blocks a second search while loading', () => {
    renderSearch({ query: 'brake', loading: true, hasSearched: true })
    expect(screen.getByText('Searching…')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Searching...' }).disabled).toBe(true)
    expect(screen.getByRole('button', { name: 'Refresh results' }).disabled).toBe(true)
    expect(resultCount()).toBe(null)
    expect(screen.queryByText('Nothing matched your search')).toBe(null)
  })

  it('counts a single result', () => {
    renderSearch({ results: [twoPosts[0]], hasSearched: true })
    expect(screen.getByText('1 result')).toBeTruthy()
  })

  it('shows the count, the query and one card per result', () => {
    const { container } = renderSearch({ query: 'brake', searchedQuery: 'brake', results: twoPosts, hasSearched: true })
    expect(screen.getByText('2 results')).toBeTruthy()
    expect(screen.getByText('for “brake”')).toBeTruthy()
    expect(container.querySelectorAll('article')).toHaveLength(2)
    expect(screen.getByText('First clip')).toBeTruthy()
    expect(screen.getByText('Second clip')).toBeTruthy()
    expect(screen.queryByText('Search the video catalog')).toBe(null)
    expect(screen.queryByText('Nothing matched your search')).toBe(null)
  })

  it('names the searched text, not the text now in the box', () => {
    renderSearch({ query: 'merge', searchedQuery: 'brake', results: twoPosts, hasSearched: true })
    expect(screen.getByText('for “brake”')).toBeTruthy()
    expect(screen.queryByText('for “merge”')).toBe(null)
  })

  it('leaves out the query line when the search text was empty', () => {
    renderSearch({ query: 'merge', searchedQuery: '', hasSearched: true })
    expect(screen.getByText('0 results')).toBeTruthy()
    expect(screen.queryByText(/^for /)).toBe(null)
  })

  it('shows the no-matches card when a search finds nothing', () => {
    renderSearch({ query: 'brake', hasSearched: true })
    expect(screen.getByText('0 results')).toBeTruthy()
    expect(screen.getByRole('heading', { name: 'Nothing matched your search' })).toBeTruthy()
    expect(screen.queryByText('Search the video catalog')).toBe(null)
  })

  it('shows only the error when a search fails', () => {
    renderSearch({ query: 'brake', error: 'Could not search videos.', hasSearched: true })
    expect(screen.getByText('Could not search videos.')).toBeTruthy()
    expect(resultCount()).toBe(null)
    expect(screen.queryByText('Nothing matched your search')).toBe(null)
  })

  it('reports typing through onQueryChange', () => {
    const { callbacks } = renderSearch()
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'brake' } })
    expect(callbacks.onQueryChange).toHaveBeenCalledWith('brake')
  })

  it('searches on submit and stops the browser from submitting the form', () => {
    const { callbacks, container } = renderSearch({ query: 'brake' })
    // fireEvent returns false when the handler called preventDefault.
    expect(fireEvent.submit(container.querySelector('form'))).toBe(false)
    expect(callbacks.onSearch).toHaveBeenCalledTimes(1)
  })

  it('searches again from Refresh results', () => {
    const { callbacks } = renderSearch({ query: 'brake' })
    fireEvent.click(screen.getByRole('button', { name: 'Refresh results' }))
    expect(callbacks.onSearch).toHaveBeenCalledTimes(1)
  })

  it('clears from Clear without searching', () => {
    const { callbacks } = renderSearch({ query: 'brake' })
    fireEvent.click(screen.getByRole('button', { name: 'Clear' }))
    expect(callbacks.onClear).toHaveBeenCalledTimes(1)
    expect(callbacks.onSearch).not.toHaveBeenCalled()
  })
  describe('total count and Load more', () => {
    const loadMoreButton = () => screen.queryByRole('button', { name: /^(Load more|Loading…)$/ })

    it('labels the result line with the total count, not the loaded cards', () => {
      const { container } = renderSearch({ searchedQuery: 'brake', results: twoPosts, totalCount: 45, hasSearched: true })
      expect(screen.getByText('45 results')).toBeTruthy()
      expect(screen.getByText('for “brake”')).toBeTruthy()
      expect(container.querySelectorAll('article')).toHaveLength(2)
    })

    it('uses the singular only for a total of 1', () => {
      renderSearch({ results: [twoPosts[0]], totalCount: 1, hasSearched: true })
      expect(screen.getByText('1 result')).toBeTruthy()
    })

    it('shows the no-matches card and no Load more for a total of 0', () => {
      renderSearch({ results: [], totalCount: 0, hasMore: true, hasSearched: true })
      expect(screen.getByText('0 results')).toBeTruthy()
      expect(screen.getByRole('heading', { name: 'Nothing matched your search' })).toBeTruthy()
      expect(loadMoreButton()).toBe(null)
    })

    it.each([
      ['undefined', undefined],
      ['null', null],
      ['NaN', Number.NaN],
      ['a string', '45'],
      ['smaller than the loaded results', 1],
    ])('falls back to the loaded results when the total is %s', (_label, totalCount) => {
      renderSearch({ results: twoPosts, totalCount, hasSearched: true })
      expect(screen.getByText('2 results')).toBeTruthy()
    })

    it('shows no Load more when all results are listed', () => {
      renderSearch({ results: twoPosts, totalCount: 2, hasSearched: true })
      expect(loadMoreButton()).toBe(null)
    })

    it('shows Load more below the results when there is more to load', () => {
      const { container } = renderSearch({ results: twoPosts, totalCount: 45, hasMore: true, hasSearched: true })
      const button = screen.getByRole('button', { name: 'Load more' })
      expect(button.disabled).toBe(false)
      expect(button.className).toContain('w-full')
      const lastCard = container.querySelectorAll('article')[1]
      expect(lastCard.compareDocumentPosition(button) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    })

    it('hides Load more while a search is loading or after a search error', () => {
      const { rerender } = renderSearch({ results: twoPosts, totalCount: 45, hasMore: true, hasSearched: true, loading: true })
      expect(loadMoreButton()).toBe(null)
      rerender(
        <SearchPage
          query=""
          results={twoPosts}
          loading={false}
          error="Could not search videos."
          hasSearched
          totalCount={45}
          hasMore
          renderPost={renderPost}
          onQueryChange={vi.fn()}
          onSearch={vi.fn()}
          onClear={vi.fn()}
        />,
      )
      expect(loadMoreButton()).toBe(null)
    })

    it('reads Loading… and is disabled while a page loads', () => {
      renderSearch({ results: twoPosts, totalCount: 45, hasMore: true, loadingMore: true, hasSearched: true })
      expect(screen.getByRole('button', { name: 'Loading…' }).disabled).toBe(true)
    })

    it('shows the Load more error as an alert above the button', () => {
      renderSearch({
        results: twoPosts,
        totalCount: 45,
        hasMore: true,
        loadMoreError: 'Couldn’t load more results.',
        hasSearched: true,
      })
      const alert = screen.getByRole('alert')
      expect(alert.textContent).toBe('Couldn’t load more results.')
      const button = screen.getByRole('button', { name: 'Load more' })
      expect(alert.compareDocumentPosition(button) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
      expect(screen.getByText('45 results')).toBeTruthy()
    })

    it('calls onLoadMore on a click', () => {
      const onLoadMore = vi.fn()
      renderSearch({ results: twoPosts, totalCount: 45, hasMore: true, hasSearched: true, onLoadMore })
      fireEvent.click(screen.getByRole('button', { name: 'Load more' }))
      expect(onLoadMore).toHaveBeenCalledTimes(1)
    })
  })
})
