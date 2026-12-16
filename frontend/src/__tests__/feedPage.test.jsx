import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import { FeedPage } from '../feed/FeedPage'

const renderPost = (post) => <article key={post.id}>{post.title}</article>

const renderFeed = (props = {}) => {
  const callbacks = {
    onRetry: vi.fn(),
    onGoToPostVideo: vi.fn(),
    onLoadMore: vi.fn(),
  }
  const result = render(
    <FeedPage posts={[]} feedStatus="loaded" renderPost={renderPost} {...callbacks} {...props} />,
  )
  return { ...result, callbacks }
}

const twoPosts = [
  { id: 'p1', title: 'First clip' },
  { id: 'p2', title: 'Second clip' },
]

describe('FeedPage', () => {
  it('shows the loading state', () => {
    renderFeed({ feedStatus: 'loading' })
    expect(screen.getByText('Loading the feed…')).toBeTruthy()
  })

  it('shows the error state, and Try again retries', () => {
    const { callbacks } = renderFeed({ feedStatus: 'error' })
    expect(screen.getByText('Couldn’t load the feed')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(callbacks.onRetry).toHaveBeenCalledTimes(1)
  })

  it('shows the reconnecting state, and Try again retries', () => {
    const { callbacks } = renderFeed({ feedStatus: 'unavailable' })
    expect(screen.getByRole('heading', { name: 'Service unavailable, retrying' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(callbacks.onRetry).toHaveBeenCalledTimes(1)
  })

  it('shows the empty state, and Go to Post Video navigates', () => {
    const { callbacks } = renderFeed({ feedStatus: 'loaded' })
    expect(screen.getByText('Your feed is empty')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Go to Post Video' }))
    expect(callbacks.onGoToPostVideo).toHaveBeenCalledTimes(1)
  })

  it('renders one card per post through renderPost', () => {
    const { container } = renderFeed({ posts: twoPosts })
    expect(container.querySelectorAll('article')).toHaveLength(2)
    expect(screen.getByText('First clip')).toBeTruthy()
    expect(screen.getByText('Second clip')).toBeTruthy()
    expect(screen.queryByText('Your feed is empty')).toBe(null)
    expect(screen.queryByRole('button', { name: 'Load more' })).toBe(null)
  })

  it('keeps the list and adds a status notice while reconnecting', () => {
    renderFeed({ posts: twoPosts, feedStatus: 'unavailable' })
    expect(screen.getByRole('status').textContent).toBe('Service unavailable, retrying')
    expect(screen.getByText('First clip')).toBeTruthy()
  })

  it('loads more when there is another page', () => {
    const { callbacks, unmount } = renderFeed({ posts: twoPosts, hasMore: true })
    fireEvent.click(screen.getByRole('button', { name: 'Load more' }))
    expect(callbacks.onLoadMore).toHaveBeenCalledTimes(1)
    unmount()

    renderFeed({ posts: twoPosts, hasMore: true, loadingMore: true, loadMoreError: 'Couldn’t load more videos.' })
    expect(screen.getByRole('button', { name: 'Loading…' }).disabled).toBe(true)
    expect(screen.getByRole('alert').textContent).toBe('Couldn’t load more videos.')
  })
})
