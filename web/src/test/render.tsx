import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { AuthProvider } from "../auth/AuthContext";

/** Renders inside a fresh query cache (no retries, so failures show at once) and the auth provider. */
export function renderWithAuth(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return { client, ...render(<QueryClientProvider client={client}><AuthProvider>{ui}</AuthProvider></QueryClientProvider>) };
}
