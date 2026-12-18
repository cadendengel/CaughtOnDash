// The Search page: the search form, result count, start and no-match cards,
// the list of results and Load more. App owns the query, results, total count
// and search status, so they survive leaving the page; each card is drawn by
// renderPost, as on the Feed. The label shows the server's total match count,
// or the number of loaded results when the count is missing or too small.
import {
  CARD,
  CARD_COPY,
  COMMENTS_EMPTY,
  EYEBROW,
  FORM_MESSAGE_ERROR,
  GHOST_BTN,
  PAGE_CONTENT,
  PAGE_HEADING,
  PRIMARY_BTN,
  SECONDARY_BTN,
} from '../ui'

export function SearchPage({
  query,
  searchedQuery = '',
  results,
  loading,
  error,
  hasSearched,
  totalCount = null,
  hasMore = false,
  loadingMore = false,
  loadMoreError = '',
  onLoadMore,
  onQueryChange,
  onSearch,
  onClear,
  renderPost,
}) {
  const shownCount =
    Number.isFinite(totalCount) && totalCount >= results.length ? totalCount : results.length

  const handleSubmit = (event) => {
    event.preventDefault()
    onSearch()
  }

  return (
    <section className={`${PAGE_CONTENT} gap-5`}>
      <div className={PAGE_HEADING}>
        <h2>Search</h2>
        <p>Find clips by title, description, or tags.</p>
      </div>

      <form className="grid gap-4 rounded-card border border-ink/10 bg-white/85 p-5 shadow-card" onSubmit={handleSubmit}>
        <label className="grid gap-2 font-semibold text-ink [&>span]:text-[0.94rem]">
          <span>Search videos</span>
          <div className="flex flex-wrap gap-2">
            <input
              type="text"
              className="min-w-0 flex-[1_1_280px] rounded-control border border-ink/15 bg-white/95 px-4 py-3 font-normal text-ink"
              value={query}
              onChange={(event) => onQueryChange(event.target.value)}
              placeholder="freeway merge, near miss, brake check..."
            />
            <button type="submit" className={`${PRIMARY_BTN} mt-0`} disabled={loading}>
              {loading ? 'Searching...' : 'Search'}
            </button>
          </div>
        </label>

        <div className="flex flex-wrap gap-2">
          <button type="button" className={`${SECONDARY_BTN} mt-0`} onClick={() => onSearch()} disabled={loading}>
            Refresh results
          </button>
          <button
            type="button"
            className={GHOST_BTN}
            onClick={() => onClear()}
          >
            Clear
          </button>
        </div>
      </form>

      {error ? <p className={FORM_MESSAGE_ERROR}>{error}</p> : null}

      {hasSearched && !loading && !error ? (
        <div className="flex flex-wrap items-center gap-2 text-[0.94rem] text-muted">
          <span>{shownCount} result{shownCount === 1 ? '' : 's'}</span>
          {searchedQuery ? <span>for “{searchedQuery}”</span> : null}
        </div>
      ) : null}

      {!hasSearched && !loading ? (
        <div className={`${CARD} mt-0.5 p-6 ${CARD_COPY}`}>
          <p className={EYEBROW}>Start here</p>
          <h3>Search the video catalog</h3>
          <p>
            Try a title, a common driving phrase, or a tag to find matching clips.
          </p>
        </div>
      ) : null}

      {loading ? <p className={COMMENTS_EMPTY}>Searching…</p> : null}

      {hasSearched && !loading && results.length === 0 && !error ? (
        <div className={`${CARD} mt-0.5 p-6 ${CARD_COPY}`}>
          <p className={EYEBROW}>No matches</p>
          <h3>Nothing matched your search</h3>
          <p>Try fewer words or search by a tag name instead.</p>
        </div>
      ) : null}

      {results.length > 0 ? <div className="grid gap-4">{results.map(renderPost)}</div> : null}

      {results.length > 0 && hasMore && !loading && !error ? (
        <div className="grid w-full gap-2">
          {loadMoreError ? (
            <p role="alert" className={FORM_MESSAGE_ERROR}>{loadMoreError}</p>
          ) : null}
          <button
            type="button"
            className={`${SECONDARY_BTN} w-full`}
            disabled={loadingMore}
            onClick={() => onLoadMore()}
          >
            {loadingMore ? 'Loading…' : 'Load more'}
          </button>
        </div>
      ) : null}
    </section>
  )
}
