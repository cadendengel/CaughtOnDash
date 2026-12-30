// The rules for the areas that are blurred in a clip, without any screen.
//
// An area is {start, end, box: [x1, y1, x2, y2], kind} in seconds and in pixels
// of the stored width and height, as the server keeps it. A face or a plate
// that moves is stored as many short pieces, one after the other; the page
// shows such a chain as one group.

// Two pieces follow each other when their times differ by no more than this.
const SAME_TIME = 0.002
// The shortest side of a box, in pixels.
const MIN_SIDE = 8

const roundTime = (seconds) => Math.round(seconds * 1000) / 1000
const roundPixel = (value) => Math.round(value * 10) / 10
const clamp = (value, low, high) => Math.min(Math.max(value, low), high)

// The size of the part two boxes share, relative to both together.
function overlap(a, b) {
  const width = Math.min(a[2], b[2]) - Math.max(a[0], b[0])
  const height = Math.min(a[3], b[3]) - Math.max(a[1], b[1])
  if (width <= 0 || height <= 0) return 0
  const size = (box) => (box[2] - box[0]) * (box[3] - box[1])
  return (width * height) / (size(a) + size(b) - width * height)
}

// One entry per face or plate: {kind, start, end, pieces}, in order of time.
// Areas of kind 'other' were added by hand and are never joined.
export function groupAreas(areas) {
  const groups = []
  let open = []
  for (const piece of [...areas].sort((a, b) => a.start - b.start)) {
    open = open.filter((group) => group.end >= piece.start - SAME_TIME)
    let best = null
    let bestOverlap = 0
    if (piece.kind !== 'other') {
      for (const group of open) {
        if (group.kind !== piece.kind || Math.abs(group.end - piece.start) > SAME_TIME) continue
        const shared = overlap(group.pieces[group.pieces.length - 1].box, piece.box)
        if (shared > bestOverlap) {
          best = group
          bestOverlap = shared
        }
      }
    }
    if (best) {
      best.pieces.push(piece)
      best.end = piece.end
    } else {
      const group = { kind: piece.kind, start: piece.start, end: piece.end, pieces: [piece] }
      groups.push(group)
      open.push(group)
    }
  }
  return groups
}

// The areas, or groups, that are blurred at a moment. The end does not count,
// and a player may stop a hair before the moment it was sent to.
export const activeAt = (entries, seconds) =>
  entries.filter((entry) => entry.start <= seconds + 0.001 && seconds + 0.001 < entry.end)

// The areas without these pieces between two moments. What lies before and
// after stays.
export function removeStretch(areas, pieces, from, to) {
  const chosen = new Set(pieces)
  return areas.flatMap((area) => {
    if (!chosen.has(area) || area.end <= from || area.start >= to) return [area]
    return [
      { ...area, end: Math.min(area.end, roundTime(from)) },
      { ...area, start: Math.max(area.start, roundTime(to)) },
    ].filter((part) => part.end - part.start > SAME_TIME)
  })
}

export const newArea = (box, from, to) => ({
  start: roundTime(from),
  end: roundTime(to),
  box: box.map(roundPixel),
  kind: 'other',
})

// Whether two lists hold the same areas. Edits keep the objects they do not
// touch, so an area that was added and removed again leaves no change.
export const sameAreas = (a, b) => a.length === b.length && a.every((area, i) => area === b[i])

// The box between two opposite corners, inside the picture and never empty.
export function boxBetween([ax, ay], [bx, by], { width, height }) {
  const side = (a, b, size) => {
    const min = Math.min(MIN_SIDE, size)
    const low = clamp(Math.min(a, b), 0, size - min)
    return [low, clamp(Math.max(a, b), low + min, size)]
  }
  const [x1, x2] = side(ax, bx, width)
  const [y1, y2] = side(ay, by, height)
  return [x1, y1, x2, y2]
}

// The box moved, as far as the picture goes.
export function moveBox([x1, y1, x2, y2], dx, dy, { width, height }) {
  const x = clamp(dx, -x1, width - x2)
  const y = clamp(dy, -y1, height - y2)
  return [x1 + x, y1 + y, x2 + x, y2 + y]
}

// The box with one corner moved. Corners: 'nw', 'ne', 'sw', 'se'.
export function moveCorner([x1, y1, x2, y2], corner, dx, dy, size) {
  const [x, fixedX] = corner.endsWith('w') ? [x1, x2] : [x2, x1]
  const [y, fixedY] = corner.startsWith('n') ? [y1, y2] : [y2, y1]
  return boxBetween([fixedX, fixedY], [x + dx, y + dy], size)
}

// The box after an arrow key: it moves by 0.5% of the picture, and with Shift
// its right and lower side do. Null for any other key.
export function boxAfterKey(box, key, shift, size) {
  const [x, y] = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[key] || []
  if (x === undefined) return null
  const dx = x * size.width * 0.005
  const dy = y * size.height * 0.005
  if (!shift) return moveBox(box, dx, dy, size)
  // Not past the opposite side: the box would turn over and grow again.
  const [x1, y1, x2, y2] = box
  return boxBetween([x1, y1], [Math.max(x2 + dx, x1), Math.max(y2 + dy, y1)], size)
}

export const middleBox = ({ width, height }) => [width * 0.4, height * 0.4, width * 0.6, height * 0.6]

// Seconds as the time fields show them: 72.4 is 1:12.4. Up to three decimals,
// so that a stored time comes back unchanged.
export function formatTimeInput(seconds) {
  const total = Math.round(Math.max(0, seconds) * 1000)
  const rest = total % 60000
  const decimals = String(rest % 1000).padStart(3, '0').replace(/0{1,2}$/, '')
  return `${Math.floor(total / 60000)}:${String(Math.floor(rest / 1000)).padStart(2, '0')}.${decimals}`
}

// 1:12.4 or 72.4 in seconds, or null when it is not a time.
export function parseTime(text) {
  const match = /^(?:(\d+):(?=[0-5]?\d(?:\D|$)))?(\d+(?:[.,]\d*)?)$/.exec(text.trim())
  return match ? Number(match[1] || 0) * 60 + Number(match[2].replace(',', '.')) : null
}

// {from, to} in seconds, or {error} with a sentence for the owner. `duration`
// is the clip's length when it is known; an end after it is the clip's end.
export function readStretch(fromText, toText, duration) {
  const from = parseTime(fromText)
  const typedTo = parseTime(toText)
  if (from === null || typedTo === null) {
    return { error: 'Write both times as minutes and seconds, such as 1:05.5.' }
  }
  const length = Number.isFinite(duration) && duration > 0 ? Math.ceil(duration * 1000) / 1000 : Infinity
  if (from >= length) return { error: '“From” must be before the end of the video.' }
  const to = Math.min(typedTo, length)
  if (roundTime(to) <= roundTime(from)) return { error: '“To” must be later than “From”.' }
  return { from: roundTime(from), to: roundTime(to) }
}
