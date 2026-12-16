import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, render } from '@testing-library/react'
import { useAnalysisUpdates } from '../useAnalysisUpdates'

class FakeWebSocket {
  static instances = []

  constructor(url) {
    this.url = url
    this.closed = false
    this.onopen = null
    this.onmessage = null
    this.onclose = null
    FakeWebSocket.instances.push(this)
  }

  // A real socket fires close after close(); doing the same exercises the
  // hook's "closed by us" path on unmount.
  close() {
    this.closed = true
    this.onclose?.()
  }

  // Helpers for the test: what the server or the network would do.
  open() {
    this.onopen?.()
  }

  receive(data) {
    this.onmessage?.({ data })
  }

  drop() {
    this.onclose?.()
  }
}

function Host({ apiBase, onUpdate }) {
  useAnalysisUpdates(apiBase, onUpdate)
  return null
}

const latest = () => FakeWebSocket.instances[FakeWebSocket.instances.length - 1]
const instanceCount = () => FakeWebSocket.instances.length

describe('useAnalysisUpdates', () => {
  beforeEach(() => {
    FakeWebSocket.instances = []
    vi.stubGlobal('WebSocket', FakeWebSocket)
    vi.useFakeTimers()
  })

  afterEach(() => {
    cleanup()
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('opens ws:// for an http API base', () => {
    render(<Host apiBase="http://localhost:8000" onUpdate={vi.fn()} />)

    expect(instanceCount()).toBe(1)
    expect(latest().url).toBe('ws://localhost:8000/ws/analysis/')
  })

  it('opens wss:// for an https API base', () => {
    render(<Host apiBase="https://api.example.com" onUpdate={vi.fn()} />)

    expect(instanceCount()).toBe(1)
    expect(latest().url).toBe('wss://api.example.com/ws/analysis/')
  })

  it('opens nothing without an API base or with an unparsable one', () => {
    render(<Host apiBase="" onUpdate={vi.fn()} />)
    render(<Host apiBase="not a url" onUpdate={vi.fn()} />)

    expect(instanceCount()).toBe(0)
  })

  it('passes analysis messages with a video_id to onUpdate and ignores the rest', () => {
    const onUpdate = vi.fn()
    render(<Host apiBase="http://localhost:8000" onUpdate={onUpdate} />)
    const socket = latest()
    socket.open()

    socket.receive('not json')
    socket.receive(JSON.stringify({ type: 'analysis' }))
    socket.receive(JSON.stringify({ type: 'other', video_id: 'v1' }))
    socket.receive('null')
    expect(onUpdate).not.toHaveBeenCalled()

    socket.receive(JSON.stringify({ type: 'analysis', video_id: 'v1', analysis_status: 'complete' }))
    expect(onUpdate).toHaveBeenCalledTimes(1)
    expect(onUpdate).toHaveBeenCalledWith({ type: 'analysis', video_id: 'v1', analysis_status: 'complete' })
  })

  it('reconnects after 1 s, then 2 s, and resets the delay once a connection opens', () => {
    render(<Host apiBase="http://localhost:8000" onUpdate={vi.fn()} />)

    latest().drop()
    vi.advanceTimersByTime(999)
    expect(instanceCount()).toBe(1)
    vi.advanceTimersByTime(1)
    expect(instanceCount()).toBe(2)
    expect(latest().url).toBe('ws://localhost:8000/ws/analysis/')

    latest().drop()
    vi.advanceTimersByTime(1999)
    expect(instanceCount()).toBe(2)
    vi.advanceTimersByTime(1)
    expect(instanceCount()).toBe(3)

    // Opening resets the backoff to 1 s.
    latest().open()
    latest().drop()
    vi.advanceTimersByTime(999)
    expect(instanceCount()).toBe(3)
    vi.advanceTimersByTime(1)
    expect(instanceCount()).toBe(4)
  })

  it('caps the reconnect delay at 30 s', () => {
    render(<Host apiBase="http://localhost:8000" onUpdate={vi.fn()} />)

    // 1, 2, 4, 8, 16 s, then 30 s rather than 32.
    for (const delay of [1000, 2000, 4000, 8000, 16000]) {
      latest().drop()
      vi.advanceTimersByTime(delay)
    }
    expect(instanceCount()).toBe(6)

    latest().drop()
    vi.advanceTimersByTime(29999)
    expect(instanceCount()).toBe(6)
    vi.advanceTimersByTime(1)
    expect(instanceCount()).toBe(7)
  })

  it('closes the socket on unmount and does not reconnect', () => {
    const { unmount } = render(<Host apiBase="http://localhost:8000" onUpdate={vi.fn()} />)
    const socket = latest()

    unmount()

    expect(socket.closed).toBe(true)
    vi.advanceTimersByTime(60000)
    expect(instanceCount()).toBe(1)
  })

  it('cancels a pending reconnect on unmount', () => {
    const { unmount } = render(<Host apiBase="http://localhost:8000" onUpdate={vi.fn()} />)
    latest().drop()

    unmount()
    vi.advanceTimersByTime(60000)

    expect(instanceCount()).toBe(1)
  })

  it('keeps one socket across re-renders and delivers to the latest onUpdate', () => {
    const first = vi.fn()
    const { rerender } = render(<Host apiBase="http://localhost:8000" onUpdate={first} />)

    const handlers = [vi.fn(), vi.fn(), vi.fn()]
    for (const handler of handlers) {
      rerender(<Host apiBase="http://localhost:8000" onUpdate={handler} />)
    }

    expect(instanceCount()).toBe(1)

    act(() => {
      latest().receive(JSON.stringify({ type: 'analysis', video_id: 'v1' }))
    })

    expect(handlers[2]).toHaveBeenCalledTimes(1)
    expect(handlers[2]).toHaveBeenCalledWith({ type: 'analysis', video_id: 'v1' })
    expect(first).not.toHaveBeenCalled()
    expect(handlers[0]).not.toHaveBeenCalled()
    expect(handlers[1]).not.toHaveBeenCalled()
  })

  it('reopens the socket when the API base changes', () => {
    const onUpdate = vi.fn()
    const { rerender } = render(<Host apiBase="http://localhost:8000" onUpdate={onUpdate} />)
    const first = latest()

    rerender(<Host apiBase="https://api.example.com" onUpdate={onUpdate} />)

    expect(first.closed).toBe(true)
    expect(instanceCount()).toBe(2)
    expect(latest().url).toBe('wss://api.example.com/ws/analysis/')
    vi.advanceTimersByTime(60000)
    expect(instanceCount()).toBe(2)
  })
})
