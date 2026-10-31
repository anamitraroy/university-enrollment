import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { SearchPage } from "./SearchPage";

vi.mock("../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/client")>();
  return { ...actual, api: { ...actual.api, search: vi.fn() } };
});

const result = (i: number) => ({ type: "course" as const, id: i, code: `CS ${100 + i}`, name: `Course ${i}`,
  context: "Computer Science", detail: "Undergraduate", status: "Active", score: 0 });

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><MemoryRouter><SearchPage /></MemoryRouter></QueryClientProvider>);
}

beforeEach(() => {
  vi.mocked(api.search).mockReset().mockResolvedValue({
    query: "", results: Array.from({ length: 30 }, (_, i) => result(i)),
    totals: { course: 80, program: 16 }, catalog: { course: 80, program: 16 },
  });
});

describe("SearchPage", () => {
  it("shows the catalog's size, each tab's count and how many are listed", async () => {
    renderPage();
    expect(await screen.findByText("The catalog has 80 courses and 16 programs.")).toBeInTheDocument();
    const tabs = screen.getByRole("group", { name: "Result type" });
    expect(within(tabs).getByRole("button", { name: /^All\s*96$/ })).toBeInTheDocument();
    expect(within(tabs).getByRole("button", { name: /^Courses\s*80$/ })).toBeInTheDocument();
    expect(within(tabs).getByRole("button", { name: /^Programs\s*16$/ })).toBeInTheDocument();
    expect(screen.getByText(/80 courses and 16 programs in the catalog · showing the first 30/)).toBeInTheDocument();
  });

  it("still lists results from an API that sends no totals", async () => {
    vi.mocked(api.search).mockResolvedValue({ query: "", results: [result(1)] } as never);
    renderPage();
    expect(await screen.findByText("1 result")).toBeInTheDocument();
    expect(screen.queryByText(/The catalog has/)).not.toBeInTheDocument();
  });
});
