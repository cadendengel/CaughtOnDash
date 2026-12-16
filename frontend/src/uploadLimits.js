// The browser-side copy of the backend's MAX_UPLOAD_BYTES, so an oversized
// video is refused before anything is sent. VITE_MAX_UPLOAD_BYTES overrides it
// at build time and must match the backend's value.
const DEFAULT_MAX_UPLOAD_BYTES = 52428800

const configured = Number(import.meta.env.VITE_MAX_UPLOAD_BYTES)

export const MAX_UPLOAD_BYTES =
  Number.isInteger(configured) && configured > 0 ? configured : DEFAULT_MAX_UPLOAD_BYTES

export const tooLargeMessage = (bytes) =>
  `This video is too large. The limit is ${Math.floor(bytes / 1048576)} MB.`
