// The owner's checkbox on the open video: a save changes only sounds.shared, and
// a failed one leaves the checkbox as it was.
import { expect, vi, describe, it, beforeEach, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'

vi.mock('@clerk/react', () => import('./helpers/clerkStub'))

import App from '../App'

const ok = (body) => ({ ok: true, status: 200, json: async () => body })
const openVideo = {
  id: 'v1',
  title: 'Night drive',
  owner_clerk_user_id: 'test-user',
  tags: [],
  sounds: { available: true, items: [{ sound: 'siren', t_seconds: 12, score: 0.8 }], shared: false },
}

let answerPatch

beforeEach(() => {
  vi.stubEnv('VITE_DEV_AUTH_USER_ID', '')
  window.history.pushState({}, '', '/?video=v1')
  globalThis.fetch = vi.fn((url, options) => {
    const path = new URL(url).pathname
    if (options?.method === 'PATCH') return Promise.resolve(answerPatch())
    if (path === '/api/videos/v1/') return Promise.resolve(ok({ video: openVideo }))
    return Promise.resolve(ok({ items: [] }))
  })
})

afterEach(() => {
  cleanup()
  vi.unstubAllEnvs()
  window.history.pushState({}, '', '/')
})

const box = () => screen.findByRole('checkbox', { name: 'Show this list to visitors' })
const patches = () => globalThis.fetch.mock.calls.filter(([, options]) => options?.method === 'PATCH')

describe('sharing the sounds of a video', () => {
  it('saves the choice and keeps the list, although the answer has no sounds', async () => {
    answerPatch = () => ok({ video: { id: 'v1', title: 'Night drive' } })
    render(<App />)
    fireEvent.click(await box())

    await waitFor(async () => expect((await box()).checked).toBe(true))
    expect(screen.getByText('Possible siren')).toBeTruthy()
    const [[url, options]] = patches()
    expect(new URL(url).pathname).toBe('/api/videos/v1/manage/')
    expect(JSON.parse(options.body)).toEqual({ share_sounds: true })
  })

  it('leaves the checkbox as it was when saving fails', async () => {
    answerPatch = () => ({ ok: false, status: 400, json: async () => ({}) })
    render(<App />)
    fireEvent.click(await box())

    expect((await screen.findByRole('alert')).textContent).toBe('Could not save that choice.')
    expect((await box()).checked).toBe(false)
    expect((await box()).disabled).toBe(false)
  })
})
