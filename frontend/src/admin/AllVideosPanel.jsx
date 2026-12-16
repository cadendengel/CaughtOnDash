import { formatTimestamp } from '../time'
import { ALL_VIDEO_COLUMNS, STATE_ACCENT, describeLastResult, formatDuration } from './adminFormat'

// Every video and where it stands, sortable by column. `now` (milliseconds) is
// the clock App refreshes, for the Uploaded column's relative times.
// onOpenDetail is part of the props but reserved: no row opens a video yet.
export function AllVideosPanel({ allVideos, error, loading, sort, onSort, now }) {
  if (error) {
    return (
      <div className="mb-6 rounded-panel border border-line bg-surface px-5 py-[18px]">
        <p className="m-0 text-[0.9rem] text-[#9b2c2c]">{error}</p>
      </div>
    )
  }

  const items = allVideos?.items || []
  const { key: sortKey, direction } = sort
  const column = ALL_VIDEO_COLUMNS.find((c) => c.key === sortKey)

  // Sort a copy: `items` is state, and sorting in place would mutate it.
  const sorted = [...items].sort((a, b) => {
    const read = column?.sortValue || (() => '')
    const left = read(a)
    const right = read(b)
    if (left === right) {
      // Stable tiebreak so equal values do not shuffle between renders.
      return (a.video_id || '').localeCompare(b.video_id || '')
    }
    const order = left > right ? 1 : -1
    return direction === 'asc' ? order : -order
  })

  return (
    <div className="mb-6 rounded-panel border border-line bg-surface px-5 py-[18px]">
      <h3 className="m-0 mb-1 flex items-center gap-2 text-[1.05rem]">
        All videos
        {allVideos ? (
          <span className="rounded-full bg-[#eef1f5] px-2.5 py-px text-[0.8rem] text-muted">{allVideos.total}</span>
        ) : null}
      </h3>
      <p className="mt-1 mb-2.5 text-[0.85rem] text-muted">
        Every video and where it stands. Click a column to sort.
      </p>

      {allVideos?.truncated ? (
        <p className="mt-1 mb-2.5 text-[0.85rem] text-[#8a4b12]">
          Showing the first {allVideos.count} of {allVideos.total}. This table loads everything at
          once and has outgrown that.
        </p>
      ) : null}

      {loading && !allVideos ? (
        <p className="text-[0.85rem] text-muted">Loading...</p>
      ) : sorted.length === 0 ? (
        <p className="text-[0.85rem] text-muted">No videos yet.</p>
      ) : (
        // The table can outgrow narrow screens, so it scrolls inside its own
        // box rather than pushing the page sideways.
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-[0.85rem]">
            <thead>
              <tr className="border-b border-line text-left">
                {ALL_VIDEO_COLUMNS.map((col) => {
                  const isSorted = col.key === sortKey
                  const sortable = col.sortable !== false
                  return (
                    <th
                      key={col.key}
                      scope="col"
                      aria-sort={isSorted ? (direction === 'asc' ? 'ascending' : 'descending') : 'none'}
                      className={`whitespace-nowrap py-2 pr-4 font-semibold ${col.numeric ? 'text-right' : ''}`}
                    >
                      {sortable ? (
                        <button
                          type="button"
                          onClick={() => onSort(col.key)}
                          className="inline-flex items-center gap-1 font-semibold hover:text-brand"
                        >
                          {col.label}
                          <span aria-hidden="true" className={isSorted ? '' : 'opacity-25'}>
                            {isSorted && direction === 'asc' ? '↑' : '↓'}
                          </span>
                        </button>
                      ) : (
                        col.label
                      )}
                    </th>
                  )
                })}
              </tr>
            </thead>
            <tbody>
              {sorted.map((video) => (
                <tr key={video.video_id} className="border-b border-[#eef1f5] last:border-b-0">
                  <td className="max-w-[22ch] truncate py-2 pr-4" title={video.title}>
                    {video.title || 'Untitled'}
                  </td>
                  <td className="py-2 pr-4">
                    <span className={`whitespace-nowrap rounded-full px-2 py-px text-[0.78rem] ${STATE_ACCENT[video.state] || STATE_ACCENT.not_started}`}>
                      {video.state_label}
                      {video.state === 'running' && video.analysis_progress
                        ? ` ${video.analysis_progress}%`
                        : ''}
                    </span>
                  </td>
                  <td className="whitespace-nowrap py-2 pr-4 text-muted">
                    {video.analyzer_version || '--'}
                  </td>
                  <td className="py-2 pr-4 text-right text-muted">{video.attempt_number || 0}</td>
                  <td className="whitespace-nowrap py-2 pr-4 text-right text-muted">
                    {formatDuration(video.duration_seconds)}
                  </td>
                  <td className="whitespace-nowrap py-2 pr-4 text-muted">
                    {formatTimestamp(video.created_at, now)}
                  </td>
                  <td className="max-w-[34ch] truncate py-2 text-muted" title={describeLastResult(video)}>
                    {describeLastResult(video)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
