import { useRef, useState } from 'react'

// Applies updater to the comment with commentId, wherever it sits in the
// reply tree, and returns a new tree.
const updateCommentTree = (comments, commentId, updater) => {
  return (comments || []).map((comment) => {
    if (comment.id === commentId) {
      return updater(comment)
    }

    if (Array.isArray(comment.replies) && comment.replies.length > 0) {
      return {
        ...comment,
        replies: updateCommentTree(comment.replies, commentId, updater),
      }
    }

    return comment
  })
}

// Comment state and requests shared by the detail page and the admin list.
// After a posted comment, reply or admin delete it awaits onChanged(videoId)
// so the caller can refresh the detail and the feed.
export function useComments({ authFetch, apiBase, identityPayload, isAdmin, onChanged }) {
  const [commentsByPostId, setCommentsByPostId] = useState({})
  const [commentsErrorByPostId, setCommentsErrorByPostId] = useState({})
  const latestLoadByVideoId = useRef({})
  const [commentDraftsByPostId, setCommentDraftsByPostId] = useState({})
  const [replyDraftsByCommentId, setReplyDraftsByCommentId] = useState({})
  const [replyComposerOpenByCommentId, setReplyComposerOpenByCommentId] = useState({})
  const [loadingCommentsByPostId, setLoadingCommentsByPostId] = useState({})
  const [commentLoadingByPostId, setCommentLoadingByPostId] = useState({})
  const [commentLikeLoadingByCommentId, setCommentLikeLoadingByCommentId] = useState({})
  const [replyLoadingByCommentId, setReplyLoadingByCommentId] = useState({})

  const loadComments = async (videoId) => {
    if (!videoId) {
      return
    }

    // Only the newest load of a video may change state, so a slow older answer
    // cannot overwrite a newer one or flag an error over fresh comments.
    const requestId = (latestLoadByVideoId.current[videoId] || 0) + 1
    latestLoadByVideoId.current[videoId] = requestId
    const isLatest = () => latestLoadByVideoId.current[videoId] === requestId

    setCommentsErrorByPostId((current) => ({ ...current, [videoId]: false }))
    setLoadingCommentsByPostId((current) => ({ ...current, [videoId]: true }))
    try {
      const res = await authFetch(`${apiBase}/api/videos/${videoId}/comments/`)
      if (!res.ok) {
        throw new Error('Could not load comments.')
      }
      const data = await res.json()
      const items = data.items || []
      if (isLatest()) {
        setCommentsByPostId((current) => ({ ...current, [videoId]: items }))
      }
      return items
    } catch {
      if (isLatest()) {
        setCommentsErrorByPostId((current) => ({ ...current, [videoId]: true }))
      }
    } finally {
      if (isLatest()) {
        setLoadingCommentsByPostId((current) => ({ ...current, [videoId]: false }))
      }
    }
    return []
  }

  const openReplyComposer = (commentId, username) => {
    const replyHandle = username ? `@${username}` : ''
    setReplyComposerOpenByCommentId((current) => ({ ...current, [commentId]: true }))
    setReplyDraftsByCommentId((current) => {
      const existingDraft = current[commentId] || ''
      if (existingDraft.trim().length > 0) {
        return current
      }

      return {
        ...current,
        [commentId]: replyHandle ? `${replyHandle} ` : '',
      }
    })
  }

  const closeReplyComposer = (commentId) => {
    setReplyComposerOpenByCommentId((current) => ({ ...current, [commentId]: false }))
  }

  const setCommentDraft = (videoId, text) => {
    setCommentDraftsByPostId((current) => ({ ...current, [videoId]: text }))
  }

  const setReplyDraft = (commentId, text) => {
    setReplyDraftsByCommentId((current) => ({ ...current, [commentId]: text }))
  }

  const toggleCommentLike = async (videoId, commentId) => {
    if (!videoId || !commentId || commentLikeLoadingByCommentId[commentId]) {
      return
    }

    setCommentLikeLoadingByCommentId((current) => ({ ...current, [commentId]: true }))
    try {
      const response = await authFetch(`${apiBase}/api/videos/comments/${commentId}/like/`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(identityPayload),
      })

      if (!response.ok) {
        throw new Error('Could not update comment like.')
      }

      const data = await response.json()
      const result = data.comment || {}

      setCommentsByPostId((current) => ({
        ...current,
        [videoId]: updateCommentTree(current[videoId] || [], commentId, (comment) => ({
          ...comment,
          likes_count: result.likes_count ?? comment.likes_count,
          liked: result.liked ?? comment.liked,
        })),
      }))
    } catch {
      // ignore for now
    } finally {
      setCommentLikeLoadingByCommentId((current) => ({ ...current, [commentId]: false }))
    }
  }

  const submitReply = async (videoId, parentComment, event) => {
    event.preventDefault()
    if (!videoId || !parentComment?.id || replyLoadingByCommentId[parentComment.id]) {
      return
    }

    const text = (replyDraftsByCommentId[parentComment.id] || '').trim()
    if (!text) {
      return
    }

    setReplyLoadingByCommentId((current) => ({ ...current, [parentComment.id]: true }))
    try {
      const response = await authFetch(`${apiBase}/api/videos/${videoId}/comments/`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          ...identityPayload,
          text,
          parent_comment_id: parentComment.id,
        }),
      })

      if (!response.ok) {
        throw new Error('Could not post reply.')
      }

      setReplyDraftsByCommentId((current) => ({ ...current, [parentComment.id]: '' }))
      closeReplyComposer(parentComment.id)
      await onChanged(videoId)
    } catch {
      // ignore for now
    } finally {
      setReplyLoadingByCommentId((current) => ({ ...current, [parentComment.id]: false }))
    }
  }

  const deleteComment = async (videoId, commentId) => {
    if (!isAdmin || !videoId || !commentId) {
      return
    }

    try {
      const response = await authFetch(`${apiBase}/api/videos/admin/comments/${commentId}/`, {
        method: 'DELETE',
      })

      if (!response.ok) {
        throw new Error('Could not delete comment.')
      }

      await loadComments(videoId)
      await onChanged(videoId)
    } catch {
      // ignore for now
    }
  }

  const submitComment = async (videoId, event) => {
    event.preventDefault()
    if (!videoId || commentLoadingByPostId[videoId]) {
      return
    }

    const text = (commentDraftsByPostId[videoId] || '').trim()
    if (!text) {
      return
    }

    setCommentLoadingByPostId((current) => ({ ...current, [videoId]: true }))
    try {
      const response = await authFetch(`${apiBase}/api/videos/${videoId}/comments/`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          ...identityPayload,
          text,
        }),
      })

      if (!response.ok) {
        throw new Error('Could not post comment.')
      }

      setCommentDraftsByPostId((current) => ({ ...current, [videoId]: '' }))
      await onChanged(videoId)
    } catch {
      // ignore for now
    } finally {
      setCommentLoadingByPostId((current) => ({ ...current, [videoId]: false }))
    }
  }

  // Drops a deleted video's comments.
  const removeVideo = (videoId) => {
    setCommentsByPostId((current) => {
      const next = { ...current }
      delete next[videoId]
      return next
    })
    setCommentsErrorByPostId((current) => {
      const next = { ...current }
      delete next[videoId]
      return next
    })
  }

  return {
    isAdmin,
    commentsByPostId,
    commentsErrorByPostId,
    commentDraftsByPostId,
    replyDraftsByCommentId,
    replyComposerOpenByCommentId,
    loadingCommentsByPostId,
    commentLoadingByPostId,
    commentLikeLoadingByCommentId,
    replyLoadingByCommentId,
    loadComments,
    openReplyComposer,
    closeReplyComposer,
    setCommentDraft,
    setReplyDraft,
    toggleCommentLike,
    submitComment,
    submitReply,
    deleteComment,
    removeVideo,
  }
}
