import { expect, vi, describe, it } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'

import IncidentReport from '../IncidentReport'
import { LOOKUPS, formatSeconds } from '../incidentHelpers'

// Shaped like the 2026-09-26 case: one moment with its overlay reading, one
// photo whose plate came back "S39 SCA" with the fourth character in doubt.
const REPORT = {
  kind: 'incident-report',
  video_id: 'v1',
  evidence: {
    sha256: 'a'.repeat(64),
    original_filename: '2026_0926_121621_2947.MOV',
    custody_status: 'verified',
    provenance: { hints: [{ code: 'apple_export', message: 'Exported through an iPhone, not the original.' }] },
    overlay: {
      available: true,
      clock: { start: '2026-09-26T12:16:19' },
      track: [{ t_seconds: 0.5, speed: 79, speed_unit: 'mph' }, { t_seconds: 48.7, speed: 104, speed_unit: 'mph' }],
    },
    moments: {
      available: true,
      signals: { audio: 'measured', jolt: 'measured' },
      moments: [{
        t_seconds: 26.1,
        score: 1.0,
        reasons: ['sharp sound at 26.1s', 'both signals agree within a second'],
        overlay: { clock: '2026-09-26T12:16:45', speed: 80, speed_unit: 'mph', lat: 30.228611, lon: -97.619722 },
        closest_vehicle: { label: 'bus', t_seconds: 26.1, largest_frame_share: 0.401 },
      }],
      possible: [{ t_seconds: 15.7, score: 0.577 }],
    },
  },
  report: { notes: 'Truck cut into my lane.' },
  other_party: { insurer: 'Acme Mutual' },
  artifacts: [
    { id: 'b1', kind: 'burst', url: 'https://signed/burst.jpg', t_seconds: 26.1, attempt_number: 2, label: 'Moment 1 burst' },
    { id: 'old', kind: 'burst', url: 'https://signed/old.jpg', t_seconds: 26.1, attempt_number: 1, label: 'Stale burst' },
    { id: 'cs', kind: 'contact_sheet', url: 'https://signed/sheet.jpg', attempt_number: 2 },
    {
      id: 'p1', kind: 'photo', url: 'https://signed/p1.preview.jpg', original_filename: 'IMG_3110.HEIC', sha256: 'b'.repeat(64),
      metadata: {
        exif: { taken_at: '2026-09-26T12:19:32-05:00', focal_length_35mm: 177,
          device: { make: 'Apple', model: 'iPhone 17 Pro' },
          gps: { lat: 30.2790167, lon: -97.5839472, accuracy_m: 2, heading_deg: 47.2, heading_ref: 'true', speed_kmh: 36 } },
        text: {
          available: true,
          plates: [{ text: 'S39 SCA', reads: 11, uncertain: [{ index: 3, read: 'S', could_be: ['5', '8', '9'] }] }],
          identifiers: [
            { kind: 'domain', value: 'cotrucks.com', may_be_truncated: true },
            { kind: 'usdot', value: '1234567', lookup: 'https://safer.fmcsa.dot.gov/query.asp?query_string=1234567' },
          ],
          legible: ['RENT-A-TRUCK', 'COMMERCIAL DUTY'],
        },
      },
    },
    { id: 'c1', kind: 'plate_crop', url: 'https://signed/crop.jpg', attempt_number: 2, label: 'Plate candidate: S39 SCA',
      metadata: { source_artifact_id: 'p1' } },
  ],
  access_log: [{ clerk_user_id: 'user_owner', action: 'view', as_admin: false, at: '2026-09-27T10:00:00Z' }],
}

const makeFetch = (overrides = {}) => {
  const calls = []
  const authFetch = vi.fn(async (url, options = {}) => {
    calls.push({ url, method: options.method || 'GET', body: options.body })
    const key = `${options.method || 'GET'} ${url.replace('http://api/api/videos/v1', '')}`
    const handler = overrides[key]
    if (handler) return handler(options)
    return { ok: true, json: async () => REPORT, blob: async () => new Blob(['zip']) }
  })
  return { authFetch, calls }
}

const renderReport = (fetchOverrides) => {
  const fetch = makeFetch(fetchOverrides)
  render(<IncidentReport videoId="v1" videoTitle="I-35 cut-in" apiBase="http://api" authFetch={fetch.authFetch} onBack={() => {}} />)
  return fetch
}

describe('IncidentReport', () => {
  it('shows each moment with the dashcam clock, speed and place', async () => {
    renderReport()
    const moment = await screen.findByTestId('moment')
    expect(within(moment).getByText('Moment 1 · 0:26.1')).toBeTruthy()
    expect(within(moment).getByText('2026-09-26 12:16:45')).toBeTruthy()
    expect(within(moment).getByText('80 mph')).toBeTruthy()
    expect(within(moment).getByText(/30\.22861°N 97\.61972°W/)).toBeTruthy()
    expect(within(moment).getByText('both signals agree within a second')).toBeTruthy()
    expect(screen.getByTestId('verdict-15.7').parentElement.textContent).toContain('0:15.7 (0.58)')
    expect(within(moment).getByText('score 1.00')).toBeTruthy()
    expect(within(moment).getByText(/A vehicle filling 40% of the frame/).textContent).toContain("detector's guess: bus")
    expect(screen.getByText('Exported through an iPhone, not the original.')).toBeTruthy()
  })

  it('shows only the latest attempt\'s images', async () => {
    renderReport()
    await screen.findByTestId('moment')
    expect(screen.getByAltText('Moment 1 burst')).toBeTruthy()
    expect(screen.queryByAltText('Stale burst')).toBeNull()
  })

  it('marks the doubtful plate character with its alternatives', async () => {
    renderReport()
    const plate = await screen.findByTestId('plate-reading')
    expect(plate.textContent).toBe('S39 SCA')
    const doubtful = within(plate).getByTitle('Read as S; could be 5, 8, 9')
    expect(doubtful.textContent).toBe('S')
    expect(screen.getByAltText('Plate candidate: S39 SCA')).toBeTruthy()   // the crop, to check against
  })

  it('reads the photo metadata and links carrier numbers to FMCSA', async () => {
    renderReport()
    const photo = await screen.findByTestId('photo')
    expect(within(photo).getByText('Apple iPhone 17 Pro, 177 mm equivalent')).toBeTruthy()
    expect(within(photo).getByText('47.2° true')).toBeTruthy()
    expect(within(photo).getByText('(may be cut off)')).toBeTruthy()
    expect(within(photo).getByText('FMCSA record').getAttribute('href')).toContain('1234567')
  })

  it('sends the ticks for report.pdf with one download, then clears them', async () => {
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    const { authFetch } = renderReport()
    const place = await screen.findByLabelText('Place')
    const plates = screen.getByLabelText('Plates')
    expect(place.checked || plates.checked).toBe(false)
    const download = () => fireEvent.click(screen.getByRole('button', { name: 'Download evidence package' }))
    const exports = () => authFetch.mock.calls.map(([url]) => url).filter((url) => url.includes('/export/'))

    download()
    await waitFor(() => expect(exports()).toEqual(['http://api/api/videos/v1/incident/export/']))
    await screen.findByRole('button', { name: 'Download evidence package' })

    fireEvent.click(plates)
    fireEvent.click(place)
    download()
    await waitFor(() => expect(exports()[1]).toBe('http://api/api/videos/v1/incident/export/?include=place,plates'))
    await waitFor(() => expect(place.checked || plates.checked).toBe(false))
    click.mockRestore()
  })

  it('saves the other party and notes', async () => {
    const { calls } = renderReport()
    const insurer = await screen.findByLabelText('Insurer')
    expect(insurer.value).toBe('Acme Mutual')
    fireEvent.change(screen.getByLabelText('Claim number'), { target: { value: 'CLM-42' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await screen.findByText('Saved.')
    const patch = calls.find((c) => c.method === 'PATCH')
    const body = JSON.parse(patch.body)
    expect(body.other_party.claim_number).toBe('CLM-42')
    expect(body.other_party.insurer).toBe('Acme Mutual')
    expect(body.notes).toBe('Truck cut into my lane.')
  })

  it('records a verdict on a moment, and clears it on a second click', async () => {
    let labels = []
    const { calls } = renderReport({
      'POST /incident/moments/label/': async (options) => {
        const { t_seconds, verdict } = JSON.parse(options.body)
        labels = verdict ? [{ t_seconds, verdict, analyzer_version: 'detect-4.6' }] : []
        return { ok: true, json: async () => ({ moment_labels: labels }) }
      },
    })
    const verdicts = await screen.findByTestId('verdict-26.1')
    const yes = within(verdicts).getByRole('button', { name: 'This is the incident' })
    expect(yes.getAttribute('aria-pressed')).toBe('false')

    fireEvent.click(yes)
    await waitFor(() => expect(yes.getAttribute('aria-pressed')).toBe('true'))
    expect(JSON.parse(calls.find((c) => c.method === 'POST').body)).toEqual({ t_seconds: 26.1, verdict: 'incident' })

    fireEvent.click(yes)
    await waitFor(() => expect(yes.getAttribute('aria-pressed')).toBe('false'))
    expect(JSON.parse(calls.filter((c) => c.method === 'POST').at(-1).body).verdict).toBeNull()
  })

  it('offers verdicts on the weaker candidates too', async () => {
    renderReport()
    const possible = await screen.findByTestId('verdict-15.7')
    expect(within(possible).getByRole('button', { name: 'Not an incident' })).toBeTruthy()
  })

  it('removes a photo only after confirming', async () => {
    const { calls } = renderReport()
    await screen.findByTestId('photo')
    const confirm = vi.spyOn(window, 'confirm')

    confirm.mockReturnValueOnce(false)
    fireEvent.click(screen.getByRole('button', { name: 'Remove photo' }))
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false)

    confirm.mockReturnValueOnce(true)
    fireEvent.click(screen.getByRole('button', { name: 'Remove photo' }))
    await screen.findByText('Removed IMG_3110.HEIC.')
    expect(calls.find((c) => c.method === 'DELETE').url).toMatch(/\/incident\/photos\/p1\/$/)
    confirm.mockRestore()
  })

  it('uploads photos and then offers to read them', async () => {
    const { calls } = renderReport()
    await screen.findByTestId('photo')
    const input = document.querySelector('input[type="file"]')
    fireEvent.change(input, { target: { files: [new File(['x'], 'IMG_1.HEIC', { type: 'image/heic' })] } })
    await screen.findByText(/text on the vehicle is read at the next analysis/)
    expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/incident/photos/'))).toBe(true)

    fireEvent.click(screen.getByRole('button', { name: 'Read text on photos' }))
    await screen.findByText(/Analysis requested/)
    expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/analyze/'))).toBe(true)
  })

  it('says why when the report cannot be loaded', async () => {
    renderReport({ 'GET /incident/': async () => ({ ok: false, json: async () => ({ detail: 'Not found.' }) }) })
    expect(await screen.findByText('Not found.')).toBeTruthy()
    expect(screen.getByText('Incident report unavailable')).toBeTruthy()
  })

  const renderWithMoments = (moments) => renderReport({
    'GET /incident/': async () => ({ ok: true, json: async () => ({ ...REPORT, evidence: { ...REPORT.evidence, moments } }) }),
  })
  const fallback = (text) => (_, el) => el?.tagName === 'P' && el.textContent === text

  it('explains a silent audio track when no moment was found', async () => {
    renderWithMoments({ available: true, signals: { audio: 'silent', jolt: 'measured' }, moments: [], possible: [] })
    expect(await screen.findByText(fallback(
      'No clear moment was found. The video’s audio track is silent, so only camera movement was measured.'))).toBeTruthy()
    expect(screen.queryByText(/no usable audio/)).toBeNull()
  })

  it('keeps the older audio wording for records saved before the silent value', async () => {
    renderWithMoments({ available: true, signals: { audio: 'unavailable', jolt: 'measured' }, moments: [], possible: [] })
    expect(await screen.findByText(fallback(
      'No clear moment was found. The video has no usable audio, so only camera movement was measured.'))).toBeTruthy()
  })

  it('names the video model when it ran and the audio track is silent', async () => {
    renderWithMoments({ available: true, signals: { audio: 'silent', vision: 'measured' }, moments: [], possible: [] })
    expect(await screen.findByText(fallback(
      'No clear moment was found. The video’s audio track is silent, so only camera movement and the video model were measured.'))).toBeTruthy()
  })

  it('says why the video model did not run', async () => {
    renderWithMoments({
      available: true, signals: { audio: 'measured', vision: 'unavailable', vision_reason: 'CUDA not available' },
      moments: [], possible: [],
    })
    expect(await screen.findByText(fallback(
      'No clear moment was found. The video risk model did not run: CUDA not available.'))).toBeTruthy()
  })

  it('reads the same for an analysis saved without a vision signal', async () => {
    renderWithMoments({ available: true, signals: { audio: 'unavailable' }, moments: [], possible: [] })
    expect(await screen.findByText(fallback(
      'No clear moment was found. The video has no usable audio, so only camera movement was measured.'))).toBeTruthy()
  })

  it.each([
    ['measured audio', { available: true, signals: { audio: 'measured', jolt: 'measured' }, moments: [], possible: [] }],
    ['no signals key', { available: true, moments: [], possible: [] }],
  ])('shows no audio sentence for %s', async (_, moments) => {
    renderWithMoments(moments)
    expect(await screen.findByText(fallback('No clear moment was found.'))).toBeTruthy()
  })

  const TRACKING_NOTE = 'Vehicle tracking was skipped because the video is longer than 7.5 minutes.'
  const withPossible = (possible, signals) => ({
    available: true, ...(signals ? { signals } : {}), moments: [], possible,
  })

  it('shows a possible candidate\'s reasons inside the Worth a glance block', async () => {
    const reason = 'car closing fast at 15.7s: time to collision about 0.9 s from how fast it grew'
    renderWithMoments(withPossible([{ t_seconds: 15.7, score: 0.7, reasons: [reason] }]))
    const verdict = await screen.findByTestId('verdict-15.7')
    const block = screen.getByText('Worth a glance').parentElement
    expect(within(block).getByText(reason)).toBeTruthy()
    expect(block.contains(verdict)).toBe(true)
  })

  it('renders a possible candidate without reasons as before, with no empty list', async () => {
    renderWithMoments(withPossible([{ t_seconds: 15.7, score: 0.577 }, { t_seconds: 20, score: 0.5, reasons: [] }]))
    await screen.findByTestId('verdict-15.7')
    const block = screen.getByText('Worth a glance').parentElement
    expect(block.textContent).toContain('0:15.7 (0.58)')
    expect(block.querySelector('ul')).toBeNull()
    expect(screen.getByTestId('verdict-20')).toBeTruthy()
    expect(screen.queryByText(TRACKING_NOTE)).toBeNull()
  })

  it('names closing vehicles in the section note', async () => {
    renderReport()
    await screen.findByTestId('moment')
    expect(screen.getByText(/a sharp sound, a camera jolt and vehicles closing in fast/)).toBeTruthy()
  })

  it('explains skipped vehicle tracking and stays silent otherwise', async () => {
    renderWithMoments(withPossible([], { audio: 'measured', jolt: 'measured', near_miss: 'skipped' }))
    expect(await screen.findByText(TRACKING_NOTE)).toBeTruthy()
  })

  it.each(['measured', 'unavailable', undefined])('shows no tracking note when near_miss is %s', async (state) => {
    renderWithMoments(withPossible([], { audio: 'measured', jolt: 'measured', near_miss: state }))
    await screen.findByText('No clear moment was found.')
    expect(screen.queryByText(TRACKING_NOTE)).toBeNull()
  })

  it('offers vehicle and carrier lookups only', async () => {
    renderReport()
    await screen.findByTestId('moment')
    const urls = LOOKUPS.flatMap((group) => group.links.map(([, url]) => url)).join(' ')
    expect(urls).not.toMatch(/pimeyes|receipt|highprogrammer/i)
    expect(screen.getByText('FMCSA record for USDOT 1234567')).toBeTruthy()
  })
})

describe('Route stored in the file', () => {
  const ROUTE = {
    status: 'found', unsure: false, time_basis: 'clip', max_speed_kmh: 112.65,
    started_at: '2026-09-26T17:16:19', ended_at: '2026-09-26T17:16:21',
    points: [
      { t_seconds: 0, at: '2026-09-26T17:16:19', lat: 30.5, lon: -97.5, speed_kmh: 80.47 },
      { t_seconds: 2, at: '2026-09-26T17:16:21', lat: 30.6, lon: -97.6, speed_kmh: 112.65 },
    ],
    places: [
      { t_seconds: 0, town: 'Testville', region: 'Texas', country: 'United States', distance_km: 1.609344 },
      { t_seconds: 2, town: 'Probe', region: 'Ontario', country: 'Canada', distance_km: null },
    ],
    shocks: [{ t_seconds: 1.4, g: 2 }],
  }
  const show = async (provenance) => {
    const report = { ...REPORT, evidence: { ...REPORT.evidence, provenance } }
    renderReport({ 'GET /incident/': async () => ({ ok: true, json: async () => report }) })
    return screen.findByTestId('stored-route')
  }

  it('shows times, towns, speed in mph, shocks and every point', async () => {
    const section = await show({ available: false, route: ROUTE })
    expect(within(section).getAllByText('2026-09-26 17:16:19').length).toBe(2)
    expect(section.textContent).toContain('Testville, Texas (1.0 mi away) at 0:00.0')
    expect(section.textContent).toContain('Probe, Ontario, Canada at 0:02.0')
    expect(within(section).getByText('50–70 mph')).toBeTruthy()
    expect(within(section).getByText('0:01.4 (2.0 g)')).toBeTruthy()
    expect(within(section).getAllByText('Google Maps')[0].getAttribute('href')).toContain('30.5,-97.5')
    expect(section.querySelector('details').open).toBe(false)
    expect(section.querySelectorAll('tbody tr').length).toBe(2)
    expect(within(section).getByText('GeoNames').getAttribute('href')).toBe('https://www.geonames.org/')
    expect(section.textContent).not.toContain('Unsure')
  })

  it('marks position and towns of a wrong camera as unsure, without a map link', async () => {
    const section = await show({ route: { ...ROUTE, unsure: true } })
    expect(within(section).getAllByText('Unsure').length).toBe(4)
    expect(within(section).queryByText('Google Maps')).toBeNull()
  })

  it('keeps time and speed when a wrong camera leaves no usable position', async () => {
    const points = ROUTE.points.map((p) => ({ ...p, lat: null, lon: null }))
    const section = await show({ route: { ...ROUTE, unsure: true, points, places: [] } })
    expect(section.textContent).toContain('not readable')
    expect(within(section).getByText('50–70 mph')).toBeTruthy()
    expect(within(section).queryByText('GeoNames')).toBeNull()
  })

  it('says "about" when the clock gave the time in the video, and copes without speed', async () => {
    const points = ROUTE.points.map((p) => ({ ...p, speed_kmh: null }))
    const section = await show({ route: { ...ROUTE, time_basis: 'near_clip', points, shocks: [] } })
    expect(section.textContent).toContain('at about 0:02.0')
    expect(within(section).getByText('not stored')).toBeTruthy()
    expect(within(section).getByText('none found')).toBeTruthy()
  })

  it.each([['clock'], ['first_point']])('shows no video time when it is not known (%s)', async (time_basis) => {
    // 'clock' has null here; no number may show even if one is there.
    const t_seconds = time_basis === 'clock' ? null : 15
    const at = '2026-09-26T17:16:20'
    const section = await show({ route: {
      ...ROUTE, time_basis,
      points: ROUTE.points.map((p) => ({ ...p, t_seconds })),
      places: [{ ...ROUTE.places[0], t_seconds, at }],
      shocks: [{ t_seconds, at, g: 2 }, { t_seconds, g: 3 }],
    } })
    expect(section.textContent).toContain('(1.0 mi away) at 2026-09-26 17:16:20')
    expect(section.textContent).toContain('2026-09-26 17:16:20 (2.0 g), time unknown (3.0 g)')
    expect(section.textContent).not.toMatch(/about|0:15/)
    expect(section.querySelector('tbody td').textContent).toBe('--')
    expect(Boolean(within(section).queryByText(/shown by the camera's clock/))).toBe(time_basis === 'clock')
  })

  it.each([
    ['none', { status: 'none', shocks: [] }, 'No route stored in this file.'],
    ['locked', { status: 'locked' }, 'This file holds a route, but the camera locked it, so it cannot be read.'],
    ['unavailable', { status: 'unavailable', reason: 'ExifTool is not installed on this worker' },
      'The file could not be checked for a route: ExifTool is not installed on this worker.'],
  ])('explains the state %s', async (_name, route, text) => {
    const section = await show({ route })
    expect(within(section).getByText(text)).toBeTruthy()
    expect(section.querySelector('dl')).toBeNull()
  })

  it('shows shocks when the file has no route', async () => {
    const section = await show({ route: { status: 'none', time_basis: 'clip', points: [], shocks: ROUTE.shocks } })
    expect(within(section).getByText('No route stored in this file.')).toBeTruthy()
    expect(within(section).getByText('0:01.4 (2.0 g)')).toBeTruthy()
  })

  it.each([[undefined], [null], [{}], [{ available: true, route: null }]])(
    'says a clip from before this was not checked yet (%j)', async (provenance) => {
      const section = await show(provenance)
      expect(within(section).getByText(/has not been checked for a route yet/)).toBeTruthy()
    })
})

describe('road signs', () => {
  const SIGNS = {
    status: 'checked', state: 'Ohio', checked_seconds: null,
    signs: [{ kind: 'route', text: 'I-70', t_seconds: 12 }, { kind: 'place', text: 'Alphaville', t_seconds: 61.5 }],
  }
  const show = async (provenance) => {
    const report = { ...REPORT, evidence: { ...REPORT.evidence, provenance } }
    renderReport({ 'GET /incident/': async () => ({ ok: true, json: async () => report }) })
    await screen.findByTestId('stored-route')
    return screen.queryByTestId('road-signs')
  }
  const facts = (section) => [...section.querySelectorAll('dd')].map((dd) => dd.textContent)

  it('shows the signs with their times, the likely state and the sources', async () => {
    const section = await show({ route: { status: 'none' }, signs: SIGNS })
    expect(facts(section)).toEqual(['I-70 at 0:12.0, Alphaville at 1:01.5', 'Ohio'])
    expect(within(section).getByText('GeoNames').getAttribute('href')).toBe('https://www.geonames.org/')
    expect(within(section).getByText('CC BY 4.0').getAttribute('href')).toContain('creativecommons.org')
    expect(section.textContent).toContain('US Census Bureau, TIGER/Line')
    expect(section.textContent).not.toContain('Only the first')
  })

  it('names no area when the signs leave a doubt, and says how far the check got', async () => {
    const section = await show({ signs: { ...SIGNS, state: null, checked_seconds: 180 } })
    expect(facts(section)[1]).toBe('too little to go on')
    expect(section.textContent).toContain('Only the first 3:00.0 of the video was checked.')
  })

  it.each([[[]], [null], [undefined]])('says there is too little to go on without signs (%j)', async (signs) => {
    const section = await show({ signs: { status: 'checked', state: null, signs } })
    expect(section.textContent).toContain('Too little to go on: no road signs could be read.')
    expect(section.querySelector('dl')).toBeNull()
    expect(within(section).queryByText('GeoNames')).toBeNull()
  })

  it('says why the signs could not be checked', async () => {
    const section = await show({
      signs: { status: 'unavailable', reason: 'the sign reader is not installed on this worker' } })
    expect(section.textContent).toContain(
      'The road signs could not be checked: the sign reader is not installed on this worker.')
  })

  it.each([[undefined], [null], [{}], [{ signs: null }], [{ signs: {} }]])(
    'says a clip from before this was not checked yet (%j)', async (provenance) => {
      const section = await show(provenance)
      expect(section.textContent).toContain('This file has not been checked for road signs yet.')
    })

  it('is not there when the file holds a route', async () => {
    expect(await show({ route: { status: 'found', points: [] }, signs: SIGNS })).toBeNull()
  })
})

describe('number plates', () => {
  const EMPTY = { status: '', error: '', checked_seconds: null, plates: [], can_request: true }
  const DONE = {
    ...EMPTY, status: 'done', can_request: false,
    plates: [
      { text: 'AB?1234', t_seconds: 12, url: 'https://signed/plate-1.jpg' },
      { text: 'XY98?', t_seconds: 61.5, url: null },
    ],
  }
  const reply = (body, ok = true) => async () => ({ ok, json: async () => body })
  const show = async (reading, overrides = {}) => {
    const fetch = renderReport({ 'GET /incident/': reply({ ...REPORT, plate_reading: reading }), ...overrides })
    await screen.findByTestId('stored-route')
    return { ...fetch, section: screen.queryByTestId('video-plates') }
  }
  const press = (name) => fireEvent.click(screen.getByRole('button', { name }))
  const buttons = (section) => within(section).queryAllByRole('button').map((b) => b.textContent)

  it('asks only when the owner presses the button, and keeps notes that are not saved', async () => {
    const { calls, section } = await show(EMPTY, {
      'POST /incident/plates/': reply({ plate_reading: { ...EMPTY, status: 'pending', can_request: false } }),
    })
    expect(calls.map((c) => c.method)).toEqual(['GET'])
    expect(section.textContent).toContain('A reading is a lead, never proof')
    expect(section.textContent).toContain('This is not part of the evidence package.')
    fireEvent.change(screen.getByLabelText('Your notes'), { target: { value: 'not saved yet' } })
    press('Read the plates')
    expect(await within(section).findByText('Waiting to be read. This can take a while.')).toBeTruthy()
    expect(buttons(section)).toEqual(['Check again', 'Cancel'])
    expect(calls.map((c) => c.method)).toEqual(['GET', 'POST'])
    expect(screen.getByLabelText('Your notes').value).toBe('not saved yet')
  })

  it.each(['pending', 'processing'])('checks again while it is %s, and keeps notes that are not saved', async (status) => {
    let reading = { ...EMPTY, status, can_request: false }
    const { section } = await show(reading, {
      'GET /incident/': async () => ({ ok: true, json: async () => ({ ...REPORT, plate_reading: reading }) }),
    })
    fireEvent.change(screen.getByLabelText('Your notes'), { target: { value: 'not saved yet' } })
    reading = DONE
    press('Check again')
    expect(await within(section).findAllByTestId('video-plate')).toHaveLength(2)
    expect(screen.getByLabelText('Your notes').value).toBe('not saved yet')
  })

  it('cancels a request without a question', async () => {
    const confirm = vi.spyOn(window, 'confirm')
    const { section } = await show({ ...EMPTY, status: 'pending', can_request: false }, {
      'DELETE /incident/plates/': reply({ plate_reading: EMPTY }),
    })
    press('Cancel')
    expect(await within(section).findByText('Read the plates')).toBeTruthy()
    expect(confirm).not.toHaveBeenCalled()
    confirm.mockRestore()
  })

  it('shows each reading with its time and its picture', async () => {
    const { section } = await show({ ...DONE, checked_seconds: 180 })
    const [first, second] = within(section).getAllByTestId('video-plate')
    expect(first.textContent).toBe('AB?1234at 0:12.0')
    expect(within(first).getByAltText('Plate at 0:12.0').getAttribute('src')).toBe('https://signed/plate-1.jpg')
    expect(second.textContent).toContain('at 1:01.5')
    expect(second.textContent).toContain('Image unavailable')
    expect(section.textContent).toContain('Only the first 3:00.0 of the video was checked.')
    expect(buttons(section)).toEqual(['Delete the result'])
  })

  it.each([['with plates', DONE.plates], ['without a plate', []]])(
    'says nothing about a part when the whole video was read, %s', async (_, plates) => {
      const { section } = await show({ ...DONE, plates })
      expect(buttons(section)).toEqual(['Delete the result'])
      expect(section.textContent).not.toContain('Only the first')
    })

  it('deletes the result only after a yes, and keeps notes that are not saved', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const { calls, section } = await show(DONE, { 'DELETE /incident/plates/': reply({ plate_reading: EMPTY }) })
    fireEvent.change(screen.getByLabelText('Your notes'), { target: { value: 'not saved yet' } })
    press('Delete the result')
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false)
    confirm.mockReturnValue(true)
    press('Delete the result')
    expect(await within(section).findByText('Read the plates')).toBeTruthy()
    expect(within(section).queryByTestId('video-plate')).toBeNull()
    expect(screen.getByLabelText('Your notes').value).toBe('not saved yet')
    confirm.mockRestore()
  })

  it('says when no plate could be read', async () => {
    const { section } = await show({ ...DONE, plates: [] })
    expect(section.textContent).toContain('No plate could be read.')
  })

  it.each([['failed', false], ['too_long', true]])('offers another try after the failure %s', async (error, long) => {
    const { section } = await show({ ...EMPTY, status: 'failed', error })
    expect(section.textContent).toContain('The plates could not be read.')
    expect(section.textContent.includes('The video is too long.')).toBe(long)
    expect(buttons(section)).toEqual(['Try again'])
  })

  it('gives an admin no button to ask', async () => {
    const { section } = await show({ ...EMPTY, can_request: false })
    expect(section.textContent).toContain('The plates have not been read.')
    expect(buttons(section)).toEqual([])
  })

  it('says why a request was refused, and can be pressed again', async () => {
    const { section } = await show(EMPTY, { 'POST /incident/plates/': reply({ detail: 'The video is not ready.' }, false) })
    press('Read the plates')
    expect((await within(section).findByRole('alert')).textContent).toBe('The video is not ready.')
    expect(screen.getByRole('button', { name: 'Read the plates' }).disabled).toBe(false)
  })

  it.each([[undefined], [null]])('is not there when the server does not send it (%j)', async (reading) => {
    expect((await show(reading)).section).toBeNull()
  })
})

describe('formatSeconds', () => {
  it('rounds a time just under a minute up to the minute', () => {
    expect([59.94, 59.96, 299.96].map(formatSeconds)).toEqual(['0:59.9', '1:00.0', '5:00.0'])
  })
})
