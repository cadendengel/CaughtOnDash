// The muted parts of a video: what a visitor reads, and the owner's controls.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'

vi.mock('@clerk/react', () => import('./helpers/clerkStub'))

import App from '../App'
import { VoiceParts } from '../detail/VoiceParts'

const part = (start, end, muted = true) => ({ start, end, muted })
const FOUND = { choice: { off: false, parts: [part(5.4, 18.2), part(70, 71.5)] }, muted: [[5.4, 18.2], [70, 71.5]], state: 'ready' }

const show = (voices, props = {}) => {
  const onSave = vi.fn(async () => true)
  const onSeek = vi.fn()
  const { video, ...rest } = props
  render(
    <VoiceParts video={{ id: 'v1', visibility: 'public', voices, ...video }} onSeek={onSeek} onSave={onSave} {...rest} />,
  )
  return { onSave, onSeek }
}
const box = (name) => screen.getByRole('checkbox', { name })
const save = () => fireEvent.click(screen.getByRole('button', { name: 'Save sound' }))
const add = (from, to) => {
  fireEvent.change(screen.getByLabelText('Mute from'), { target: { value: from } })
  fireEvent.change(screen.getByLabelText('to'), { target: { value: to } })
  fireEvent.submit(screen.getByLabelText('to').closest('form'))
}

afterEach(cleanup)

describe('what everyone sees', () => {
  it('names the times, rounded outwards, and promises nothing', () => {
    show({ muted: [[5.4, 18.2], [70, 71]] }, { onSave: undefined })
    expect(screen.getByRole('heading', { name: 'Voices muted' })).toBeTruthy()
    expect(screen.getByText('0:05 to 0:19, 1:10 to 1:11')).toBeTruthy()
    expect(screen.getByText('Found automatically. Some talk may still be heard.')).toBeTruthy()
    expect(screen.queryByRole('checkbox')).toBe(null)
    expect(screen.queryByRole('button')).toBe(null)
  })

  it('says nothing when nothing is muted or nothing is known', () => {
    for (const voices of [null, undefined, { muted: null }, { choice: null, muted: [], state: 'ready' }]) {
      show(voices, { onSave: undefined })
      expect(screen.queryByRole('heading')).toBe(null)
      cleanup()
    }
  })
})

describe('what the owner can change', () => {
  it('unmutes one part and saves only then', async () => {
    const { onSave } = show(FOUND)
    save()
    expect(onSave).not.toHaveBeenCalled()
    fireEvent.click(box('Mute 0:05 to 0:19'))
    expect(screen.getByRole('status').textContent).toBe('Not saved yet.')
    expect(onSave).not.toHaveBeenCalled()
    save()
    expect(onSave).toHaveBeenCalledWith({ off: false, parts: [part(5.4, 18.2, false), part(70, 71.5)] })
    await waitFor(() => expect(screen.getByRole('status').textContent).toBe(''))
  })

  it('keeps the draft when saving fails', async () => {
    const onSave = vi.fn(async () => false)
    show(FOUND, { onSave, error: 'Could not save that choice.' })
    fireEvent.click(box('Mute 0:05 to 0:19'))
    save()
    await waitFor(() => expect(onSave).toHaveBeenCalled())
    expect(box('Mute 0:05 to 0:19').checked).toBe(false)
    expect(screen.getByRole('alert').textContent).toBe('Could not save that choice.')
  })

  it('adds a missed part in its place and refuses times that make no sense', () => {
    const { onSave } = show(FOUND)
    for (const [from, to] of [['', ''], ['0:12', '0:10'], ['x', '0:12'], ['0:75', '2:00'], ['0:10', '0:10']]) {
      add(from, to)
      expect(screen.getByRole('alert').textContent).toContain('Write both times like 0:10')
    }
    add('0:20', '22.5')
    expect(screen.queryByRole('alert')).toBe(null)
    add('1:00:00', '1:00:01')
    save()
    expect(onSave.mock.calls[0][0].parts).toEqual([
      part(5.4, 18.2), part(20, 22.5), part(70, 71.5), part(3600, 3601)])
  })

  it('turns muting off and on without losing the parts', () => {
    const { onSave } = show(FOUND)
    fireEvent.click(box('Mute voices for visitors'))
    expect(screen.queryByRole('checkbox', { name: 'Mute 0:05 to 0:19' })).toBe(null)
    save()
    expect(onSave).toHaveBeenLastCalledWith({ off: true, parts: FOUND.choice.parts })
    fireEvent.click(box('Mute voices for visitors'))
    expect(box('Mute 0:05 to 0:19').checked).toBe(true)
  })

  it('plays from just before a part', () => {
    const { onSeek } = show(FOUND)
    fireEvent.click(screen.getByRole('button', { name: 'Listen from 1:10' }))
    expect(onSeek).toHaveBeenCalledWith(68)
  })

  it('says how the copy stands', () => {
    const cases = [
      [{ ...FOUND, state: 'waiting' }, {}, 'The new version is being made. Visitors hear the old one until it is ready. Reload the page to check.'],
      [{ choice: null, muted: null, state: 'waiting' }, { preparing: true }, 'The version for visitors is being made. Reload the page to check.'],
      [{ ...FOUND, state: 'failed' }, {}, 'The new version could not be made. Save again to retry.'],
      [FOUND, {}, ''],
    ]
    for (const [voices, video, text] of cases) {
      const { onSave } = show(voices, { video })
      expect(screen.getByRole('status').textContent).toBe(text)
      save()
      expect(onSave).toHaveBeenCalledTimes(voices.state === 'failed' ? 1 : 0)
      cleanup()
    }
  })

  it('says what an approval that is needed means for visitors', () => {
    const later = 'When the new version is ready, visitors cannot see the video until you approve it.'
    const made = 'Visitors cannot see this video until a new version is ready and you approve it.'
    const shared = 'Visitors can see this video only after you share it and approve its new version.'
    const cases = [
      ['ready', 'approved', 'public', '', `Not saved yet. ${later}`],
      ['waiting', 'approved', 'unlisted',
        `The new version is being made. Visitors hear the old one until it is ready. Reload the page to check. ${later}`,
        `Not saved yet. ${later}`],
      ['waiting', 'preparing', 'public',
        `The version for visitors is being made. Reload the page to check. ${made}`, `Not saved yet. ${made}`],
      ['ready', 'to_approve', 'public',
        'Visitors cannot see this video until you approve the new version under "Check the blurring".',
        `Not saved yet. ${made}`],
      ['failed', 'failed', 'public',
        `The new version could not be made. Save again to retry. ${made}`, `Not saved yet. ${made}`],
      ['ready', 'approved', 'private', '', `Not saved yet. ${shared}`],
      ['', 'none', 'private', shared, `Not saved yet. ${shared}`],
    ]
    for (const [state, approval, visibility, saved, changed] of cases) {
      show({ ...FOUND, state, approval }, { video: { visibility, preparing: approval !== 'approved' } })
      expect(screen.getByRole('status').textContent).toBe(saved)
      fireEvent.click(box('Mute 0:05 to 0:19'))
      expect(screen.getByRole('status').textContent).toBe(changed)
      cleanup()
    }
  })

  it('never offers the original sound as the muted result', () => {
    const video = { playing_original: true, playback_url: 'https://x.test/original.mp4' }
    const cases = [
      ['ready', 'to_approve', /nothing muted\. To hear the new version, open "Check the blurring" below\.$/],
      ['waiting', 'preparing', /nothing muted\. When the new version is ready, you can hear it under "Check the blurring"\.$/],
      ['failed', 'failed', /nothing muted\.$/],
    ]
    for (const [state, approval, text] of cases) {
      const { onSeek } = show({ ...FOUND, state, approval }, { video })
      expect(screen.getByText(text)).toBeTruthy()
      expect(screen.queryByRole('button', { name: /^Listen from/ })).toBe(null)
      fireEvent.click(screen.getByRole('button', { name: 'Listen to the original from 1:10' }))
      expect(onSeek).toHaveBeenCalledWith(68)
      cleanup()
    }
    show({ ...FOUND, approval: 'approved' }, { video: { ...video, playing_original: false } })
    expect(screen.queryByText(/original sound/)).toBe(null)
    expect(screen.getByRole('button', { name: 'Listen from 1:10' })).toBeTruthy()
  })

  it('asks to listen when no voices were found, and a part can still be added', () => {
    show({ choice: { off: false, parts: [] }, muted: [], state: 'ready' })
    expect(screen.queryByText('Voices muted')).toBe(null)
    expect(screen.getByText(/^No voices were found\. Listen before you share/)).toBeTruthy()
    expect(screen.getByLabelText('Mute from')).toBeTruthy()
  })

  it('shows muting as on for a new clip, and as off for a copy from before it', () => {
    show({ choice: null, muted: null, state: '' }, { video: { visibility: 'private' } })
    expect(box('Mute voices for visitors').checked).toBe(true)
    // Adding a part now would replace the search for voices.
    expect(screen.queryByLabelText('Mute from')).toBe(null)
    cleanup()
    for (const state of ['ready', '']) {
      const { onSave } = show({ choice: null, muted: null, state })
      expect(box('Mute voices for visitors').checked).toBe(false)
      fireEvent.click(box('Mute voices for visitors'))
      save()
      expect(onSave).toHaveBeenCalledWith({ off: false, parts: null })
      cleanup()
    }
  })
})

describe('saving from the page', () => {
  const ok = (body) => ({ ok: true, status: 200, json: async () => body })
  let answerPatch

  beforeEach(() => {
    vi.stubEnv('VITE_DEV_AUTH_USER_ID', '')
    window.history.pushState({}, '', '/?video=v1')
    const video = { id: 'v1', title: 'Night drive', owner_clerk_user_id: 'test-user', tags: [], voices: FOUND }
    globalThis.fetch = vi.fn((url, options) => {
      if (options?.method === 'PATCH') return Promise.resolve(answerPatch())
      return Promise.resolve(ok(new URL(url).pathname === '/api/videos/v1/' ? { video } : { items: [] }))
    })
  })

  afterEach(() => {
    vi.unstubAllEnvs()
    window.history.pushState({}, '', '/')
  })

  it('sends the choice and shows the answer', async () => {
    answerPatch = () =>
      ok({ video: { id: 'v1', voices: { ...FOUND, choice: { off: true, parts: [] }, state: 'waiting' } } })
    render(<App />)
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Mute voices for visitors' }))
    save()
    expect(await screen.findByText(/^The new version is being made/)).toBeTruthy()
    const [url, options] = globalThis.fetch.mock.calls.find(([, given]) => given?.method === 'PATCH')
    expect(new URL(url).pathname).toBe('/api/videos/v1/manage/')
    expect(JSON.parse(options.body)).toEqual({ voices: { off: true, parts: FOUND.choice.parts } })
  })

  it('shows why the server refused', async () => {
    answerPatch = () => ({ ok: false, status: 409, json: async () => ({ detail: 'Not here.' }) })
    render(<App />)
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Mute voices for visitors' }))
    save()
    expect((await screen.findByRole('alert')).textContent).toBe('Not here.')
    expect(box('Mute voices for visitors').checked).toBe(false)
  })
})
