import { useState } from 'react'
import { MAX_UPLOAD_BYTES, tooLargeMessage } from '../uploadLimits'
import { addTagToList, normalizeTagText, removeTagAtIndex } from '../videoFormat'
import { readVideoPreview } from './videoPreview'

// The error for a video over the limit, naming the file's own size.
const oversizedFileMessage = (file) =>
  `${tooLargeMessage(MAX_UPLOAD_BYTES)} This one is ${(file.size / 1048576).toFixed(1)} MB.`

// The Post Video form's state and submit. App calls it at top level, not
// PostVideoPage, so a half-filled form (and an in-flight upload's outcome)
// survives switching to another page.
export function useUploadForm({ authFetch, apiBase, identityPayload, userId, onUploaded }) {
  const [uploadTags, setUploadTags] = useState([])
  const [uploadTagDraft, setUploadTagDraft] = useState('')
  const [uploadTitle, setUploadTitle] = useState('')
  const [uploadDescription, setUploadDescription] = useState('')
  const [uploadVisibility, setUploadVisibility] = useState('public')
  const [uploadFile, setUploadFile] = useState(null)
  const [uploadError, setUploadError] = useState('')
  const [uploadSuccess, setUploadSuccess] = useState('')
  const [uploading, setUploading] = useState(false)

  const updateUploadTagDraft = (value) => {
    setUploadTagDraft(value)
  }

  const addUploadTag = () => {
    const nextTag = normalizeTagText(uploadTagDraft)
    if (!nextTag) {
      return
    }

    setUploadTags((current) => addTagToList(current, nextTag, 'user'))
    setUploadTagDraft('')
  }

  const removeUploadTag = (index) => {
    setUploadTags((current) => removeTagAtIndex(current, index))
  }

  const selectUploadFile = (file) => {
    setUploadFile(file)
    setUploadError(file && file.size > MAX_UPLOAD_BYTES ? oversizedFileMessage(file) : '')
  }

  // App calls this when the page is opened, so the last upload's message is
  // not shown on a fresh form. The draft and any upload error stay.
  const clearUploadSuccess = () => {
    setUploadSuccess('')
  }

  const handleUploadSubmit = async (event) => {
    event.preventDefault()
    setUploadError('')
    setUploadSuccess('')

    if (!uploadFile) {
      setUploadError('Choose a video file first.')
      return
    }

    // Before the record is created, so a refused file leaves no empty video.
    if (uploadFile.size > MAX_UPLOAD_BYTES) {
      setUploadError(oversizedFileMessage(uploadFile))
      return
    }

    if (!userId) {
      setUploadError('Missing Clerk user id.')
      return
    }

    setUploading(true)
    try {
      const { durationSeconds, poster } = await readVideoPreview(uploadFile)

      const bootstrapResponse = await authFetch(`${apiBase}/api/videos/upload-url/`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          ...identityPayload,
          title: uploadTitle || uploadFile.name,
          description: uploadDescription,
          visibility: uploadVisibility,
          original_filename: uploadFile.name,
          duration_seconds: durationSeconds,
          tags: uploadTags,
        }),
      })

      if (!bootstrapResponse.ok) {
        // The server's reason (sign-in, visibility, duration, username taken) is in
        // `detail`; a proxy's HTML error page is not JSON, so fall back to a fixed text.
        const failure = await bootstrapResponse.json().catch(() => ({}))
        const detail = failure?.detail
        throw new Error(typeof detail === 'string' && detail.trim() ? detail : 'Could not create upload record.')
      }

      const bootstrapData = await bootstrapResponse.json()
      const video = bootstrapData.video

      const formData = new FormData()
      formData.append('video_id', video.id)
      formData.append('file', uploadFile)
      if (poster) {
        // Sent with the video rather than as a second request: one round trip,
        // and the thumbnail lands at the same moment the video becomes ready.
        formData.append('thumbnail', poster, 'poster.jpg')
      }

      try {
        const uploadResponse = await authFetch(`${apiBase}/api/videos/upload/`, {
          method: 'POST',
          body: formData,
        })

        if (!uploadResponse.ok) {
          const failure = await uploadResponse.json().catch(() => ({}))
          // A proxy's 413 page is not JSON, so the status alone names the cause.
          const fallback = uploadResponse.status === 413 ? tooLargeMessage(MAX_UPLOAD_BYTES) : 'Upload failed.'
          throw new Error(failure.detail || fallback)
        }
      } catch (err) {
        // The record has no file, so remove it. Best effort and not awaited:
        // the upload error must show even if this request fails or hangs.
        authFetch(`${apiBase}/api/videos/${video.id}/manage/`, { method: 'DELETE' }).catch(() => {})
        throw err
      }

      setUploadSuccess('Video uploaded successfully.')
      setUploadTitle('')
      setUploadDescription('')
      setUploadVisibility('public')
      setUploadFile(null)
      setUploadTags([])
      setUploadTagDraft('')
      await onUploaded()
    } catch (err) {
      setUploadError(err.message || 'Upload failed.')
    } finally {
      setUploading(false)
    }
  }

  return {
    uploadTitle,
    setUploadTitle,
    uploadDescription,
    setUploadDescription,
    uploadVisibility,
    setUploadVisibility,
    uploadFile,
    uploadError,
    uploadSuccess,
    uploading,
    uploadTags,
    uploadTagDraft,
    updateUploadTagDraft,
    addUploadTag,
    removeUploadTag,
    selectUploadFile,
    clearUploadSuccess,
    handleUploadSubmit,
  }
}
