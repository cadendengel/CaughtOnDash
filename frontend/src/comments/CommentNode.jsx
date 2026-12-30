import {
  COMMENT_FORM,
  COMMENT_INPUT,
  COMMENT_STYLES,
  DANGER_BTN,
  GHOST_BTN,
  GHOST_BTN_ACTIVE,
  PRIMARY_BTN,
  SECONDARY_BTN,
} from '../ui'
import { COMMENT_MAX_LENGTH } from '../textLimits'
import { formatTimestamp, getDisplayName, getHandle } from '../videoFormat'

// One comment card with its reply composer and replies. comments is the
// useComments return value; now is the caller's clock for timestamps.
export function CommentNode({ comment, videoId, depth = 0, showAdminActions = false, comments, now }) {
  const handle = getHandle(comment)
  const isReply = depth > 0
  // The admin list is the only place showAdminActions is set, and it is
  // also the only place the stacked styling applies, so it selects both.
  const style = showAdminActions ? COMMENT_STYLES.admin : COMMENT_STYLES.detail

  return (
    <article
      className={[
        style.card,
        isReply ? 'ml-[18px] border-l-2 border-l-ink/10 pl-3.5 max-[640px]:ml-3 max-[640px]:pl-2.5' : '',
      ].join(' ')}
    >
      <div className={style.head}>
        <div className={style.authorBlock}>
          <span className={style.name}>{getDisplayName(comment)}</span>
          <span className={style.handle}>@{handle}</span>
        </div>
        <span className="shrink-0 text-[0.82rem] text-muted">{formatTimestamp(comment.created_at, now)}</span>
      </div>

      <p className="mt-2 leading-[1.55] wrap-anywhere text-body">{comment.text}</p>

      <div className="mt-2 flex flex-wrap gap-2">
        <button
          type="button"
          className={comment.liked ? `${GHOST_BTN} ${GHOST_BTN_ACTIVE}` : GHOST_BTN}
          onClick={() => comments.toggleCommentLike(videoId, comment.id)}
          disabled={comments.commentLikeLoadingByCommentId[comment.id]}
          aria-pressed={Boolean(comment.liked)}
        >
          {comment.liked ? 'Unlike' : 'Like'} · {comment.likes_count || 0}
        </button>

        {!isReply ? (
          <button
            type="button"
            className={GHOST_BTN}
            onClick={() => comments.openReplyComposer(comment.id, handle)}
          >
            Reply
          </button>
        ) : null}

        {showAdminActions && comments.isAdmin ? (
          <button type="button" className={DANGER_BTN} onClick={() => comments.deleteComment(videoId, comment.id)}>
            Delete
          </button>
        ) : null}
      </div>

      {!isReply && comments.replyComposerOpenByCommentId[comment.id] ? (
        <form className={`${COMMENT_FORM} mt-2`} onSubmit={(event) => comments.submitReply(videoId, comment, event)}>
          <textarea
            className={COMMENT_INPUT}
            value={comments.replyDraftsByCommentId[comment.id] || ''}
            onChange={(event) => comments.setReplyDraft(comment.id, event.target.value)}
            rows="2"
            placeholder={`Reply to @${handle}`}
            maxLength={COMMENT_MAX_LENGTH}
          />
          <div className="mt-0 flex flex-wrap gap-2">
            <button type="submit" className={`${PRIMARY_BTN} mt-0 justify-self-start`} disabled={comments.replyLoadingByCommentId[comment.id]}>
              {comments.replyLoadingByCommentId[comment.id] ? 'Posting...' : 'Reply'}
            </button>
            <button type="button" className={SECONDARY_BTN} onClick={() => comments.closeReplyComposer(comment.id)}>
              Cancel
            </button>
          </div>
        </form>
      ) : null}

      {!isReply && Array.isArray(comment.replies) && comment.replies.length > 0 ? (
        <div className="mt-3 grid gap-2">
          {comment.replies.map((reply) => (
            <CommentNode
              key={reply.id}
              comment={reply}
              videoId={videoId}
              depth={depth + 1}
              showAdminActions={showAdminActions}
              comments={comments}
              now={now}
            />
          ))}
        </div>
      ) : null}
    </article>
  )
}
