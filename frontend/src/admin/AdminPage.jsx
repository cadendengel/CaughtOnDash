import { AllVideosPanel } from './AllVideosPanel'
import { ModerationPanel } from './ModerationPanel'
import { TagEditor } from './TagEditor'
import { CommentNode } from '../comments/CommentNode'
import { CommentsLoadError } from '../comments/CommentsLoadError'
import { AnalysisStatus, TagPills } from '../components/VideoInfo'
import {
  ACTION_ROW,
  AUTHOR_HANDLE,
  AUTHOR_NAME,
  CARD,
  CARD_COPY,
  COMMENTS_EMPTY,
  COMMENTS_PANEL,
  DANGER_BTN,
  EYEBROW,
  FORM_MESSAGE_ERROR,
  PAGE_CONTENT,
  PAGE_HEADING,
  TITLE_LINK,
  VIDEO_META,
} from '../ui'
import { formatTimestamp, getDisplayName, getHandle } from '../videoFormat'

// The Admin page: the moderation queue, the all-videos table and every post
// with its tag editor, Delete post and comment thread. adminPosts is the
// useAdminPosts return value and comments the useComments one; both live in
// App so unsaved tag drafts survive leaving the page.
export function AdminPage({
  posts,
  now,
  comments,
  adminPosts,
  tagsExpandedByPostId,
  onToggleTags,
  onOpenDetail,
  moderation,
  moderationError,
  onRetryAnalysis,
  onDecideModeration,
  busyById,
  allVideos,
  allVideosError,
  allVideosLoading,
  allVideosSort,
  onSortAllVideos,
}) {
  // grid-cols-1 is minmax(0, 1fr): without it the grid's column grows to its
  // widest child (the all-videos table, a file-name title) and the whole page
  // scrolls sideways on a phone.
  return (
    <section className={`${PAGE_CONTENT} grid-cols-1`}>
      <div className={PAGE_HEADING}>
        <h2>Admin</h2>
        <p>Admin-only moderation tools for posts, comments, and replies.</p>
      </div>

      <ModerationPanel
        moderation={moderation}
        error={moderationError}
        onRetry={onRetryAnalysis}
        onDecide={onDecideModeration}
        onOpenDetail={(videoId) => onOpenDetail(videoId)}
        busyById={busyById}
      />

      <AllVideosPanel
        allVideos={allVideos}
        error={allVideosError}
        loading={allVideosLoading}
        sort={allVideosSort}
        onSort={onSortAllVideos}
        onOpenDetail={(videoId) => onOpenDetail(videoId)}
        now={now}
      />

      {posts.length === 0 ? (
        <div className={`${CARD} p-6 ${CARD_COPY}`}>
          <p className={EYEBROW}>Nothing to moderate</p>
          <h3>No posts available</h3>
          <p>When content appears, it will show here with delete controls.</p>
        </div>
      ) : (
        <div className="grid gap-4">
          {posts.map((post) => (
            <article key={post.id} className={`${CARD} grid grid-cols-1 gap-3 overflow-hidden p-5 max-[640px]:p-5`}>
              <div className="flex items-start justify-between gap-2 pb-0.5 max-[640px]:flex-col max-[640px]:gap-3">
                <div className="grid gap-0.5 wrap-anywhere">
                  <span className={AUTHOR_NAME}>{getDisplayName(post)}</span>
                  <span className={AUTHOR_HANDLE}>@{getHandle(post)}</span>
                </div>
                <span className="shrink-0 text-muted">{formatTimestamp(post.created_at, now)}</span>
              </div>

              <h2 className="mt-2 text-[clamp(1.15rem,1.6vw,1.5rem)] font-bold leading-tight text-ink"><button type="button" className={`${TITLE_LINK} wrap-anywhere`} onClick={() => onOpenDetail(post.id)}>{post.title}</button></h2>

              <TagPills tags={adminPosts.adminTagEditsByPostId[post.id] || post.tags || []} editable expanded={tagsExpandedByPostId[post.id]} onToggle={() => onToggleTags(post.id)} />

              {tagsExpandedByPostId[post.id] ? (
                <TagEditor
                  videoId={post.id}
                  tags={post.tags || []}
                  edits={adminPosts.adminTagEditsByPostId[post.id]}
                  draft={adminPosts.adminTagDraftsByPostId[post.id]}
                  saving={adminPosts.adminTagSavingByPostId[post.id]}
                  onDraft={(value) => adminPosts.updateAdminTagDraft(post.id, value)}
                  onAdd={() => adminPosts.addAdminTag(post.id)}
                  onRemove={(index) => adminPosts.removeAdminTag(post.id, index)}
                  onSave={() => adminPosts.saveAdminTags(post.id)}
                  onCollapse={() => onToggleTags(post.id)}
                />
              ) : null}

              <AnalysisStatus post={post} />

              <div className={VIDEO_META}>
                <span>{post.duration_seconds ? `${post.duration_seconds}s` : 'Duration unavailable'}</span>
                <span>{post.views || 0} view{post.views === 1 ? '' : 's'}</span>
                <span>{post.likes_count || 0} like{post.likes_count === 1 ? '' : 's'}</span>
                <span>{post.comments_count || 0} comment{post.comments_count === 1 ? '' : 's'}</span>
              </div>

              <div className={`${ACTION_ROW} mt-0`}>
                <button type="button" className={DANGER_BTN} onClick={() => adminPosts.deleteAdminVideo(post.id)}>
                  Delete post
                </button>
              </div>

              {adminPosts.adminErrorByPostId?.[post.id] ? (
                <p role="alert" className={FORM_MESSAGE_ERROR}>{adminPosts.adminErrorByPostId[post.id]}</p>
              ) : null}

              <div className={`${COMMENTS_PANEL} mt-0 rounded-panel p-4 max-[640px]:p-3`}>
                {comments.loadingCommentsByPostId[post.id] ? (
                  <p className={COMMENTS_EMPTY}>Loading comments...</p>
                ) : null}

                {!comments.loadingCommentsByPostId[post.id] && comments.commentsErrorByPostId[post.id] ? (
                  <CommentsLoadError onRetry={() => comments.loadComments(post.id)} />
                ) : null}

                {!comments.loadingCommentsByPostId[post.id] &&
                !comments.commentsErrorByPostId[post.id] &&
                (comments.commentsByPostId[post.id] || []).length === 0 ? (
                  <p className={COMMENTS_EMPTY}>No comments yet.</p>
                ) : null}

                <div className="grid gap-2">
                  {(comments.commentsByPostId[post.id] || []).map((comment) => (
                    <CommentNode key={comment.id} comment={comment} videoId={post.id} showAdminActions comments={comments} now={now} />
                  ))}
                </div>
              </div>
            </article>
          ))}
        </div>
      )}
    </section>
  )
}
