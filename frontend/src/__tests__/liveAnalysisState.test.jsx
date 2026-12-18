// A live analysis update moves the card's derived state too: a card that loaded
// as 'Not started' must show the processing status once the socket says so.
import { expect, vi, describe, it, beforeEach, afterEach } from 'vitest'
import { render, screen, cleanup, act } from '@testing-library/react'

vi.mock('@clerk/react', () => ({
  SignIn: () => <div data-testid="signin" />,
  UserButton: () => null,
  useUser: () => ({ isLoaded: true, isSignedIn: true, user: { id: 'user_a', firstName: 'Test' } }),
  useAuth: () => ({ getToken: async () => 'user_a' }),
}))

import App from '../App'

class FakeWebSocket {
  static instances = []

  constructor(url) {
    this.url = url
    this.onopen = null
    this.onmessage = null
    this.onclose = null
    FakeWebSocket.instances.push(this)
  }

  close() {}

  receive(message) {
    this.onmessage?.({ data: JSON.stringify(message) })
  }
}

const ok = (body) => ({ ok: true, status: 200, json: async () => body })

const feedItem = {
  id: 'v1',
  title: 'Near miss on the freeway',
  tags: [{ text: 'freeway', source: 'user' }],
  thumbnail_url: 'https://example.com/thumb.jpg',
  created_at: '2026-01-01T00:00:00Z',
  state: 'not_started',
  state_label: 'Not started',
  approval_status: 'pending_review',
  analysis_status: 'not_started',
}

const analysisMessage = {
  type: 'analysis',
  video_id: 'v1',
  approval_status: 'approved',
  analysis_status: 'processing',
  analysis_stage: 'analyzing',
  analysis_progress: 40,
}

const deliver = (message) => act(() => FakeWebSocket.instances[0].receive(message))

beforeEach(() => {
  vi.stubEnv('VITE_DEV_AUTH_USER_ID', '')
  FakeWebSocket.instances = []
  vi.stubGlobal('WebSocket', FakeWebSocket)
  globalThis.fetch = vi.fn((url) => {
    const path = new URL(url).pathname
    if (path === '/api/auth/me/') return Promise.resolve(ok({ is_admin: false }))
    if (path === '/api/feed/') return Promise.resolve(ok({ items: [feedItem] }))
    return Promise.resolve(ok({ items: [] }))
  })
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

describe('live analysis updates carry the derived state', () => {
  it("moves a 'Not started' card to processing without a reload", async () => {
    render(<App />)
    await screen.findByText('Not started')
    expect(FakeWebSocket.instances.length).toBeGreaterThan(0)

    deliver({ ...analysisMessage, state: 'running', state_label: 'Running' })

    await screen.findByText('Processing: 40%')
    expect(screen.queryByText('Not started')).toBeNull()
    // The rest of the card is untouched.
    expect(screen.getByText('Near miss on the freeway')).toBeTruthy()
    expect(screen.getByText('freeway')).toBeTruthy()
  })

  it('keeps the current state when the message has no state keys (older backend)', async () => {
    render(<App />)
    await screen.findByText('Not started')

    deliver(analysisMessage)

    expect(screen.getByText('Not started')).toBeTruthy()
    expect(screen.queryByText('Processing: 40%')).toBeNull()
    expect(screen.getByText('Near miss on the freeway')).toBeTruthy()
  })
})
