// The video detail page: its loading, not-found and full views. It reads no
// App state: App passes the video, the per-video values and the handlers,
// which receive video.id. The permission flags are computed in App.
import { useRef } from 'react'
import { CommentNode } from '../comments/CommentNode'
import { CommentsLoadError } from '../comments/CommentsLoadError'
import { AiSummary, AnalysisStatus, DashcamBadge, DetectionTimeline, SoundList, TagPills } from '../components/VideoInfo'
import { COMMENT_MAX_LENGTH } from '../textLimits'
import { VIDEO_PREPARING, getDisplayName, getHandle } from '../videoFormat'
import { VoiceParts } from './VoiceParts'
import {
  ACTION_ROW,
  ANALYSIS_ERROR,
  AUTHOR_HANDLE,
  AUTHOR_NAME,
  COMMENTS_EMPTY,
  COMMENTS_PANEL,
  COMMENT_FORM,
  COMMENT_INPUT,
  FORM_ACTIONS,
  GHOST_BTN,
  PAGE_CONTENT,
  PAGE_HEADING,
  PRIMARY_BTN,
  SECONDARY_BTN,
  VIDEO_META,
  VIDEO_PLACEHOLDER,
} from '../ui'

export function VideoDetailPage({
  video,
  loading,
  comments,
  now,
  onBack,
  onBackToFeed,
  onOpenIncident,
  canOpenIncident,
  onCheckBlurring,
  canCheckBlurring,
  onOpenOriginal,
  canOpenOriginal,
  originalError,
  canRequestAnalysis,
  canReview,
  analysisLoading,
  analysisError,
  onRequestAnalysis,
  onDecideApproval,
  canShareSounds,
  shareSoundsLoading,
  shareSoundsError,
  onShareSounds,
  canMuteVoices,
  voicesLoading,
  voicesError,
  onSaveVoices,
  tagsExpanded,
  onToggleTags,
}) {
  const playerRef = useRef(null)

  // Jump the player to a detected moment.
  //
  // Seeking a video that has not loaded metadata yet silently does nothing, so
  // wait for it rather than appear to ignore the click. play() is best-effort:
  // browsers reject it without a user gesture, and the seek is the point.
  const seek = (seconds) => {
    const player = playerRef.current
    if (!player) {
      return
    }

    const jump = () => {
      player.currentTime = seconds
      const played = player.play()
      if (played && typeof played.catch === 'function') {
        played.catch(() => {})
      }
    }

    if (player.readyState >= 1) {
      jump()
      return
    }

    player.addEventListener('loadedmetadata', jump, { once: true })

    // readyState 0 means loading has not started, and a player that was told
    // not to preload will never fire loadedmetadata on its own -- the listener
    // above would wait forever. The player preloads metadata so this cannot
    // happen today, but it stops a change to that attribute turning every
    // marker into a dead click.
    if (player.readyState === 0) {
      player.load()
    }
  }

  if (loading) {
    return (
      <section className={PAGE_CONTENT}>
        <div className={PAGE_HEADING}>
          <h2>Loading…</h2>
        </div>
        <p>Loading video details…</p>
      </section>
    )
  }

  if (!video) {
    return (
      <section className={PAGE_CONTENT}>
        <div className={PAGE_HEADING}>
          <h2>Video not found</h2>
        </div>
        <p>The requested video could not be loaded.</p>
        <div className={FORM_ACTIONS}>
          <button type="button" className={SECONDARY_BTN} onClick={() => onBackToFeed()}>
            Back to Feed
          </button>
        </div>
      </section>
    )
  }

  return (
    // grid-cols-1 is minmax(0, 1fr): without it the grid's column grows to its
    // widest content, such as a one-word title, and pushes the page sideways.
    <section className={`${PAGE_CONTENT} grid-cols-1 video-detail-page mx-auto mt-6 max-w-[900px] px-4 max-[640px]:px-3`}>
      <div className={PAGE_HEADING}>
        <div className="grid gap-0.5 mb-2 wrap-anywhere">
          <span className={AUTHOR_NAME}>{getDisplayName(video)}</span>
          <span className={AUTHOR_HANDLE}>@{getHandle(video)}</span>
        </div>
        <h2 className="wrap-anywhere">{video.title}</h2>
      </div>

      <AnalysisStatus post={video} />

      {video.playback_url ? (
        // A new key loads the new file: a player that stays ignores a changed source,
        // and would go on with the original after the copy was approved.
        <video key={video.playing_original ? 'original' : 'copy'} ref={playerRef} className="detail-video w-full max-h-[560px] rounded-card bg-black shadow-card max-[640px]:max-h-[360px]" controls preload="metadata">
          <source src={video.playback_url} type="video/mp4" />
          Your browser does not support the video tag.
        </video>
      ) : (
        <div className={VIDEO_PLACEHOLDER}>{video.preparing ? VIDEO_PREPARING : 'Video not available yet.'}</div>
      )}

      <AiSummary post={video} withHeading />
      <TagPills tags={video.tags || []} expanded={tagsExpanded} onToggle={() => onToggleTags(video.id)} />
      <DashcamBadge post={video} />
      <DetectionTimeline video={video} onSeek={seek} />
      <SoundList
        video={video}
        onSeek={seek}
        onShare={canShareSounds ? (share) => onShareSounds(video.id, share) : undefined}
        shareLoading={shareSoundsLoading}
        shareError={shareSoundsError}
      />
      <VoiceParts
        key={`voices-${video.id}`}
        video={video}
        onSeek={seek}
        onSave={canMuteVoices ? (voices) => onSaveVoices(video.id, voices) : undefined}
        saving={voicesLoading}
        error={voicesError}
      />

      <p className="mt-4 text-[1.02rem] leading-[1.65] wrap-anywhere text-body">{video.description}</p>

      <div className={`${VIDEO_META} mt-4`}>
        <span>{video.duration_seconds ? `${video.duration_seconds}s` : 'Duration unavailable'}</span>
        <span>{video.views} view{video.views === 1 ? '' : 's'}</span>
        <span>{video.likes_count || 0} like{video.likes_count === 1 ? '' : 's'}</span>
        <span>{video.comments_count || 0} comment{video.comments_count === 1 ? '' : 's'}</span>
        <span>{video.shares_count || 0} share{video.shares_count === 1 ? '' : 's'}</span>
      </div>

      <div className={ACTION_ROW}>
        <button type="button" className={SECONDARY_BTN} onClick={() => onBack()}>
          Back to Feed
        </button>
        {canOpenIncident ? (
          <button type="button" className={GHOST_BTN} onClick={() => onOpenIncident()}>
            Incident report
          </button>
        ) : null}
        {canCheckBlurring ? (
          <button type="button" className={GHOST_BTN} onClick={() => onCheckBlurring()}>
            Check the blurring
          </button>
        ) : null}
        {canOpenOriginal ? (
          <button type="button" className={GHOST_BTN} onClick={() => onOpenOriginal(video.id)}>
            Open original
          </button>
        ) : null}
        {canRequestAnalysis ? (
          <button
            type="button"
            className={GHOST_BTN}
            onClick={() => onRequestAnalysis(video.id)}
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
              onClick={() => onDecideApproval(video.id, true)}
              disabled={analysisLoading}
            >
              {analysisLoading ? 'Working...' : 'Start analysis'}
            </button>
            <button
              type="button"
              className={GHOST_BTN}
              onClick={() => onDecideApproval(video.id, false)}
              disabled={analysisLoading}
            >
              Skip
            </button>
          </>
        ) : null}
      </div>

      {originalError ? (
        <p className={ANALYSIS_ERROR}>{originalError}</p>
      ) : null}

      {analysisError ? (
        <p className={ANALYSIS_ERROR}>{analysisError}</p>
      ) : null}

      <div className={`${COMMENTS_PANEL} mt-3 rounded-card p-4 max-h-[min(58vh,560px)] overflow-auto bg-white/85 shadow-[0_10px_28px_rgba(15,23,42,0.08)] backdrop-blur-md max-[640px]:max-h-[52vh] max-[640px]:rounded-card max-[640px]:p-3`}>
        {comments.loadingCommentsByPostId[video.id] ? (
          <p className={`${COMMENTS_EMPTY} py-3 text-muted`}>Loading comments...</p>
        ) : null}

        {!comments.loadingCommentsByPostId[video.id] && comments.commentsErrorByPostId[video.id] ? (
          <CommentsLoadError onRetry={() => comments.loadComments(video.id)} />
        ) : null}

        {!comments.loadingCommentsByPostId[video.id] &&
        !comments.commentsErrorByPostId[video.id] &&
        (comments.commentsByPostId[video.id] || []).length === 0 ? (
          <p className={`${COMMENTS_EMPTY} py-3 text-muted`}>No comments yet. Be the first to reply.</p>
        ) : null}

        <div className="grid gap-2">
          {(comments.commentsByPostId[video.id] || []).map((comment) => (
            <CommentNode key={comment.id} comment={comment} videoId={video.id} comments={comments} now={now} />
          ))}
        </div>

        <form className={COMMENT_FORM} onSubmit={(event) => comments.submitComment(video.id, event)}>
          <textarea
            className={COMMENT_INPUT}
            value={comments.commentDraftsByPostId[video.id] || ''}
            onChange={(event) => comments.setCommentDraft(video.id, event.target.value)}
            rows="3"
            placeholder="Add a comment..."
            maxLength={COMMENT_MAX_LENGTH}
          />
          <button type="submit" className={PRIMARY_BTN} disabled={comments.commentLoadingByPostId[video.id]}>
            {comments.commentLoadingByPostId[video.id] ? 'Posting...' : 'Post comment'}
          </button>
        </form>
      </div>
    </section>
  )
}
