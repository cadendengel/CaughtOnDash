// Outage helpers: a 503 (from the backend or any proxy in front of it) means
// "try again later", so callers back off instead of showing a hard error.

const BASE_DELAY_MS = 2000
const MAX_DELAY_MS = 60000

export const isServiceUnavailable = (response) => response?.status === 503

// Delay before retry number `attempt` (0-based). A Retry-After header given in
// whole seconds wins; otherwise 2 s doubling. Both are capped at 60 s. HTTP-date
// Retry-After values and junk fall back to the doubling schedule.
export const retryDelayMs = (attempt, retryAfterHeader) => {
  const raw = String(retryAfterHeader ?? '').trim()
  const seconds = /^\d+$/.test(raw) ? Number(raw) : 0
  const ms = seconds > 0 ? seconds * 1000 : BASE_DELAY_MS * 2 ** attempt
  return Math.min(ms, MAX_DELAY_MS)
}
