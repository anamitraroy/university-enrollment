/** Below a long list: how many are shown, and buttons to show more, all, or fewer again. */
export function LoadMore({ shown, hasMore, expanded, loading, onMore, onAll, onFewer, noun = "entries" }: {
  shown: number; hasMore: boolean; expanded: boolean; loading?: boolean; noun?: string;
  onMore: () => void; onAll: () => void; onFewer: () => void;
}) {
  if (!hasMore && !expanded) return null;
  return (
    <div className="load-more" role="group" aria-label={`Show more ${noun}`}>
      <span className="muted">Showing {shown.toLocaleString()} {noun}{hasMore ? "" : " (all)"}</span>
      {hasMore && (
        <>
          <button type="button" className="button secondary small" disabled={loading} onClick={onMore}>Load more</button>
          <button type="button" className="button secondary small" disabled={loading} onClick={onAll}>Load all</button>
        </>
      )}
      {expanded && <button type="button" className="button secondary small" onClick={onFewer}>Show fewer</button>}
      {loading && <span className="muted" role="status">Loading…</span>}
    </div>
  );
}
