// The Feed page: its loading, error, reconnecting and empty states, the list
// of cards and Load more. App owns the posts and the feed status; each card
// is drawn by renderPost so the Feed and Search pages share one card. `waiting`
// is the owner's list of clips that wait for a check, above the cards.
import { useEffectEvent, useLayoutEffect } from 'react'
import {
  CARD,
  CARD_COPY,
  EYEBROW,
  FORM_MESSAGE_ERROR,
  FORM_MESSAGE_SUCCESS,
  PAGE_CONTENT,
  PAGE_HEADING,
  PRIMARY_BTN,
  SECONDARY_BTN,
} from '../ui'

export function FeedPage({
  posts,
  feedStatus,
  onRetry,
  onGoToPostVideo,
  renderPost,
  hasMore,
  loadingMore,
  loadMoreError,
  onLoadMore,
  notice,
  waiting,
}) {
  // The browser keeps the previous page's scroll position, so after an upload
  // from the bottom of the form the notice would be above the screen. Only on
  // mount: a notice that arrives while the user is reading must not move them.
  const showNoticeOnOpen = useEffectEvent(() => {
    if (notice) {
      window.scrollTo(0, 0)
    }
  })
  useLayoutEffect(() => {
    showNoticeOnOpen()
  }, [])

  return (
    <section className={PAGE_CONTENT}>
      <div className={PAGE_HEADING}>
        <h2>Feed</h2>
        <p>Latest dashcam uploads and incidents from the community.</p>
      </div>

      {notice ? <p role="status" className={FORM_MESSAGE_SUCCESS}>{notice}</p> : null}

      {waiting}

      {posts.length === 0 && feedStatus === 'loading' ? (
        <div className={`${CARD} p-6 ${CARD_COPY}`}>
          <p className={EYEBROW}>Loading</p>
          <h3>Loading the feed…</h3>
        </div>
      ) : posts.length === 0 && feedStatus === 'error' ? (
        <div className={`${CARD} p-6 ${CARD_COPY}`}>
          <p className={EYEBROW}>Something went wrong</p>
          <h3>Couldn’t load the feed</h3>
          <p>The server didn’t respond. This is usually temporary.</p>
          <button type="button" className={PRIMARY_BTN} onClick={() => onRetry()}>
            Try again
          </button>
        </div>
      ) : posts.length === 0 && feedStatus === 'unavailable' ? (
        <div className={`${CARD} p-6 ${CARD_COPY}`}>
          <p className={EYEBROW}>Reconnecting</p>
          <h3>Service unavailable, retrying</h3>
          <p>We'll reconnect automatically.</p>
          <button type="button" className={PRIMARY_BTN} onClick={() => onRetry()}>
            Try again
          </button>
        </div>
      ) : posts.length === 0 ? (
        <div className={`${CARD} p-6 ${CARD_COPY}`}>
          <p className={EYEBROW}>No posts yet</p>
          <h3>Your feed is empty</h3>
          <p>
            New dashcam videos will appear here once users start posting.
            Use the Post Video page to add the first upload.
          </p>
          <button
            type="button"
            className={PRIMARY_BTN}
            onClick={() => onGoToPostVideo()}
          >
            Go to Post Video
          </button>
        </div>
      ) : (
        <>
          {feedStatus === 'unavailable' ? (
            <p role="status" className={FORM_MESSAGE_ERROR}>Service unavailable, retrying</p>
          ) : null}
          <div className="grid gap-4">{posts.map(renderPost)}</div>
          {hasMore ? (
            <div className="grid w-full gap-2">
              {loadMoreError ? (
                <p role="alert" className={FORM_MESSAGE_ERROR}>{loadMoreError}</p>
              ) : null}
              <button
                type="button"
                className={`${SECONDARY_BTN} w-full`}
                disabled={loadingMore}
                onClick={() => onLoadMore()}
              >
                {loadingMore ? 'Loading…' : 'Load more'}
              </button>
            </div>
          ) : null}
        </>
      )}
    </section>
  )
}
