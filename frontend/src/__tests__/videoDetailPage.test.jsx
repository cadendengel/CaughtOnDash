import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import { VideoDetailPage } from '../detail/VideoDetailPage'

const NOW = new Date('2026-12-16T12:00:00Z').getTime()

const handlers = () => ({
  onBack: vi.fn(),
  onBackToFeed: vi.fn(),
  onOpenIncident: vi.fn(),
  onRequestAnalysis: vi.fn(),
  onDecideApproval: vi.fn(),
  onToggleTags: vi.fn(),
})

// A stand-in for the useComments return value: the list and form fields the
// page reads, plus the fields CommentNode reads.
const fakeComments = (overrides = {}) => ({
  isAdmin: false,
  commentsByPostId: {},
  commentsErrorByPostId: {},
  loadingCommentsByPostId: {},
  commentDraftsByPostId: {},
  commentLoadingByPostId: {},
  setCommentDraft: vi.fn(),
  submitComment: vi.fn(),
  commentLikeLoadingByCommentId: {},
  replyComposerOpenByCommentId: {},
  replyDraftsByCommentId: {},
  replyLoadingByCommentId: {},
  toggleCommentLike: vi.fn(),
  openReplyComposer: vi.fn(),
  closeReplyComposer: vi.fn(),
  setReplyDraft: vi.fn(),
  submitReply: vi.fn(),
  deleteComment: vi.fn(),
  loadComments: vi.fn(async () => {}),
  ...overrides,
})

const renderPage = (props = {}) => {
  const callbacks = handlers()
  const comments = props.comments || fakeComments()
  const result = render(
    <VideoDetailPage
      video={null}
      loading={false}
      now={NOW}
      canOpenIncident={false}
      canRequestAnalysis={false}
      canReview={false}
      {...callbacks}
      {...props}
      comments={comments}
    />,
  )
  return { ...result, callbacks, comments }
}

const playable = {
  id: 'v1',
  title: 'Truck cuts in',
  views: 3,
  playback_url: 'https://example.test/v1.mp4',
  ai_events: [{ label: 'truck', timestamp_seconds: 12 }],
}

// jsdom does not implement media playback: stub the player per element.
const stubPlayer = (video, readyState) => {
  Object.defineProperty(video, 'readyState', { configurable: true, get: () => readyState })
  Object.defineProperty(video, 'currentTime', { configurable: true, writable: true, value: 0 })
  video.play = vi.fn(() => Promise.resolve())
  video.load = vi.fn()
  return video
}

describe('VideoDetailPage', () => {
  it('lets a title of one long word wrap instead of widening the page', () => {
    const title = `Night_drive_${'x'.repeat(90)}`
    const { container } = renderPage({ video: { ...playable, title } })

    // jsdom does no layout, so this checks the classes that do the wrapping.
    expect(screen.getByRole('heading', { name: title }).className.split(' ')).toContain('wrap-anywhere')
    expect(container.querySelector('section').className.split(' ')).toContain('grid-cols-1')
  })

  it('shows the loading state', () => {
    renderPage({ loading: true })
    expect(screen.getByText('Loading video details…')).toBeTruthy()
  })

  it('shows Video not found, whose Back to Feed calls onBackToFeed', () => {
    const { callbacks } = renderPage({ video: null })
    expect(screen.getByText('Video not found')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Back to Feed' }))
    expect(callbacks.onBackToFeed).toHaveBeenCalledTimes(1)
    expect(callbacks.onBack).not.toHaveBeenCalled()
  })

  it('renders an old or unanalyzed video with only id, title and views', () => {
    const { container } = renderPage({ video: { id: 'v1', title: 'Old clip', views: 5 } })
    expect(screen.getByText('Old clip')).toBeTruthy()
    expect(screen.getByText('Video not available yet.')).toBeTruthy()
    expect(screen.getByText('0 likes')).toBeTruthy()
    expect(screen.getByText('0 shares')).toBeTruthy()
    expect(screen.getByText('Duration unavailable')).toBeTruthy()
    expect(screen.queryByText('What the analysis saw')).toBe(null)
    expect(container.querySelector('video')).toBe(null)
  })

  it.each([
    [1, ['1 view', '1 like', '1 comment', '1 share']],
    [0, ['0 views', '0 likes', '0 comments', '0 shares']],
    [2, ['2 views', '2 likes', '2 comments', '2 shares']],
  ])('words the counts for a count of %i', (count, texts) => {
    renderPage({
      video: { ...playable, views: count, likes_count: count, comments_count: count, shares_count: count },
    })
    for (const text of texts) {
      expect(screen.getByText(text)).toBeTruthy()
    }
  })

  it.each([
    ['missing', {}],
    ['null', { likes_count: null, comments_count: null, shares_count: null }],
  ])('shows 0 with the plural when the like, comment and share counts are %s', (_, fields) => {
    renderPage({ video: { ...playable, ...fields } })
    for (const text of ['0 likes', '0 comments', '0 shares']) {
      expect(screen.getByText(text)).toBeTruthy()
    }
  })

  it('wraps a title that is one long word, so a phone does not scroll sideways', () => {
    const title = `Night_drive_${'x'.repeat(90)}`
    renderPage({ video: { ...playable, title } })
    expect(screen.getByRole('heading', { name: title }).className.split(' ')).toContain('wrap-anywhere')
  })

  it('says that a new video is being prepared, and plays the original for its owner', () => {
    const { container, unmount } = renderPage({ video: { id: 'v1', title: 'New clip', views: 0, preparing: true } })
    expect(screen.getByText('This video is being prepared.')).toBeTruthy()
    expect(container.querySelector('video')).toBe(null)
    unmount()
    const owner = renderPage({ video: { ...playable, preparing: true } })
    expect(owner.container.querySelector('video')).toBeTruthy()
    expect(screen.queryByText('This video is being prepared.')).toBe(null)
  })

  it('offers the original only where it is allowed, and shows why it did not open', () => {
    const { unmount } = renderPage({ video: playable })
    expect(screen.queryByRole('button', { name: 'Open original' })).toBe(null)
    unmount()
    const onOpenOriginal = vi.fn()
    renderPage({ video: playable, canOpenOriginal: true, onOpenOriginal, originalError: 'Could not open it.' })
    fireEvent.click(screen.getByRole('button', { name: 'Open original' }))
    expect(onOpenOriginal).toHaveBeenCalledWith('v1')
    expect(screen.getByText('Could not open it.')).toBeTruthy()
  })

  it('shows the muted times to a visitor, and seeks from the controls of the owner', () => {
    const voices = { muted: [[10, 12]] }
    const { unmount } = renderPage({ video: { ...playable, voices } })
    expect(screen.getByText('0:10 to 0:12')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Save sound' })).toBe(null)
    unmount()
    const choice = { off: false, parts: [{ start: 10, end: 12, muted: true }] }
    const { container } = renderPage({
      video: { ...playable, voices: { ...voices, choice, state: 'ready' } },
      canMuteVoices: true,
      onSaveVoices: vi.fn(),
    })
    const player = stubPlayer(container.querySelector('video'), 1)
    fireEvent.click(screen.getByRole('button', { name: 'Listen from 0:10' }))
    expect(player.currentTime).toBe(8)
  })

  it('loads the approved copy in place of the original', () => {
    const page = (video) => (
      <VideoDetailPage {...handlers()} video={{ ...playable, ...video }} now={NOW} comments={fakeComments()} />
    )
    const { container, rerender } = render(page({ playing_original: true }))
    const player = container.querySelector('video')
    rerender(page({ playing_original: true, likes_count: 1 }))
    expect(container.querySelector('video')).toBe(player)
    rerender(page({ playing_original: false, playback_url: 'https://x.test/copy.mp4' }))
    expect(container.querySelector('video')).not.toBe(player)
    expect(container.querySelector('source').getAttribute('src')).toBe('https://x.test/copy.mp4')
  })

  it('offers the blurring check only where it is allowed', () => {
    const { unmount } = renderPage({ video: playable })
    expect(screen.queryByRole('button', { name: 'Check the blurring' })).toBe(null)
    unmount()
    const onCheckBlurring = vi.fn()
    renderPage({ video: playable, canCheckBlurring: true, onCheckBlurring })
    fireEvent.click(screen.getByRole('button', { name: 'Check the blurring' }))
    expect(onCheckBlurring).toHaveBeenCalledTimes(1)
  })

  it('seeks and plays at once when the player has metadata', () => {
    const { container } = renderPage({ video: playable })
    const video = stubPlayer(container.querySelector('video'), 1)
    fireEvent.click(screen.getByRole('button', { name: '0:12' }))
    expect(video.currentTime).toBe(12)
    expect(video.play).toHaveBeenCalledTimes(1)
    expect(video.load).not.toHaveBeenCalled()
  })

  it('loads an unstarted player and seeks after loadedmetadata', () => {
    const { container } = renderPage({ video: playable })
    const video = stubPlayer(container.querySelector('video'), 0)
    fireEvent.click(screen.getByRole('button', { name: '0:12' }))
    expect(video.load).toHaveBeenCalledTimes(1)
    expect(video.play).not.toHaveBeenCalled()
    expect(video.currentTime).toBe(0)
    fireEvent(video, new Event('loadedmetadata'))
    expect(video.currentTime).toBe(12)
    expect(video.play).toHaveBeenCalledTimes(1)
    // The listener runs once.
    fireEvent(video, new Event('loadedmetadata'))
    expect(video.play).toHaveBeenCalledTimes(1)
  })

  it('swallows a rejected play()', async () => {
    const { container } = renderPage({ video: playable })
    const video = stubPlayer(container.querySelector('video'), 1)
    const rejected = Promise.reject(new Error('NotAllowedError'))
    const catchSpy = vi.spyOn(rejected, 'catch')
    video.play = vi.fn(() => rejected)
    fireEvent.click(screen.getByRole('button', { name: '0:12' }))
    expect(video.currentTime).toBe(12)
    expect(catchSpy).toHaveBeenCalledTimes(1)
    await Promise.resolve()
  })

  it('shows Incident report and the review buttons by their flags', () => {
    const { callbacks } = renderPage({ video: playable, canOpenIncident: true, canReview: true })
    fireEvent.click(screen.getByRole('button', { name: 'Incident report' }))
    expect(callbacks.onOpenIncident).toHaveBeenCalledTimes(1)
    fireEvent.click(screen.getByRole('button', { name: 'Start analysis' }))
    expect(callbacks.onDecideApproval).toHaveBeenCalledWith('v1', true)
    fireEvent.click(screen.getByRole('button', { name: 'Skip' }))
    expect(callbacks.onDecideApproval).toHaveBeenCalledWith('v1', false)
    expect(screen.queryByRole('button', { name: 'Re-analyze' })).toBe(null)
  })

  it('shows Re-analyze when allowed and calls onRequestAnalysis with the id', () => {
    const { callbacks } = renderPage({ video: playable, canRequestAnalysis: true })
    fireEvent.click(screen.getByRole('button', { name: 'Re-analyze' }))
    expect(callbacks.onRequestAnalysis).toHaveBeenCalledWith('v1')
  })

  it('shows no owner or admin buttons with all flags false, and Back to Feed calls onBack', () => {
    const { callbacks } = renderPage({ video: playable })
    expect(screen.queryByRole('button', { name: 'Incident report' })).toBe(null)
    expect(screen.queryByRole('button', { name: 'Re-analyze' })).toBe(null)
    expect(screen.queryByRole('button', { name: 'Start analysis' })).toBe(null)
    fireEvent.click(screen.getByRole('button', { name: 'Back to Feed' }))
    expect(callbacks.onBack).toHaveBeenCalledTimes(1)
    expect(callbacks.onBackToFeed).not.toHaveBeenCalled()
  })

  it('shows the analysis error and the loading label', () => {
    renderPage({ video: playable, canReview: true, analysisLoading: true, analysisError: 'Queue is full' })
    expect(screen.getByText('Queue is full')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Working...' }).disabled).toBe(true)
  })

  // jsdom does no layout, so this only guards the class that lets the title wrap.
  it('lets a one-word title break instead of widening the page', () => {
    const title = `Night_drive_${'x'.repeat(90)}`
    renderPage({ video: { ...playable, title } })
    expect(screen.getByRole('heading', { level: 2, name: title }).classList.contains('wrap-anywhere')).toBe(true)
  })

  it('keeps the narrow-screen player and comments panel limits', () => {
    const { container } = renderPage({ video: playable })
    const video = container.querySelector('video')
    expect(video.classList.contains('detail-video')).toBe(true)
    expect(video.classList.contains('max-[640px]:max-h-[360px]')).toBe(true)
    const panel = screen.getByText('No comments yet. Be the first to reply.').parentElement
    expect(panel.classList.contains('max-[640px]:max-h-[52vh]')).toBe(true)
  })

  it.each([
    ['with underscores', `Night_drive_${'x'.repeat(90)}`],
    ['of 120 letters', 'y'.repeat(120)],
  ])('lets a description of one long word %s wrap', (_, description) => {
    renderPage({ video: { ...playable, title: 'Short title', description } })
    expect(screen.getByText(description).classList.contains('wrap-anywhere')).toBe(true)
  })

  it('lets an author name and handle of one long word wrap', () => {
    const name = `Night_drive_${'x'.repeat(90)}`
    renderPage({ video: { ...playable, display_name: name, username: name } })
    // Both lines inherit the wrapping from the author block.
    for (const text of [name, `@${name}`]) {
      expect(screen.getByText((_, node) => node.tagName === 'SPAN' && node.textContent === text)
        .closest('.wrap-anywhere')).toBeTruthy()
    }
  })

  it('renders comments through CommentNode and wires the comment form', () => {
    const comments = fakeComments({
      commentsByPostId: { v1: [{ id: 'c1', text: 'Great dashcam', username: 'alice', likes_count: 0 }] },
      commentDraftsByPostId: { v1: 'Nice' },
    })
    renderPage({ video: playable, comments })
    expect(screen.getByText('Great dashcam')).toBeTruthy()
    expect(screen.getByText('@alice')).toBeTruthy()
    expect(screen.queryByText('No comments yet. Be the first to reply.')).toBe(null)
    const input = screen.getByPlaceholderText('Add a comment...')
    expect(input.value).toBe('Nice')
    fireEvent.change(input, { target: { value: 'Nice clip' } })
    expect(comments.setCommentDraft).toHaveBeenCalledWith('v1', 'Nice clip')
    expect(screen.getByRole('button', { name: 'Post comment' })).toBeTruthy()
    fireEvent.submit(input.closest('form'))
    expect(comments.submitComment).toHaveBeenCalledWith('v1', expect.anything())
  })

  it('shows the load error instead of the empty text and retries only the comments', () => {
    const comments = fakeComments({ commentsErrorByPostId: { v1: true } })
    const { callbacks } = renderPage({ video: playable, comments })
    expect(screen.getByRole('alert').textContent).toBe('Couldn’t load comments.')
    expect(screen.queryByText('No comments yet. Be the first to reply.')).toBe(null)
    expect(screen.getByPlaceholderText('Add a comment...')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Post comment' })).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(comments.loadComments).toHaveBeenCalledTimes(1)
    expect(comments.loadComments).toHaveBeenCalledWith('v1')
    for (const callback of Object.values(callbacks)) {
      expect(callback).not.toHaveBeenCalled()
    }
  })

  it('keeps already loaded comments listed below the load error', () => {
    const comments = fakeComments({
      commentsErrorByPostId: { v1: true },
      commentsByPostId: { v1: [{ id: 'c1', text: 'Great dashcam', username: 'alice', likes_count: 0 }] },
    })
    renderPage({ video: playable, comments })
    expect(screen.getByRole('alert').textContent).toBe('Couldn’t load comments.')
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy()
    expect(screen.getByText('Great dashcam')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Post comment' })).toBeTruthy()
  })

  it('shows the empty text for a video with no comments and no error, and no error while loading', () => {
    const empty = renderPage({ video: playable, comments: fakeComments({ commentsByPostId: { v1: [] } }) })
    expect(screen.getByText('No comments yet. Be the first to reply.')).toBeTruthy()
    expect(screen.queryByRole('alert')).toBe(null)
    expect(screen.queryByRole('button', { name: 'Try again' })).toBe(null)
    empty.unmount()

    renderPage({
      video: playable,
      comments: fakeComments({ commentsErrorByPostId: { v1: true }, loadingCommentsByPostId: { v1: true } }),
    })
    expect(screen.getByText('Loading comments...')).toBeTruthy()
    expect(screen.queryByRole('alert')).toBe(null)
  })

  it('puts the summary with its heading and note directly under the player, then tags, badge and the rest', () => {
    const video = {
      ...playable,
      tags: ['red-light'],
      analysis_status: 'complete',
      ai_summary: 'A truck cut into the lane.',
      dashcam_classification: { looks_like_dashcam: true, reason: 'road objects' },
      description: 'On the ring road.',
    }
    const { container } = renderPage({ video })
    const heading = screen.getByRole('heading', { level: 3, name: 'What happened in this video' })
    const inOrder = [
      screen.getByText('Truck cuts in'),
      screen.getByText('Complete'),
      container.querySelector('video'),
      heading,
      screen.getByText('A truck cut into the lane.'),
      screen.getByText('Written automatically from the video. It can be wrong.'),
      screen.getByText('red-light'),
      screen.getByText('Looks like dashcam footage'),
      screen.getByText('What the analysis saw'),
      screen.getByText('On the ring road.'),
      screen.getByPlaceholderText('Add a comment...'),
    ]
    inOrder.slice(1).forEach((element, index) => {
      expect(inOrder[index].compareDocumentPosition(element)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    })
    expect(container.querySelector('video').nextElementSibling).toBe(heading.parentElement)
  })

  it('keeps the summary under the placeholder when there is no player', () => {
    renderPage({ video: { id: 'v1', title: 'Old clip', views: 5, ai_summary: 'Two cars passed.' } })
    const placeholder = screen.getByText('Video not available yet.')
    expect(placeholder.nextElementSibling.firstElementChild.textContent).toBe('What happened in this video')
  })

  it.each([
    ['missing', {}],
    ['null', { ai_summary: null }],
    ['empty', { ai_summary: '' }],
    ['blank', { ai_summary: '   ' }],
  ])('shows no summary heading or note when ai_summary is %s', (_, fields) => {
    const { container } = renderPage({ video: { ...playable, tags: ['red-light'], ...fields } })
    expect(screen.queryByText('What happened in this video')).toBe(null)
    expect(screen.queryByText('Written automatically from the video. It can be wrong.')).toBe(null)
    expect(container.querySelector('[title="Generated by automatic analysis"]')).toBe(null)
    expect(screen.getByText('Truck cuts in')).toBeTruthy()
    expect(screen.getByText('red-light')).toBeTruthy()
    expect(screen.getByPlaceholderText('Add a comment...')).toBeTruthy()
  })

  it('passes the tag state and toggle through', () => {
    const video = { ...playable, tags: ['a', 'b', 'c', 'd', 'e'] }
    const { callbacks, unmount } = renderPage({ video, tagsExpanded: false })
    expect(screen.queryByText('e')).toBe(null)
    fireEvent.click(screen.getByRole('button', { name: '+2 more' }))
    expect(callbacks.onToggleTags).toHaveBeenCalledWith('v1')
    unmount()
    renderPage({ video, tagsExpanded: true })
    expect(screen.getByText('e')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Hide tags' })).toBeTruthy()
  })

  it('seeks to a sound and passes the choice of the owner with the video id', () => {
    const onShareSounds = vi.fn()
    const sounds = { available: true, items: [{ sound: 'siren', t_seconds: 30, score: 0.9 }], shared: false }
    const view = renderPage({ video: { ...playable, sounds }, onShareSounds })
    expect(screen.queryByRole('checkbox')).toBe(null)
    const player = stubPlayer(view.container.querySelector('video'), 1)
    fireEvent.click(screen.getByRole('button', { name: '0:30' }))
    expect(player.currentTime).toBe(30)
    view.unmount()

    renderPage({ video: { ...playable, sounds }, onShareSounds, canShareSounds: true })
    fireEvent.click(screen.getByRole('checkbox', { name: 'Show this list to visitors' }))
    expect(onShareSounds).toHaveBeenCalledWith('v1', true)
  })
})
