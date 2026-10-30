import type { LmsSyncResult } from "../api/types";
import { fmtInt } from "./format";

/** One line describing what a manual sync did. */
export function describeSyncResult(r: LmsSyncResult): string {
  if (r.status === "retrying" || r.status === "failed") {
    return `The LMS did not answer successfully (${r.error ?? "unknown error"}); the sync will retry with backoff.`;
  }
  if (r.received === 0) return "Already up to date: the LMS had no new events.";
  const parts = [`${fmtInt(r.inserted)} stored`];
  if (r.duplicates) parts.push(`${fmtInt(r.duplicates)} already had`);
  if (r.rejected) parts.push(`${fmtInt(r.rejected)} rejected`);
  const pages = r.pages === 1 ? "1 page" : `${r.pages} pages`;
  return `Fetched ${fmtInt(r.received)} events in ${pages}: ${parts.join(", ")}.${r.has_more ? " More are waiting; the next run continues." : ""}`;
}
