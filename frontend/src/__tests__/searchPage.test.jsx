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
})
