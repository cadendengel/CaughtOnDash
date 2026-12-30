// Who may act on a video. Pure functions: the caller passes the signed-in
// user's id and whether they are an admin, so any view can ask without App's
// state.
import { REQUEUEABLE_ANALYSIS_STATUSES, isStaleProcessing } from './videoFormat'

export const canRequestAnalysis = (post, userId, isAdmin, now = Date.now()) => {
  if (!post || !userId) {
    return false
  }

  if (post.status !== 'ready') {
    return false
  }

  if (!(post.owner_clerk_user_id === userId || isAdmin)) {
    return false
  }

  return REQUEUEABLE_ANALYSIS_STATUSES.includes(post.analysis_status) || isStaleProcessing(post, now)
}

// Reviewing is offered to the owner and to admins, matching the backend.
// The incident report holds other people's details and the owner's location,
// so the button appears only where the backend would answer.
export const canOpenIncident = (post, userId, isAdmin) =>
  Boolean(post && userId && (post.owner_clerk_user_id === userId || isAdmin))

// The uploaded file, with everything the camera wrote into it. Visitors get a
// copy without that, so the backend answers only the owner and admins.
export const canOpenOriginal = (post, userId, isAdmin) =>
  canOpenIncident(post, userId, isAdmin) && post.status === 'ready'

// Only the owner decides whether visitors see the clip's sounds; admins see the
// list without the choice, as the backend answers them 403.
export const canShareSounds = (post, userId) => Boolean(post && userId && post.owner_clerk_user_id === userId)

// The same for the parts of the sound that visitors do not hear.
export const canMuteVoices = canShareSounds

// The page where the owner checks the blurring. The server sends the flag only
// to the owner, and only while clips need an approval.
export const canCheckBlurring = (post, userId) =>
  Boolean(userId && post?.owner_clerk_user_id === userId && post.can_review_copy === true)

export const canReview = (post, userId, isAdmin) => {
  if (!post || !userId) {
    return false
  }

  if (post.approval_status !== 'pending_review') {
    return false
  }

  return post.owner_clerk_user_id === userId || isAdmin
}
