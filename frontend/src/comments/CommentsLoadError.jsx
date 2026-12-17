import { FORM_MESSAGE_ERROR, GHOST_BTN } from '../ui'

// Shown in place of "No comments yet" when a video's comment thread failed to
// load. onRetry reloads only that video's comments.
export function CommentsLoadError({ onRetry }) {
  return (
    <div className="flex flex-wrap items-center gap-2 py-2">
      <p role="alert" className={FORM_MESSAGE_ERROR}>Couldn’t load comments.</p>
      <button type="button" className={GHOST_BTN} onClick={() => onRetry()}>
        Try again
      </button>
    </div>
  )
}
