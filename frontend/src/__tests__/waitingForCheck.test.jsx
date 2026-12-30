// The owner's clips that wait for a check: listed on the Feed, each leading to
// the checking page.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'

vi.mock('@clerk/react', () => import('./helpers/clerkStub'))

import App from '../App'

let waiting
let asked

const respond = (status, body = {}) => ({ ok: status < 400, status, json: async () => body })
const video = {
  id: 'v1', title: 'Night drive', owner_clerk_user_id: 'test-user', visibility: 'unlisted', tags: [], can_review_copy: true,
}
const answer = (path) => {
  if (path === '/api/videos/waiting-for-check/') {
    asked += 1
    return waiting === null ? respond(500) : respond(200, { videos: waiting })
  }
  if (path === '/api/videos/v1/') return respond(200, { video })
  if (path === '/api/videos/v1/copy-review/') {
    return respond(200, { copy_review: {
      state: 'to_approve', version: 1, copy_id: 'one', areas: [], width: 1000, height: 500,
      playback_url: 'https://files.test/one.mp4',
    } })
  }
  return respond(200, { items: [] })
}

beforeEach(() => {
  waiting = [{ id: 'v1', title: 'Night drive' }]
  asked = 0
  vi.stubEnv('VITE_DEV_AUTH_USER_ID', '')
  vi.stubGlobal('scrollTo', vi.fn())
  vi.stubGlobal('fetch', vi.fn(async (url) => answer(new URL(url).pathname)))
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
  window.history.pushState({}, '', '/')
})

const list = () => screen.findByRole('region', { name: 'Waiting for your check (1)' })

describe('clips waiting for a check', () => {
  it('lists them on the feed and opens the checking page', async () => {
    render(<App />)
    const region = await list()
    expect(within(region).getByText('Night drive')).toBeTruthy()

    fireEvent.click(within(region).getByRole('button', { name: 'Check the blurring of Night drive' }))
    expect(await screen.findByRole('heading', { name: 'Check the blurring' })).toBeTruthy()
    expect(await screen.findByRole('button', { name: 'Approve this copy' })).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Back to the video' }))
    expect(await screen.findByRole('button', { name: 'Back to Feed' })).toBeTruthy()
  })

  it('asks again each time the feed is opened', async () => {
    render(<App />)
    await list()
    waiting = []
    fireEvent.click(screen.getByRole('button', { name: 'Search' }))
    fireEvent.click(screen.getByRole('button', { name: 'Feed' }))
    await screen.findByText('Your feed is empty')
    await vi.waitFor(() => expect(asked).toBe(2))
    expect(screen.queryByText(/Waiting for your check/)).toBeNull()
  })

  it.each([[[]], [null]])('shows nothing when the answer is %j', async (answered) => {
    waiting = answered
    render(<App />)
    await screen.findByText('Your feed is empty')
    await vi.waitFor(() => expect(asked).toBeGreaterThan(0))
    expect(screen.queryByText(/Waiting for your check/)).toBeNull()
  })
})
