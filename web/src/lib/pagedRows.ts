export const PAGE_SIZE = 20;
const MAX_PAGE = 500;   // the API's largest page

/**
 * Rows fetched page by page: `limit + 1` rows, so we know whether there are more, in requests of at most
 * MAX_PAGE. "All" keeps fetching until a short page. The whole visible list is refetched on the interval,
 * so live lists stay live however far they were expanded.
 */
export async function fetchRows<T>(fetchPage: (limit: number, offset: number) => Promise<T[]>,
                                   wanted: number): Promise<T[]> {
  const rows: T[] = [];
  for (;;) {
    const limit = Math.min(MAX_PAGE, wanted + 1 - rows.length);
    const page = await fetchPage(limit, rows.length);
    rows.push(...page);
    if (page.length < limit || rows.length > wanted) return rows;
  }
}
