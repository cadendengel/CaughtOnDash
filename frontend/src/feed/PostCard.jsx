// One video card, used by the Feed and Search pages. It shows what it is
// given and reads no App state: App passes the per-post values and the
// handlers, which receive post.id (onShare receives the post).
import { AiSummary, AnalysisStatus, DashcamBadge, TagPills } from '../components/VideoInfo'
import { VIDEO_PREPARING, formatTimestamp, getDisplayName, getHandle } from '../videoFormat'
import {
  ACTION_ROW,
  ANALYSIS_ERROR,
  AUTHOR_HANDLE,
  AUTHOR_NAME,
  CARD,
  GHOST_BTN,
  GHOST_BTN_ACTIVE,
  TITLE_LINK,
  VIDEO,
  VIDEO_PLACEHOLDER,
} from '../ui'

export function PostCard({
  post,
  now,
  tagsExpanded,
  onToggleTags,
  onOpenDetail,
  onPlay,
  onToggleLike,
  likeLoading,
  shareStatus,
  onShare,
  canRequestAnalysis,
  canReview,
  analysisLoading,
  analysisError,
  onRequestAnalysis,
  onDecideApproval,
}) {
  return (
    <article className={`${CARD} overflow-hidden p-5 max-[640px]:p-5`}>
      <div className="flex items-start justify-between gap-2 pb-0.5 max-[640px]:flex-col max-[640px]:gap-3">
        <div className="grid min-w-0 gap-0.5 wrap-anywhere">
          <span className={AUTHOR_NAME}>{getDisplayName(post)}</span>
          <span className={AUTHOR_HANDLE}>@{getHandle(post)}</span>
        </div>
        <span className="shrink-0 text-muted">{formatTimestamp(post.created_at, now)}</span>
      </div>

      <h2 className="mt-2 text-[clamp(1.15rem,1.6vw,1.5rem)] font-bold leading-tight text-ink"><button type="button" className={`${TITLE_LINK} wrap-anywhere`} onClick={() => onOpenDetail(post.id)}>{post.title}</button></h2>

      <TagPills tags={post.tags || []} expanded={tagsExpanded} onToggle={() => onToggleTags(post.id)} />
      <AnalysisStatus post={post} />

      {post.playback_url ? (
        <video
          className={VIDEO}
          controls
          playsInline
          preload="metadata"
          poster={post.thumbnail_url || undefined}
          onPlay={() => onPlay(post.id)}
        >
          <source src={post.playback_url} type="video/mp4" />
          Your browser does not support the video tag.
        </video>
      ) : (
        <div className={VIDEO_PLACEHOLDER}>
          {post.preparing ? VIDEO_PREPARING : 'Video not available yet.'}
        </div>
      )}

      {/* Below the video, not above it. These describe the clip, so putting
          four blocks between the title and the thing they describe pushed the
          actual content off the first screen. */}
      <DashcamBadge post={post} />
      <AiSummary post={post} />

      <div className={ACTION_ROW}>
        <button
          type="button"
          className={post.liked ? `${GHOST_BTN} ${GHOST_BTN_ACTIVE}` : GHOST_BTN}
          onClick={() => onToggleLike(post.id)}
          disabled={likeLoading}
          aria-pressed={Boolean(post.liked)}
        >
          {post.liked ? 'Unlike' : 'Like'} · {post.likes_count || 0}
        </button>
        <button
          type="button"
          className={GHOST_BTN}
          onClick={() => onOpenDetail(post.id)}
        >
          Comment · {post.comments_count || 0}
        </button>
        <button type="button" className={GHOST_BTN} onClick={() => onShare(post)}>
          {shareStatus === 'shared' ? 'Copied' : 'Share'}
        </button>
        {canRequestAnalysis ? (
          <button
            type="button"
            className={GHOST_BTN}
            onClick={() => onRequestAnalysis(post.id)}
            disabled={analysisLoading}
          >
            {analysisLoading ? 'Queueing...' : 'Re-analyze'}
          </button>
        ) : null}
        {canReview ? (
          <>
            <button
              type="button"
              className={GHOST_BTN}
              onClick={() => onDecideApproval(post.id, true)}
              disabled={analysisLoading}
            >
              {analysisLoading ? 'Working...' : 'Start analysis'}
            </button>
            <button
              type="button"
              className={GHOST_BTN}
              onClick={() => onDecideApproval(post.id, false)}
              disabled={analysisLoading}
            >
              Skip
            </button>
          </>
        ) : null}
      </div>

      {analysisError ? (
        <p className={ANALYSIS_ERROR}>{analysisError}</p>
      ) : null}
    </article>
  )
}
