import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'

vi.mock('@clerk/react', () => import('./helpers/clerkStub'))

import { CommentNode } from '../comments/CommentNode'
import { VideoDetailPage } from '../detail/VideoDetailPage'
import { COMMENT_MAX_LENGTH, DESCRIPTION_MAX_LENGTH } from '../textLimits'
import PostVideoPage from '../upload/PostVideoPage'
import { useUploadForm } from '../upload/useUploadForm'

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

function PostHarness() {
  const form = useUploadForm({
    authFetch: vi.fn(),
    apiBase: 'http://api.test',
    identityPayload: { clerk_user_id: 'u1' },
    userId: 'u1',
    onUploaded: vi.fn(),
  })
  return <PostVideoPage form={form} onBack={() => {}} />
}

describe('text limits', () => {
  it('exports 2000 for comments and 5000 for descriptions', () => {
    expect(COMMENT_MAX_LENGTH).toBe(2000)
    expect(DESCRIPTION_MAX_LENGTH).toBe(5000)
  })

  it('limits the Post Video description to 5000 and keeps the title at 255', () => {
    render(<PostHarness />)
    expect(screen.getByPlaceholderText('Tell people what happened...').maxLength).toBe(5000)
    expect(document.querySelector('input[maxlength="255"]')).toBeTruthy()
  })

  it('limits the detail page comment box to 2000', () => {
    const video = { id: 'v1', title: 'Dash', username: 'alice', created_at: '2026-12-16T11:00:00Z' }
    render(
      <VideoDetailPage
        video={video}
        loading={false}
        now={Date.parse('2026-12-16T12:00:00Z')}
        canOpenIncident={false}
        canRequestAnalysis={false}
        canReview={false}
        onBack={vi.fn()}
        onBackToFeed={vi.fn()}
        onOpenIncident={vi.fn()}
        onRequestAnalysis={vi.fn()}
        onDecideApproval={vi.fn()}
        onToggleTags={vi.fn()}
        comments={fakeComments()}
      />,
    )
    expect(screen.getByPlaceholderText('Add a comment...').maxLength).toBe(2000)
  })

  it('limits the reply box to 2000', () => {
    const comment = { id: 'c1', text: 'Hi', username: 'alice', likes_count: 0, created_at: '2026-12-16T11:00:00Z', replies: [] }
    render(
      <CommentNode
        comment={comment}
        videoId="v1"
        now={Date.parse('2026-12-16T12:00:00Z')}
        comments={fakeComments({ replyComposerOpenByCommentId: { c1: true } })}
      />,
    )
    expect(screen.getByPlaceholderText('Reply to @alice').maxLength).toBe(2000)
  })
})
