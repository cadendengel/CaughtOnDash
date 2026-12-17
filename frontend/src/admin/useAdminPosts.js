import { useState } from 'react'
import { addTagToList, normalizeTagObjects, normalizeTagText, removeTagAtIndex } from '../videoFormat'

// Tag edits and delete for the Admin page's post list. App calls it at top
// level so unsaved tag drafts survive leaving and coming back to Admin.
// userId is accepted for callers but not used today.
export function useAdminPosts({
  authFetch,
  apiBase,
  isAdmin,
  comments,
  loadFeed,
  setPosts,
  setCurrentVideo,
  currentVideoId,
  closeDetail,
}) {
  const [adminTagEditsByPostId, setAdminTagEditsByPostId] = useState({})
  const [adminTagDraftsByPostId, setAdminTagDraftsByPostId] = useState({})
  const [adminTagSavingByPostId, setAdminTagSavingByPostId] = useState({})

  const loadAdminOverview = async () => {
    const items = await loadFeed()
    setAdminTagEditsByPostId(
      items.reduce((accumulator, post) => {
        accumulator[post.id] = normalizeTagObjects(post.tags || [])
        return accumulator
      }, {}),
    )
    setAdminTagDraftsByPostId(
      items.reduce((accumulator, post) => {
        accumulator[post.id] = ''
        return accumulator
      }, {}),
    )
    await Promise.all(items.map((post) => comments.loadComments(post.id)))
  }

  const updateAdminTagDraft = (videoId, value) => {
    setAdminTagDraftsByPostId((current) => ({
      ...current,
      [videoId]: value,
    }))
  }

  const addAdminTag = (videoId) => {
    const draft = normalizeTagText(adminTagDraftsByPostId[videoId])
    if (!draft) {
      return
    }

    setAdminTagEditsByPostId((current) => ({
      ...current,
      [videoId]: addTagToList(current[videoId] || [], draft, 'admin'),
    }))
    setAdminTagDraftsByPostId((current) => ({
      ...current,
      [videoId]: '',
    }))
  }

  const removeAdminTag = (videoId, index) => {
    setAdminTagEditsByPostId((current) => ({
      ...current,
      [videoId]: removeTagAtIndex(current[videoId] || [], index),
    }))
  }

  const saveAdminTags = async (videoId) => {
    if (!isAdmin || !videoId || adminTagSavingByPostId[videoId]) {
      return
    }

    const tags = normalizeTagObjects(adminTagEditsByPostId[videoId] || [])
    setAdminTagSavingByPostId((current) => ({ ...current, [videoId]: true }))

    try {
      const response = await authFetch(`${apiBase}/api/videos/admin/videos/${videoId}/tags/`, {
        method: 'PATCH',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ tags }),
      })

      if (!response.ok) {
        throw new Error('Could not update tags.')
      }

      const data = await response.json()
      const updatedVideo = data.video || data.payload?.video || {}

      setPosts((current) =>
        current.map((post) => (post.id === videoId ? { ...post, ...updatedVideo, tags: updatedVideo.tags || tags } : post)),
      )
      setCurrentVideo((current) =>
        current && current.id === videoId ? { ...current, ...updatedVideo, tags: updatedVideo.tags || tags } : current,
      )
      setAdminTagEditsByPostId((current) => ({
        ...current,
        [videoId]: normalizeTagObjects(updatedVideo.tags || tags),
      }))
    } catch {
      // ignore for now
    } finally {
      setAdminTagSavingByPostId((current) => ({ ...current, [videoId]: false }))
    }
  }

  const deleteAdminVideo = async (videoId) => {
    if (!isAdmin || !videoId) {
      return
    }

    try {
      const response = await authFetch(`${apiBase}/api/videos/admin/videos/${videoId}/`, {
        method: 'DELETE',
      })

      if (!response.ok) {
        throw new Error('Could not delete video.')
      }

      setPosts((current) => current.filter((post) => post.id !== videoId))
      comments.removeVideo(videoId)
      if (currentVideoId === videoId) {
        closeDetail()
      }
      await loadFeed()
    } catch {
      // ignore for now
    }
  }

  return {
    adminTagEditsByPostId,
    adminTagDraftsByPostId,
    adminTagSavingByPostId,
    loadAdminOverview,
    updateAdminTagDraft,
    addAdminTag,
    removeAdminTag,
    saveAdminTags,
    deleteAdminVideo,
  }
}
