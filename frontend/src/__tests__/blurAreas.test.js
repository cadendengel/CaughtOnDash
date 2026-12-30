import { describe, expect, it } from 'vitest'
import {
  activeAt,
  boxAfterKey,
  boxBetween,
  formatTimeInput,
  groupAreas,
  moveBox,
  moveCorner,
  newArea,
  parseTime,
  readStretch,
  removeStretch,
  sameAreas,
} from '../blurring/blurAreas'

const piece = (start, end, x = 100, kind = 'plate') => ({ start, end, box: [x, 100, x + 50, 130], kind })
const SIZE = { width: 1000, height: 500 }

describe('groupAreas', () => {
  it('joins pieces that follow each other and overlap', () => {
    const areas = [piece(0, 0.2), piece(0.201, 0.4, 110), piece(0.4, 0.6, 120)]
    const [group, ...rest] = groupAreas(areas)
    expect(rest).toEqual([])
    expect(group).toMatchObject({ kind: 'plate', start: 0, end: 0.6 })
    expect(group.pieces).toEqual(areas)
  })

  it('keeps apart another kind, another place, a pause and areas added by hand', () => {
    expect(groupAreas([piece(0, 0.2), piece(0.2, 0.4, 100, 'face')])).toHaveLength(2)
    expect(groupAreas([piece(0, 0.2), piece(0.2, 0.4, 400)])).toHaveLength(2)
    expect(groupAreas([piece(0, 0.2), piece(0.3, 0.4)])).toHaveLength(2)
    expect(groupAreas([piece(0, 0.2, 100, 'other'), piece(0.2, 0.4, 100, 'other')])).toHaveLength(2)
  })

  it('follows two plates side by side by the best overlap', () => {
    const groups = groupAreas([piece(0, 0.2, 100), piece(0, 0.2, 140), piece(0.2, 0.4, 135), piece(0.2, 0.4, 102)])
    expect(groups.map((group) => group.pieces.map(({ box }) => box[0]))).toEqual([[100, 102], [140, 135]])
  })

  it('lists groups by time and leaves the given list alone', () => {
    const areas = [piece(5, 6), piece(1, 2)]
    expect(groupAreas(areas).map(({ start }) => start)).toEqual([1, 5])
    expect(areas[0].start).toBe(5)
    expect(groupAreas([])).toEqual([])
  })
})

describe('areas and time', () => {
  it('counts the start and not the end', () => {
    const area = piece(1, 2)
    expect(activeAt([area], 0.9)).toEqual([])
    expect(activeAt([area], 0.9995)).toEqual([area])
    expect(activeAt([area], 1.9)).toEqual([area])
    expect(activeAt([area], 2)).toEqual([])
  })

  it('removes all of a group and nothing else', () => {
    const [a, b, other] = [piece(0, 1), piece(1, 2), piece(0, 2, 400)]
    expect(removeStretch([a, other, b], [a, b], 0, 2)).toEqual([other])
  })

  it('cuts a stretch out of the middle and keeps what is before and after', () => {
    const [a, b, c] = [piece(0, 1), piece(1, 2), piece(2, 3)]
    expect(removeStretch([a, b, c], [a, b, c], 0.5, 2.25)).toEqual([piece(0, 0.5), piece(2.25, 3)])
    expect(removeStretch([a], [a], 0.4, 0.6)).toEqual([piece(0, 0.4), piece(0.6, 1)])
    const [untouched] = removeStretch([a, b], [a, b], 1, 2)
    expect(untouched).toBe(a)
  })

  it('sees no change when an added area is removed again', () => {
    const saved = [piece(0, 1)]
    const added = newArea([1.04, 2, 30, 40], 0.12345, 2)
    expect(added).toEqual({ start: 0.123, end: 2, box: [1, 2, 30, 40], kind: 'other' })
    expect(sameAreas([...saved, added], saved)).toBe(false)
    expect(sameAreas(removeStretch([...saved, added], [added], 0, 5), saved)).toBe(true)
  })
})

describe('boxes', () => {
  it('draws in any direction, inside the picture and never empty', () => {
    expect(boxBetween([300, 200], [100, 50], SIZE)).toEqual([100, 50, 300, 200])
    expect(boxBetween([900, 400], [1200, 700], SIZE)).toEqual([900, 400, 1000, 500])
    expect(boxBetween([1000, 500], [1000, 500], SIZE)).toEqual([992, 492, 1000, 500])
    expect(boxBetween([-5, -5], [-9, -9], SIZE)).toEqual([0, 0, 8, 8])
  })

  it('moves to the edge and keeps its size', () => {
    expect(moveBox([100, 100, 200, 200], -500, 900, SIZE)).toEqual([0, 400, 100, 500])
  })

  it('moves one corner, also past the opposite one', () => {
    expect(moveCorner([100, 100, 200, 200], 'se', 50, 20, SIZE)).toEqual([100, 100, 250, 220])
    expect(moveCorner([100, 100, 200, 200], 'nw', -50, -20, SIZE)).toEqual([50, 80, 200, 200])
    expect(moveCorner([100, 100, 200, 200], 'ne', -150, 10, SIZE)).toEqual([50, 110, 100, 200])
  })

  it('moves with the arrow keys and resizes with Shift', () => {
    const box = [100, 100, 200, 200]
    expect(boxAfterKey(box, 'ArrowRight', false, SIZE)).toEqual([105, 100, 205, 200])
    expect(boxAfterKey(box, 'ArrowUp', false, SIZE)).toEqual([100, 97.5, 200, 197.5])
    expect(boxAfterKey(box, 'ArrowDown', true, SIZE)).toEqual([100, 100, 200, 202.5])
    expect(boxAfterKey([100, 100, 108, 200], 'ArrowLeft', true, SIZE)).toEqual([100, 100, 108, 200])
    expect(boxAfterKey(box, 'Tab', false, SIZE)).toBeNull()
  })
})

describe('time fields', () => {
  it('shows a stored time so that it reads back unchanged', () => {
    expect([0, 72.4, 2.399, 59.9996, 600.05].map(formatTimeInput)).toEqual(
      ['0:00.0', '1:12.4', '0:02.399', '1:00.0', '10:00.05'])
    for (const time of [0, 2.399, 72.4, 299.967]) expect(parseTime(formatTimeInput(time))).toBeCloseTo(time, 6)
  })

  it('reads minutes and seconds, or seconds alone', () => {
    expect(parseTime(' 1:05.5 ')).toBe(65.5)
    expect(parseTime('72,4')).toBe(72.4)
    for (const text of ['', 'abc', '1:75', '-1', '1:', '1:2:3', '.']) expect(parseTime(text)).toBeNull()
  })

  it('refuses an empty stretch and ends at the end of the video', () => {
    expect(readStretch('0:01', '0:02', 10)).toEqual({ from: 1, to: 2 })
    expect(readStretch('0:01', '0:20', 10.0004)).toEqual({ from: 1, to: 10.001 })
    expect(readStretch('0:02', '0:02', 10).error).toMatch(/later/)
    expect(readStretch('0:12', '0:20', 10).error).toMatch(/before the end/)
    expect(readStretch('x', '0:20', 10).error).toMatch(/minutes and seconds/)
    expect(readStretch('0:01', '0:20', NaN)).toEqual({ from: 1, to: 20 })
  })
})
