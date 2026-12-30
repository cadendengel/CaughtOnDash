import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import { AiSummary, AnalysisStatus, DashcamBadge, DetectionTimeline, SoundList, TagPills } from '../components/VideoInfo'

describe('AnalysisStatus', () => {
  it('shows the progress of a processing run with its stage', () => {
    render(<AnalysisStatus post={{ analysis_status: 'processing', analysis_progress: 40, analysis_stage: 'detecting' }} />)
    expect(screen.getByText('Processing: 40%')).toBeTruthy()
    expect(screen.getByText('(detecting)')).toBeTruthy()
  })

  it('shows a finished run capitalised, with no progress bar', () => {
    const { container } = render(<AnalysisStatus post={{ analysis_status: 'complete' }} />)
    expect(screen.getByText('Complete')).toBeTruthy()
    expect(container.querySelector('[style]')).toBe(null)
  })

  it('shows the served label for a video that has not started', () => {
    render(<AnalysisStatus post={{ state: 'not_started', state_label: 'Not started', analysis_status: 'cancelled' }} />)
    expect(screen.getByText('Not started')).toBeTruthy()
  })

  it('renders nothing for an old row with no status and no state', () => {
    const { container } = render(<AnalysisStatus post={{}} />)
    expect(container.firstChild).toBe(null)
  })
})

describe('DashcamBadge and AiSummary', () => {
  it('render nothing for a post without a verdict or a summary', () => {
    expect(render(<DashcamBadge post={{}} />).container.firstChild).toBe(null)
    expect(render(<AiSummary post={{}} />).container.firstChild).toBe(null)
  })

  it.each([true, false])('keeps the badge at its text width in a grid (looks like dashcam: %s)', (looks) => {
    const { container } = render(<DashcamBadge post={{ dashcam_classification: { looks_like_dashcam: looks } }} />)
    expect(container.firstChild.classList.contains('justify-self-start')).toBe(true)
  })

  it('render the verdict with its reason and the summary when present', () => {
    render(<DashcamBadge post={{ dashcam_classification: { looks_like_dashcam: true, reason: 'road objects' } }} />)
    expect(screen.getByText('Looks like dashcam footage')).toBeTruthy()
    expect(screen.getByText('road objects')).toBeTruthy()

    render(<AiSummary post={{ ai_summary: 'Two cars passed.' }} />)
    expect(screen.getByText('Two cars passed.')).toBeTruthy()
  })
})

describe('AiSummary heading', () => {
  const NOTE = 'Written automatically from the video. It can be wrong.'

  it('adds the heading and the note only when asked', () => {
    const plain = render(<AiSummary post={{ ai_summary: 'Two cars passed.' }} />)
    expect(screen.queryByRole('heading')).toBe(null)
    expect(screen.queryByText(NOTE)).toBe(null)
    plain.unmount()

    render(<AiSummary post={{ ai_summary: 'Two cars passed.' }} withHeading />)
    expect(screen.getByRole('heading', { level: 3, name: 'What happened in this video' })).toBeTruthy()
    expect(screen.getByText('Two cars passed.')).toBeTruthy()
    expect(screen.getByText(NOTE)).toBeTruthy()
  })

  it.each([undefined, null, '', '   '])('renders nothing for a summary of %j, with or without the heading', (summary) => {
    expect(render(<AiSummary post={{ ai_summary: summary }} />).container.firstChild).toBe(null)
    expect(render(<AiSummary post={{ ai_summary: summary }} withHeading />).container.firstChild).toBe(null)
  })
})

describe('DetectionTimeline', () => {
  it('lists a detection with an m:ss button that seeks to it', () => {
    const onSeek = vi.fn()
    render(<DetectionTimeline video={{ ai_events: [{ label: 'car', timestamp_seconds: 65 }] }} onSeek={onSeek} />)

    expect(screen.getByText('What the analysis saw')).toBeTruthy()
    expect(screen.getByText('car')).toBeTruthy()
    expect(screen.getByText('single frame')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: '1:05' }))
    expect(onSeek).toHaveBeenCalledWith(65)
  })

  it('shows how long a tracked object stayed in view', () => {
    render(<DetectionTimeline video={{ ai_events: [{ label: 'truck', timestamp_seconds: 3, last_seen_seconds: 9 }] }} onSeek={() => {}} />)
    expect(screen.getByText('seen until 0:09')).toBeTruthy()
  })

  it('renders nothing without detections', () => {
    expect(render(<DetectionTimeline video={{}} onSeek={() => {}} />).container.firstChild).toBe(null)
  })
})

describe('SoundList', () => {
  const NOTE = 'Found automatically. It can be wrong, and a sound that is not listed may still have happened.'
  const EMPTY = 'No sounds were named. That does not prove there were none.'
  const items = [{ sound: 'siren', t_seconds: 65, score: 0.9 }]
  const list = (sounds, props = {}) => render(<SoundList video={{ sounds }} onSeek={() => {}} {...props} />)

  it('renders nothing without a list: a visitor, an older clip, or no analysis of the sound', () => {
    for (const sounds of [undefined, null, { available: false, items: [], shared: false }]) {
      expect(list(sounds, { onShare: () => {} }).container.firstChild).toBe(null)
    }
  })

  it('names a sound as possible, seeks to it and says what a missing sound means', () => {
    const onSeek = vi.fn()
    list({ items }, { onSeek })
    expect(screen.getByRole('heading', { name: 'Sounds in this video' })).toBeTruthy()
    expect(screen.getByText('Possible siren')).toBeTruthy()
    expect(screen.getByText(NOTE)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: '1:05' }))
    expect(onSeek).toHaveBeenCalledWith(65)
  })

  it('never shows a sound it does not know', () => {
    list({ available: true, items: [{ sound: 'speech', t_seconds: 3 }, { sound: 'toString', t_seconds: 4 }] })
    expect(screen.queryByRole('listitem')).toBe(null)
    expect(screen.getByText(EMPTY)).toBeTruthy()
  })

  it('says an empty list proves nothing, with nothing to share', () => {
    list({ available: true, items: [], shared: false }, { onShare: () => {} })
    expect(screen.getByText(EMPTY)).toBeTruthy()
    expect(screen.queryByRole('checkbox')).toBe(null)
  })

  it('has the checkbox for the owner only, showing the saved choice', () => {
    const onShare = vi.fn()
    const admin = list({ available: true, items, shared: false })
    expect(screen.queryByRole('checkbox')).toBe(null)
    admin.unmount()

    const owner = list({ available: true, items, shared: false }, { onShare })
    const box = screen.getByRole('checkbox', { name: 'Show this list to visitors' })
    fireEvent.click(box)
    expect(onShare).toHaveBeenCalledWith(true)
    expect(box.checked).toBe(false) // until the server has saved it
    owner.unmount()

    list({ available: true, items, shared: true }, { onShare, shareLoading: true, shareError: 'Could not save that choice.' })
    expect(screen.getByRole('checkbox').checked).toBe(true)
    expect(screen.getByRole('checkbox').disabled).toBe(true)
    expect(screen.getByRole('alert').textContent).toBe('Could not save that choice.')
  })
})

describe('TagPills', () => {
  const FIVE = ['one', 'two', 'three', 'four', 'five']

  it('shows three pills and a +2 more toggle for five tags', () => {
    const onToggle = vi.fn()
    render(<TagPills tags={FIVE} onToggle={onToggle} />)

    expect(screen.getByText('one')).toBeTruthy()
    expect(screen.getByText('three')).toBeTruthy()
    expect(screen.queryByText('four')).toBe(null)
    const toggle = screen.getByRole('button', { name: '+2 more' })
    expect(toggle.getAttribute('aria-expanded')).toBe('false')
    fireEvent.click(toggle)
    expect(onToggle).toHaveBeenCalledTimes(1)
  })

  it('shows every tag and Hide tags when expanded', () => {
    render(<TagPills tags={FIVE} expanded onToggle={() => {}} />)
    expect(screen.getByText('five')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Hide tags' })).toBeTruthy()
  })

  it('shows No tags yet and Add tags when editable with no tags', () => {
    render(<TagPills tags={[]} editable onToggle={() => {}} />)
    expect(screen.getByText('No tags yet')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Add tags' })).toBeTruthy()
  })

  // Today's quirk, kept: an editable list with nothing hidden still says
  // Add tags, so the Manage tags label is never reached.
  it('shows Add tags when editable with a few tags', () => {
    render(<TagPills tags={['one']} editable onToggle={() => {}} />)
    expect(screen.getByText('one')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Add tags' })).toBeTruthy()
  })

  it('renders nothing for a missing tag list when not editable', () => {
    expect(render(<TagPills tags={undefined} />).container.firstChild).toBe(null)
  })
})
