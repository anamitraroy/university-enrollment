import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";

/** Which optional features this deployment has configured (landing zone, assistant). Rarely changes. */
export function useFeatures() {
  return useQuery({ queryKey: ["features"], queryFn: api.features, staleTime: 5 * 60_000 });
}
