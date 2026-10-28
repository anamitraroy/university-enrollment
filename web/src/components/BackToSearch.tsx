import { Link, useLocation } from "react-router-dom";

/** Returns to the search the user came from (query and filter preserved), or to a fresh search. */
export function BackToSearch() {
  const from = (useLocation().state as { from?: string } | null)?.from ?? "";
  return (
    <nav className="breadcrumb" aria-label="Breadcrumb">
      <Link to={`/${from}`}>← Search</Link>
    </nav>
  );
}
