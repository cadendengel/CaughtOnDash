// Relative timestamps ("2 hours ago"). `now` is passed in, in milliseconds, so
// this stays pure and a component can call it during render.
export function formatTimestamp(value, now) {
  if (!value) {
    return ''
  }

  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return value
  }

  const diffSeconds = Math.round((date.getTime() - now) / 1000)
  const absoluteSeconds = Math.abs(diffSeconds)

  if (absoluteSeconds < 60) {
    return diffSeconds < 0 ? 'just now' : 'in a moment'
  }

  const units = [
    { label: 'year', seconds: 60 * 60 * 24 * 365 },
    { label: 'month', seconds: 60 * 60 * 24 * 30 },
    { label: 'day', seconds: 60 * 60 * 24 },
    { label: 'hour', seconds: 60 * 60 },
    { label: 'minute', seconds: 60 },
  ]

  const unit = units.find((entry) => absoluteSeconds >= entry.seconds) || units[units.length - 1]
  const valueInUnit = Math.round(absoluteSeconds / unit.seconds)
  const suffix = valueInUnit === 1 ? '' : 's'
  return diffSeconds < 0 ? `${valueInUnit} ${unit.label}${suffix} ago` : `in ${valueInUnit} ${unit.label}${suffix}`
}
