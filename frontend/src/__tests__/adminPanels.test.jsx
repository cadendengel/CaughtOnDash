import { expect, vi, describe, it, afterEach } from 'vitest'
import { render, screen, fireEvent, within, waitFor, renderHook, cleanup } from '@testing-library/react'

import { ModerationPanel } from '../admin/ModerationPanel'
import { AllVideosPanel } from '../admin/AllVideosPanel'
import { useAdminQueues } from '../admin/useAdminQueues'

afterEach(() => {
  cleanup()
})

const NOW = Date.parse('2026-06-01T00:00:00Z')

const renderModeration = (props = {}) =>
  render(
    <ModerationPanel
      moderation={null}
      error=""
      onRetry={vi.fn()}
      onDecide={vi.fn()}
      onOpenDetail={vi.fn()}
      busyById={{}}
      {...props}
    />,
  )

const STUCK_ENTRY = {
  video_id: 'v-stuck',
  title: 'Wedged upload',
  duration_seconds: 30,
  attempt_number: 1,
  previous_attempts: 0,
  last_result: null,
}

const AWAITING_ENTRY = {
  video_id: 'v-new',
  title: 'Fresh upload',
  attempt_number: 1,
}

describe('ModerationPanel', () => {
  it('shows the empty card when nothing needs attention', () => {
    renderModeration({ moderation: { counts: { total: 0 }, groups: {} } })
    expect(screen.getByText('Nothing needs attention')).toBeTruthy()
  })

  it('shows the error text', () => {
    renderModeration({ error: 'Could not reach the server.' })
    expect(screen.getByText('Could not reach the server.')).toBeTruthy()
  })

  it('renders only the groups that have entries, with their counts', () => {
    renderModeration({ moderation: { counts: { total: 1 }, groups: { stuck: [STUCK_ENTRY] } } })

    const heading = screen.getByRole('heading', { level: 3 })
    expect(heading.textContent).toContain('Needs attention')
    expect(within(heading).getByText('1')).toBeTruthy()

    const group = screen.getByRole('heading', { level: 4 })
    expect(group.textContent).toContain('Stuck processing')
    expect(within(group).getByText('1')).toBeTruthy()

    // Groups missing from moderation.groups render nothing.
    expect(screen.queryByText('Analysis failed')).toBeNull()
    expect(screen.queryByText('Not started')).toBeNull()
    expect(screen.getByText('Wedged upload')).toBeTruthy()
  })

  it('lets a title that is one long file name wrap inside its row', () => {
    const title = '20261216_142233_front_camera_export_final_version_highway_12.mp4'
    renderModeration({ moderation: { counts: { total: 1 }, groups: { stuck: [{ ...STUCK_ENTRY, title }] } } })

    expect(screen.getByText(title).parentElement.className.split(' ')).toContain('wrap-anywhere')
  })

  it('renders a row whose last_result is the object the moderation API sends', () => {
    const failedEntry = {
      video_id: 'v-failed',
      title: 'Crashed analysis',
      attempt_number: 2,
      previous_attempts: 1,
      last_result: {
        attempt_number: 1,
        status: 'failed',
        summary: '',
        tags: [],
        error: 'decoder crashed',
        finished_at: '2026-06-01T00:00:00Z',
      },
    }
    const doneEntry = {
      video_id: 'v-done',
      title: 'Re-requested clip',
      attempt_number: 2,
      previous_attempts: 1,
      last_result: {
        attempt_number: 1,
        status: 'complete',
        summary: 'Parking lot, no incident',
        tags: ['parking'],
        error: '',
        finished_at: '2026-06-01T00:00:00Z',
      },
    }
    renderModeration({
      moderation: { counts: { total: 2 }, groups: { failed: [failedEntry], stuck: [doneEntry] } },
    })

    expect(screen.getByText('Crashed analysis')).toBeTruthy()
    expect(screen.getByText('Attempt 1 failed: decoder crashed')).toBeTruthy()
    expect(screen.getByText('Attempt 1: Parking lot, no incident')).toBeTruthy()
  })

  it('shows no last-result line for a null or empty last_result', () => {
    const emptyEntry = { ...STUCK_ENTRY, video_id: 'v-empty', title: 'Empty result', last_result: {} }
    renderModeration({
      moderation: { counts: { total: 2 }, groups: { stuck: [STUCK_ENTRY, emptyEntry] } },
    })

    for (const title of ['Wedged upload', 'Empty result']) {
      const row = screen.getByText(title).closest('li')
      // Only the title and the duration/attempt line, no last-result line.
      expect(row.querySelectorAll('div > span').length).toBe(2)
    }
    expect(screen.queryByText(/Attempt \d/)).toBeNull()
    expect(screen.queryByText('Never analyzed')).toBeNull()
  })

  it('renders nothing before the queue loads', () => {
    const { container } = renderModeration({ moderation: null })
    expect(container.firstChild).toBeNull()
  })

  it('calls onDecide for Start and Skip and onRetry for Retry', () => {
    const onDecide = vi.fn()
    const onRetry = vi.fn()
    renderModeration({
      moderation: { counts: { total: 2 }, groups: { awaiting_review: [AWAITING_ENTRY], stuck: [STUCK_ENTRY] } },
      onDecide,
      onRetry,
    })

    fireEvent.click(screen.getByRole('button', { name: 'Start' }))
    expect(onDecide).toHaveBeenLastCalledWith('v-new', true)
    fireEvent.click(screen.getByRole('button', { name: 'Skip' }))
    expect(onDecide).toHaveBeenLastCalledWith('v-new', false)
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(onRetry).toHaveBeenCalledWith('v-stuck')
  })

  it('disables a row while its request runs', () => {
    renderModeration({
      moderation: { counts: { total: 1 }, groups: { awaiting_review: [AWAITING_ENTRY] } },
      busyById: { 'v-new': true },
    })
    expect(screen.getByRole('button', { name: 'Start' }).disabled).toBe(true)
    expect(screen.getByRole('button', { name: 'Skip' }).disabled).toBe(true)
  })
})

const video = (overrides = {}) => ({
  video_id: 'v-1',
  title: 'Alpha road',
  state: 'not_started',
  state_label: 'Not started',
  analyzer_version: '',
  attempt_number: 0,
  duration_seconds: 0,
  analysis_progress: 0,
  created_at: '2026-05-31T00:00:00Z',
  last_result: null,
  ...overrides,
})

const renderAllVideos = (props = {}) =>
  render(
    <AllVideosPanel
      allVideos={{ items: [video()], count: 1, total: 1, truncated: false }}
      error=""
      loading={false}
      sort={{ key: 'created_at', direction: 'desc' }}
      onSort={vi.fn()}
      onOpenDetail={vi.fn()}
      now={NOW}
      {...props}
    />,
  )

describe('AllVideosPanel', () => {
  it('shows a never-analyzed video and a zero duration as --', () => {
    renderAllVideos()
    const row = screen.getByText('Alpha road').closest('tr')
    expect(within(row).getByText('Never analyzed')).toBeTruthy()
    // Analyzer and Length both fall back to '--'.
    expect(within(row).getAllByText('--').length).toBe(2)
  })

  it('describes a failed attempt with no error recorded', () => {
    renderAllVideos({
      allVideos: {
        items: [video({ state: 'failed', state_label: 'Failed', last_result: { status: 'failed', attempt_number: 2 } })],
        count: 1,
        total: 1,
      },
    })
    expect(screen.getByText('Attempt 2 failed: no error recorded')).toBeTruthy()
  })

  it('calls onSort with the column key when a header is clicked', () => {
    const onSort = vi.fn()
    renderAllVideos({ onSort })
    fireEvent.click(screen.getByRole('button', { name: /Title/ }))
    expect(onSort).toHaveBeenCalledWith('title')
  })

  it('marks the sorted column with aria-sort', () => {
    renderAllVideos({ sort: { key: 'title', direction: 'asc' } })
    const header = screen.getByRole('button', { name: /Title/ }).closest('th')
    expect(header.getAttribute('aria-sort')).toBe('ascending')
    const uploaded = screen.getByRole('button', { name: /Uploaded/ }).closest('th')
    expect(uploaded.getAttribute('aria-sort')).toBe('none')
  })

  it('shows the truncated-list notice', () => {
    renderAllVideos({ allVideos: { items: [video()], count: 1, total: 900, truncated: true } })
    expect(screen.getByText(/Showing the first 1 of 900/)).toBeTruthy()
  })

  it('shows the error text instead of the table', () => {
    renderAllVideos({ error: 'Could not load the video list.' })
    expect(screen.getByText('Could not load the video list.')).toBeTruthy()
    expect(screen.queryByRole('table')).toBeNull()
  })
})

describe('useAdminQueues', () => {
  const MODERATION_URL = 'http://api.test/api/videos/admin/moderation/'

  const setup = () => {
    // Defined once so its identity stays stable across rerenders, like App's
    // useCallback-wrapped authFetch.
    const authFetch = vi.fn(async () => ({
      ok: true,
      json: async () => ({ counts: { total: 0 }, groups: {} }),
    }))
    const hook = renderHook(({ active }) => useAdminQueues({ authFetch, apiBase: 'http://api.test', active }), {
      initialProps: { active: false },
    })
    const moderationCalls = () => authFetch.mock.calls.filter(([url]) => url === MODERATION_URL).length
    return { authFetch, hook, moderationCalls }
  }

  it('reloads the moderation queue each time it becomes active, and never while inactive', async () => {
    const { authFetch, hook, moderationCalls } = setup()
    expect(authFetch).not.toHaveBeenCalled()

    hook.rerender({ active: true })
    await waitFor(() => expect(moderationCalls()).toBe(1))
    await waitFor(() => expect(hook.result.current.moderation).toEqual({ counts: { total: 0 }, groups: {} }))

    // Staying active does not refetch.
    hook.rerender({ active: true })
    expect(moderationCalls()).toBe(1)

    hook.rerender({ active: false })
    expect(moderationCalls()).toBe(1)

    hook.rerender({ active: true })
    await waitFor(() => expect(moderationCalls()).toBe(2))
    expect(authFetch.mock.calls.every(([url]) => url === MODERATION_URL)).toBe(true)
  })

  it('reports a failed moderation load', async () => {
    const authFetch = vi.fn(async () => ({ ok: false, json: async () => ({}) }))
    const { result } = renderHook(() => useAdminQueues({ authFetch, apiBase: 'http://api.test', active: true }))
    await waitFor(() => expect(result.current.moderationError).toBe('Could not load the moderation queue.'))
  })
})
