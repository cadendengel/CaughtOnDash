// The page where the owner checks the blurring, opened through the app, against
// a stand-in server that keeps the areas and the copy as the real one does.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'

vi.mock('@clerk/react', () => import('./helpers/clerkStub'))

import App from '../App'

const PLATE = { start: 1, end: 3, box: [100, 100, 200, 150], kind: 'plate' }
const FACE = { start: 5, end: 6, box: [400, 100, 450, 160], kind: 'face' }

let server
let video

const respond = (status, body = {}) => ({ ok: status < 400, status, json: async () => body })
// Every answer signs new links, as the server does.
const review = () => {
  server.signed += 1
  const { state, version, copyId, areas } = server
  const shown = state === 'to_approve' || state === 'approved'
  return respond(200, { copy_review: {
    state, version, copy_id: shown ? copyId : '', areas,
    width: areas ? 1000 : null, height: areas ? 500 : null,
    playback_url: shown ? `https://files.test/${state}/${copyId}.mp4?${server.signed}` : '',
  } })
}

const answer = (path, options = {}) => {
  if (server.fail) return server.fail(path, options)
  if (path === '/api/videos/v1/') return respond(200, { video })
  if (path === '/api/videos/v1/copy-review/' && options.method === 'PUT') {
    const body = JSON.parse(options.body)
    server.puts.push(body)
    if (body.version !== server.version) return respond(409)
    Object.assign(server, { areas: body.areas, version: server.version + 1, state: 'preparing' })
    return review()
  }
  if (path === '/api/videos/v1/copy-review/') return review()
  if (path === '/api/videos/v1/copy-review/approve/') {
    server.approved.push(JSON.parse(options.body).copy_id)
    if (server.approved.at(-1) !== server.copyId) return respond(409)
    server.state = 'approved'
    return review()
  }
  return respond(200, { items: [] })
}

const media = { duration: 10, videoWidth: 1000, videoHeight: 500 }

beforeEach(() => {
  server = { state: 'to_approve', version: 3, copyId: 'one', areas: [PLATE, FACE], puts: [], approved: [], signed: 0 }
  video = {
    id: 'v1', title: 'Night drive', owner_clerk_user_id: 'test-user', visibility: 'public', tags: [], can_review_copy: true,
  }
  vi.stubEnv('VITE_DEV_AUTH_USER_ID', '')
  vi.stubGlobal('scrollTo', vi.fn())
  vi.stubGlobal('confirm', vi.fn(() => true))
  vi.stubGlobal('fetch', vi.fn(async (url, options) => answer(new URL(url).pathname, options)))
  for (const [name, value] of Object.entries(media)) {
    Object.defineProperty(name === 'duration' ? HTMLMediaElement.prototype : HTMLVideoElement.prototype, name, {
      configurable: true, get: () => value,
    })
  }
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {})
  window.history.pushState({}, '', '/?video=v1')
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
  delete HTMLMediaElement.prototype.duration
  delete HTMLVideoElement.prototype.videoWidth
  delete HTMLVideoElement.prototype.videoHeight
  window.history.pushState({}, '', '/')
})

const button = (name) => screen.getByRole('button', { name })
const click = (name) => fireEvent.click(button(name))
const player = () => screen.getByLabelText('The copy of your video')

const openPage = async () => {
  render(<App />)
  fireEvent.click(await screen.findByRole('button', { name: 'Check the blurring' }))
  await screen.findByRole('status')
}
const openPlayer = async () => {
  await openPage()
  fireEvent.loadedMetadata(player())
}
const seekTo = (seconds) => {
  player().currentTime = seconds
  fireEvent.seeked(player())
}
const setTimes = (from, to) => {
  if (from) fireEvent.change(screen.getByLabelText('From'), { target: { value: from } })
  if (to) fireEvent.change(screen.getByLabelText('To'), { target: { value: to } })
}

describe('checking the blurring', () => {
  it('says what the blurring is, in plain words', async () => {
    await openPlayer()
    expect(screen.getByText('Faces and plates are blurred automatically. Some may be missed.')).toBeTruthy()
    const text = document.querySelector('section').textContent
    expect(text).not.toMatch(/anonym/i)
    expect(text).not.toMatch(/\bAI\b/)
  })

  it('shows a frame at the times in the list', async () => {
    await openPlayer()
    expect(screen.queryAllByTestId('frame')).toHaveLength(0)
    expect(screen.getByText('Nothing is blurred at this moment.')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Show Plate, 0:01.0 to 0:03.0' }))
    expect(player().currentTime).toBe(1)
    fireEvent.seeked(player())
    const [frame, ...others] = screen.getAllByTestId('frame')
    expect(others).toHaveLength(0)
    expect(frame.style.left).toBe('10%')
    expect(frame.style.top).toBe('20%')
    seekTo(3)
    expect(screen.queryAllByTestId('frame')).toHaveLength(0)
  })

  it('shows long lists in parts', async () => {
    server.areas = Array.from({ length: 60 }, (_, i) => ({ ...PLATE, start: i, end: i + 0.5 }))
    await openPlayer()
    const list = screen.getByRole('heading', { name: 'All areas (60)' }).parentElement
    expect(within(list).getAllByRole('listitem')).toHaveLength(50)
    click('Show more')
    expect(within(list).getAllByRole('listitem')).toHaveLength(60)
    expect(screen.queryByRole('button', { name: 'Show more' })).toBeNull()
  })
})

describe('changing the areas', () => {
  it('adds an area with the keyboard and saves it with the others', async () => {
    await openPlayer()
    seekTo(4)
    click('Add a blurred area')
    const box = screen.getByRole('application', { name: 'New blurred area' })
    expect(document.activeElement).toBe(box)
    expect(player().controls).toBe(false)
    fireEvent.keyDown(box, { key: 'ArrowRight' })
    fireEvent.keyDown(box, { key: 'ArrowDown', shiftKey: true })
    expect(screen.getByLabelText('From').value).toBe('0:04.0')
    setTimes(null, '0:04.5')
    click('Add this area')

    expect(document.activeElement).toBe(button('Add a blurred area'))
    expect(button('Approve this copy').disabled).toBe(true)
    expect(screen.getByText(/changes that are not saved/)).toBeTruthy()
    click('Save and make a new copy')
    expect(await screen.findByText(/^A new copy is being made\./)).toBeTruthy()
    expect(server.puts).toEqual([{
      version: 3, width: 1000, height: 500,
      areas: [PLATE, FACE, { start: 4, end: 4.5, box: [405, 200, 605, 302.5], kind: 'other' }],
    }])
    expect(screen.queryByLabelText('The copy of your video')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Approve this copy' })).toBeNull()
    expect(document.activeElement).toBe(screen.getByRole('status'))
  })

  it('draws, moves and resizes the box with a pointer', async () => {
    await openPlayer()
    click('Add a blurred area')
    const layer = screen.getByTestId('draw-layer')
    layer.getBoundingClientRect = () => ({ left: 0, top: 0, width: 500, height: 250 })
    const pointer = (type, target, clientX, clientY, pointerId = 1) => {
      const event = new MouseEvent(type, { bubbles: true, cancelable: true, clientX, clientY })
      Object.defineProperty(event, 'pointerId', { value: pointerId })
      fireEvent(target, event)
    }
    const drag = (target, from, to, end = 'pointerup') => {
      pointer('pointerdown', target, ...from)
      pointer('pointermove', layer, ...to)
      pointer('pointermove', layer, 1, 1, 2) // another finger changes nothing
      pointer(end, layer, ...to)
    }
    const box = screen.getByRole('application')
    const place = () => ['left', 'top', 'width', 'height'].map((name) => parseFloat(box.style[name]))
    const before = place()
    drag(layer, [10, 10], [12, 12]) // a tap
    expect(place()).toEqual(before)
    drag(layer, [100, 100], [50, 50]) // up and to the left
    expect(place()).toEqual([10, 20, 10, 20])
    drag(box, [60, 60], [110, 60])
    expect(place()).toEqual([20, 20, 10, 20])
    drag(layer.querySelector('[data-grip="se"]'), [150, 100], [200, 125])
    expect(place()).toEqual([20, 20, 20, 30])
    drag(box, [110, 60], [160, 60], 'pointercancel')
    expect(place()).toEqual([20, 20, 20, 30])
  })

  it('refuses times that make no stretch', async () => {
    await openPlayer()
    click('Add a blurred area')
    setTimes('0:05', '0:04')
    click('Add this area')
    expect(screen.getByRole('alert').textContent).toBe('“To” must be later than “From”.')
    click('Cancel')
    expect(screen.queryByRole('alert')).toBeNull()
    expect(screen.queryByText(/changes that are not saved/)).toBeNull()
  })

  it('removes one area completely and another for a part of its time', async () => {
    await openPlayer()
    fireEvent.click(screen.getByRole('button', { name: 'Remove Face, 0:05.0 to 0:06.0' }))
    click('Remove all of it')
    fireEvent.click(screen.getByRole('button', { name: 'Remove Plate, 0:01.0 to 0:03.0' }))
    setTimes('0:01.5', '0:02')
    click('Remove this part')
    click('Save and make a new copy')
    await screen.findByText(/^A new copy is being made\./)
    expect(server.puts[0].areas).toEqual([{ ...PLATE, end: 1.5 }, { ...PLATE, start: 2 }])
  })

  it.each([[null], [[]]])('adds the first area when the stored list is %j', async (areas) => {
    server.areas = areas
    await openPlayer()
    click('Add a blurred area')
    click('Add this area')
    click('Save and make a new copy')
    await screen.findByText(/^A new copy is being made\./)
    expect(server.puts[0]).toMatchObject({ width: 1000, height: 500, areas: [{ start: 0, end: 2, kind: 'other' }] })
  })

  it('undoes the changes', async () => {
    await openPlayer()
    fireEvent.click(screen.getByRole('button', { name: 'Remove Face, 0:05.0 to 0:06.0' }))
    click('Remove all of it')
    click('Undo changes')
    expect(screen.getByRole('heading', { name: 'All areas (2)' })).toBeTruthy()
    expect(button('Approve this copy').disabled).toBe(false)
  })

  it('keeps the changes when saving fails, and does not overwrite newer areas', async () => {
    await openPlayer()
    fireEvent.click(screen.getByRole('button', { name: 'Remove Face, 0:05.0 to 0:06.0' }))
    click('Remove all of it')
    server.fail = () => respond(502)
    click('Save and make a new copy')
    expect((await screen.findByRole('alert')).textContent).toMatch(/could not be saved/)
    server.fail = null
    Object.assign(server, { version: 4, areas: [FACE] })
    click('Save and make a new copy')
    expect(await screen.findByText(/changed elsewhere/)).toBeTruthy()
    expect(screen.getByRole('heading', { name: 'All areas (1)' })).toBeTruthy()
    expect(server.areas).toEqual([FACE])
    click('Load the current areas')
    await screen.findAllByText('Face, 0:05.0 to 0:06.0')
    expect(screen.queryByText(/changed elsewhere/)).toBeNull()
    expect(button('Approve this copy').disabled).toBe(false)
  })

  it('asks before it hides an approved video, and before leaving with changes', async () => {
    server.state = 'approved'
    await openPlayer()
    fireEvent.click(screen.getByRole('button', { name: 'Remove Face, 0:05.0 to 0:06.0' }))
    click('Remove all of it')
    window.confirm.mockReturnValue(false)
    click('Save and make a new copy')
    click('Back to the video')
    expect(window.confirm).toHaveBeenCalledTimes(2)
    expect(server.puts).toEqual([])
    window.confirm.mockReturnValue(true)
    click('Back to the video')
    expect(await screen.findByRole('button', { name: 'Check the blurring' })).toBeTruthy()
  })
})

describe('waiting and approving', () => {
  it('approves the copy on the screen and goes on playing it from its new address', async () => {
    await openPlayer()
    expect(player().getAttribute('src')).toBe('https://files.test/to_approve/one.mp4?1')
    click('Approve this copy')
    expect(await screen.findByText('You approved this copy. It is what visitors see.')).toBeTruthy()
    expect(server.approved).toEqual(['one'])
    expect(player().getAttribute('src')).toBe('https://files.test/approved/one.mp4?2')
    expect(screen.queryByRole('button', { name: 'Approve this copy' })).toBeNull()
  })

  it('does not approve a copy that was replaced, and shows the new one', async () => {
    await openPlayer()
    server.copyId = 'two'
    click('Approve this copy')
    expect((await screen.findByRole('alert')).textContent).toMatch(/replaced and is not approved/)
    expect(server.state).toBe('to_approve')
    expect(player().getAttribute('src')).toMatch(/two\.mp4/)
    click('Approve this copy')
    await waitFor(() => expect(server.approved).toEqual(['one', 'two']))
  })

  it('looks for the new copy by itself, also after a failure, and stops when it is there', async () => {
    server.state = 'preparing'
    vi.useFakeTimers()
    render(<App />)
    await act(() => vi.advanceTimersByTimeAsync(100))
    click('Check the blurring')
    await act(() => vi.advanceTimersByTimeAsync(100))
    expect(screen.getByRole('status').textContent).toMatch(/^A new copy is being made\./)
    server.fail = () => { throw new TypeError('offline') }
    await act(() => vi.advanceTimersByTimeAsync(10_000))
    expect(screen.getByRole('alert').textContent).toMatch(/keeps trying/)
    server.fail = null
    Object.assign(server, { state: 'to_approve', copyId: 'two' })
    await act(() => vi.advanceTimersByTimeAsync(10_000))
    expect(player().getAttribute('src')).toMatch(/two\.mp4/)
    expect(screen.queryByRole('alert')).toBeNull()
    const calls = server.signed
    await act(() => vi.advanceTimersByTimeAsync(60_000))
    expect(server.signed).toBe(calls)
  })

  it('loads a video again whose link ran out, and keeps the changes', async () => {
    await openPlayer()
    fireEvent.click(screen.getByRole('button', { name: 'Remove Face, 0:05.0 to 0:06.0' }))
    click('Remove all of it')
    fireEvent.error(player())
    click('Load the video again')
    await waitFor(() => expect(player().getAttribute('src')).toBe('https://files.test/to_approve/one.mp4?2'))
    expect(screen.queryByText('The video cannot be played right now.')).toBeNull()
    expect(screen.getByRole('heading', { name: 'All areas (1)' })).toBeTruthy()
  })

  it.each([['none', /There is no copy to check/], ['failed', /could not be made/]])(
    'has nothing to approve in the state %s', async (state, text) => {
      server.state = state
      await openPage()
      expect(screen.getByRole('status').textContent).toMatch(text)
      expect(screen.queryByRole('button', { name: 'Approve this copy' })).toBeNull()
    })

  it('says so when the server knows no such copy', async () => {
    render(<App />)
    const open = await screen.findByRole('button', { name: 'Check the blurring' })
    server.fail = () => respond(404)
    fireEvent.click(open)
    expect(await screen.findByText('There is no copy to check for this video.')).toBeTruthy()
  })

  it('is not offered to anyone but the owner', async () => {
    video = { ...video, owner_clerk_user_id: 'someone-else' }
    render(<App />)
    await screen.findByText('Night drive')
    expect(screen.queryByRole('button', { name: 'Check the blurring' })).toBeNull()
  })
})
