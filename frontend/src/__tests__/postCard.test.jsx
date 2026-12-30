import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import { PostCard } from '../feed/PostCard'
import { TAG_PILL } from '../ui'

const NOW = new Date('2026-12-16T12:00:00Z').getTime()

const handlers = () => ({
  onToggleTags: vi.fn(),
  onOpenDetail: vi.fn(),
  onPlay: vi.fn(),
  onToggleLike: vi.fn(),
  onShare: vi.fn(),
  onRequestAnalysis: vi.fn(),
  onDecideApproval: vi.fn(),
})

const renderCard = (post, props = {}) => {
  const callbacks = handlers()
  const result = render(<PostCard post={post} now={NOW} {...callbacks} {...props} />)
  return { ...result, callbacks }
}

const fullPost = {
  id: 'p1',
  title: 'Red light runner',
  created_at: '2026-12-16T11:00:00Z',
  tags: ['red-light'],
  playback_url: 'https://example.test/p1.mp4',
  likes_count: 2,
  comments_count: 1,
}

describe('PostCard', () => {
  it('shows an old or unfinished video with only id, title and created_at', () => {
    const { container } = renderCard({ id: 'p1', title: 'Old clip', created_at: '2026-12-16T11:00:00Z' })
    expect(screen.getByText('Old clip')).toBeTruthy()
    expect(screen.getByText('Video not available yet.')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Like · 0' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Comment · 0' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Share' })).toBeTruthy()
    expect(container.querySelector('video')).toBe(null)
    // TagPills renders nothing (no pill spans, no toggle button) for a post without tags.
    const pills = (root) => [...root.querySelectorAll('span, button')].filter((el) => el.className.includes(TAG_PILL))
    expect(pills(container)).toHaveLength(0)
    // The same query does find the pill on a post that has tags.
    const tagged = render(<PostCard post={fullPost} now={NOW} {...handlers()} />)
    expect(pills(tagged.container)).toHaveLength(1)
  })

  it('says that a new video is being prepared', () => {
    const { container } = renderCard({ ...fullPost, playback_url: '', preparing: true })
    expect(screen.getByText('This video is being prepared.')).toBeTruthy()
    expect(screen.queryByText('Video not available yet.')).toBe(null)
    expect(container.querySelector('video')).toBe(null)
  })

  it('plays the video and reports the play', () => {
    const { container, callbacks } = renderCard(fullPost)
    const video = container.querySelector('video')
    expect(video).toBeTruthy()
    expect(screen.getByText('red-light')).toBeTruthy()
    fireEvent.play(video)
    expect(callbacks.onPlay).toHaveBeenCalledWith('p1')
  })

  // jsdom has no layout, so this checks the class that wraps a one-word title
  // (a file name) inside the card instead of clipping it on a phone.
  it('lets a long one-word title wrap inside the card', () => {
    const title = `Night_drive_${'x'.repeat(90)}`
    renderCard({ ...fullPost, title })
    expect(screen.getByRole('button', { name: title }).className.split(' ')).toContain('wrap-anywhere')
  })

  // Same for the poster's name and handle above the title.
  it('lets a long one-word poster name wrap inside the card', () => {
    const name = `Night_drive_${'x'.repeat(90)}`
    renderCard({ ...fullPost, display_name: name, username: name })
    for (const text of [name, `@${name}`]) {
      expect(screen.getByText(text).parentElement.className.split(' ')).toContain('wrap-anywhere')
    }
    // The time beside the name keeps its one line.
    expect(screen.getByText(name).parentElement.nextElementSibling.className.split(' ')).toContain('shrink-0')
  })

  it('lets a long one-word author name and handle wrap inside the card', () => {
    const name = `Night_drive_${'x'.repeat(90)}`
    renderCard({ ...fullPost, display_name: name, username: name })
    const block = screen.getByText(name).parentElement
    expect(screen.getByText(`@${name}`).parentElement).toBe(block)
    expect(block.className.split(' ')).toEqual(expect.arrayContaining(['min-w-0', 'wrap-anywhere']))
    // On a wide screen the header is a row: the time must not be squeezed.
    expect(block.nextElementSibling.className.split(' ')).toContain('shrink-0')
  })

  it('opens the detail from the title and the Comment button', () => {
    const { callbacks } = renderCard(fullPost)
    fireEvent.click(screen.getByRole('button', { name: 'Red light runner' }))
    expect(callbacks.onOpenDetail).toHaveBeenCalledWith('p1')
    fireEvent.click(screen.getByRole('button', { name: 'Comment · 1' }))
    expect(callbacks.onOpenDetail).toHaveBeenCalledTimes(2)
  })

  it('shows the summary after the dashcam badge, without the heading or the note', () => {
    renderCard({
      ...fullPost,
      ai_summary: 'A car ran the light.',
      dashcam_classification: { looks_like_dashcam: true },
    })
    const summary = screen.getByText('A car ran the light.')
    const badge = screen.getByText('Looks like dashcam footage').parentElement
    expect(badge.nextElementSibling).toBe(summary)
    expect(screen.queryByText('What happened in this video')).toBe(null)
    expect(screen.queryByText('Written automatically from the video. It can be wrong.')).toBe(null)
  })

  it('likes and unlikes', () => {
    const { callbacks, unmount } = renderCard(fullPost)
    const like = screen.getByRole('button', { name: 'Like · 2' })
    expect(like.getAttribute('aria-pressed')).toBe('false')
    fireEvent.click(like)
    expect(callbacks.onToggleLike).toHaveBeenCalledWith('p1')
    unmount()

    renderCard({ ...fullPost, liked: true, likes_count: 3 })
    const unlike = screen.getByRole('button', { name: 'Unlike · 3' })
    expect(unlike.getAttribute('aria-pressed')).toBe('true')
  })

  it('disables Like while a like is in flight', () => {
    renderCard(fullPost, { likeLoading: true })
    expect(screen.getByRole('button', { name: 'Like · 2' }).disabled).toBe(true)
  })

  it('shares the post and shows Copied once shared', () => {
    const { callbacks, unmount } = renderCard(fullPost)
    fireEvent.click(screen.getByRole('button', { name: 'Share' }))
    expect(callbacks.onShare).toHaveBeenCalledWith(fullPost)
    unmount()

    renderCard(fullPost, { shareStatus: 'shared' })
    expect(screen.getByRole('button', { name: 'Copied' })).toBeTruthy()
  })

  it('offers Start analysis and Skip to a reviewer', () => {
    const { callbacks } = renderCard(fullPost, { canReview: true })
    fireEvent.click(screen.getByRole('button', { name: 'Start analysis' }))
    expect(callbacks.onDecideApproval).toHaveBeenCalledWith('p1', true)
    fireEvent.click(screen.getByRole('button', { name: 'Skip' }))
    expect(callbacks.onDecideApproval).toHaveBeenCalledWith('p1', false)
    expect(screen.queryByRole('button', { name: 'Re-analyze' })).toBe(null)
  })

  it('offers Re-analyze, and shows it queueing', () => {
    const { callbacks, unmount } = renderCard(fullPost, { canRequestAnalysis: true })
    fireEvent.click(screen.getByRole('button', { name: 'Re-analyze' }))
    expect(callbacks.onRequestAnalysis).toHaveBeenCalledWith('p1')
    unmount()

    renderCard(fullPost, { canRequestAnalysis: true, analysisLoading: true })
    expect(screen.getByRole('button', { name: 'Queueing...' }).disabled).toBe(true)
  })

  it('hides the analysis buttons from everyone else', () => {
    renderCard(fullPost)
    expect(screen.queryByRole('button', { name: 'Re-analyze' })).toBe(null)
    expect(screen.queryByRole('button', { name: 'Start analysis' })).toBe(null)
    expect(screen.queryByRole('button', { name: 'Skip' })).toBe(null)
  })

  it('shows the analysis error', () => {
    renderCard(fullPost, { analysisError: 'Nope' })
    expect(screen.getByText('Nope')).toBeTruthy()
  })

  it('keeps its narrow-screen layout classes', () => {
    const { container } = renderCard(fullPost)
    const article = container.querySelector('article')
    expect(article.classList.contains('overflow-hidden')).toBe(true)
    expect(article.classList.contains('p-5')).toBe(true)
    expect(article.classList.contains('max-[640px]:p-5')).toBe(true)
    expect(article.firstElementChild.classList.contains('max-[640px]:flex-col')).toBe(true)
  })
})
