import type { ReactNode } from "react";
import { ApiError } from "../api/client";

export function Skeleton({ height = 16, width = "100%" }: { height?: number; width?: number | string }) {
  return <div className="skeleton" style={{ height, width }} aria-hidden="true" />;
}

export function LoadingBlock({ label = "Loading", rows = 3 }: { label?: string; rows?: number }) {
  return (
    <div role="status" aria-live="polite" style={{ display: "grid", gap: 10, padding: "8px 0" }}>
      <span className="visually-hidden">{label}…</span>
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} height={18} width={`${90 - i * 12}%`} />
      ))}
    </div>
  );
}

export function ErrorState({ error, title = "Something went wrong" }: { error: unknown; title?: string }) {
  const apiError = error instanceof ApiError ? error : null;
  return (
    <div className="state error" role="alert">
      <strong>{apiError?.status === 404 ? "Not found" : title}</strong>
      <div className="subtle">{error instanceof Error ? error.message : "Unexpected error"}</div>
      {apiError?.requestId && <span className="ref">Reference: {apiError.requestId}</span>}
    </div>
  );
}

export function EmptyState({ children }: { children: ReactNode }) {
  return <div className="state">{children}</div>;
}
