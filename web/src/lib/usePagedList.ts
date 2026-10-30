import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { PAGE_SIZE, fetchRows } from "./pagedRows";

export { PAGE_SIZE };

export function usePagedList<T>(key: unknown[], fetchPage: (limit: number, offset: number) => Promise<T[]>,
                                options: { refetchInterval?: number; pageSize?: number } = {}) {
  const pageSize = options.pageSize ?? PAGE_SIZE;
  const [wanted, setWanted] = useState(pageSize);
  const query = useQuery({
    queryKey: [...key, wanted],
    queryFn: () => fetchRows(fetchPage, wanted),
    refetchInterval: options.refetchInterval,
    placeholderData: keepPreviousData,
  });
  const rows = (query.data ?? []).slice(0, wanted);
  return {
    query, rows,
    hasMore: (query.data?.length ?? 0) > wanted,
    showingAll: wanted === Infinity,
    loadMore: () => setWanted((w) => w + pageSize),
    loadAll: () => setWanted(Infinity),
    reset: () => setWanted(pageSize),
    expanded: wanted > pageSize,
  };
}
