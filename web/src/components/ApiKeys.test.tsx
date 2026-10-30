import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import type { ApiKeyOut } from "../api/types";
import { ApiKeys, keyStatus } from "./ApiKeys";

vi.mock("../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/client")>();
  return { ...actual, api: { ...actual.api, apiKeys: vi.fn(), createApiKey: vi.fn(), revokeApiKey: vi.fn() } };
});

const inDays = (d: number) => new Date(Date.now() + d * 86_400_000).toISOString();
const key = (over: Partial<ApiKeyOut> = {}): ApiKeyOut => ({
  api_key_id: 1, user_id: 1, owner_email: "ada@example.edu", name: "nightly export", prefix: "eik_AbCd2345",
  scope: "read", created_at: inDays(-1), expires_at: inDays(89), last_used_at: null, last_used_ip: null,
  revoked_at: null, revoked_reason: null, is_active: true, ...over,
});

function renderKeys(isAdmin = false) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><ApiKeys isAdmin={isAdmin} /></QueryClientProvider>);
}

beforeEach(() => {
  vi.mocked(api.apiKeys).mockReset();
  vi.mocked(api.createApiKey).mockReset();
  vi.mocked(api.revokeApiKey).mockReset();
});

describe("keyStatus", () => {
  it("describes active, soon-expiring, expired and revoked keys", () => {
    expect(keyStatus(key())).toBe("Active");
    expect(keyStatus(key({ expires_at: inDays(3) }))).toBe("Expires in 3 days");
    expect(keyStatus(key({ is_active: false, expires_at: inDays(-1) }))).toBe("Expired");
    expect(keyStatus(key({ is_active: false, revoked_at: inDays(-1) }))).toBe("Revoked");
  });
});

describe("ApiKeys", () => {
  it("lists keys by prefix only, never the secret", async () => {
    vi.mocked(api.apiKeys).mockResolvedValue([key()]);
    renderKeys();
    const row = (await screen.findByText("nightly export")).closest("tr")!;
    expect(within(row).getByText("eik_AbCd2345_…")).toBeInTheDocument();
    expect(within(row).getByText("never")).toBeInTheDocument();
  });

  it("shows a new key once, with the chosen name, scope and expiry sent to the API", async () => {
    vi.mocked(api.apiKeys).mockResolvedValue([]);
    const secret = "eik_AbCd2345_" + "x".repeat(43);
    vi.mocked(api.createApiKey).mockResolvedValue({ key: secret, api_key: key({ scope: "write" }) });
    renderKeys();
    await screen.findByText("No API keys yet.");

    const create = screen.getByRole("button", { name: "Create key" });
    expect(create).toBeDisabled();                                  // a name is required
    await userEvent.type(screen.getByLabelText("Name"), "nightly export");
    await userEvent.selectOptions(screen.getByLabelText("Scope"), "write");
    await userEvent.selectOptions(screen.getByLabelText("Expires after"), "30");
    await userEvent.click(create);

    expect(api.createApiKey).toHaveBeenCalledWith({ name: "nightly export", scope: "write", expires_in_days: 30 });
    expect(await screen.findByLabelText("New API key")).toHaveValue(secret);
    expect(screen.getByRole("status")).toHaveTextContent("it is not shown again");
    expect(screen.getByLabelText("Name")).toHaveValue("");          // the form resets for the next key
  });

  it("revokes a key and offers no revoke for inactive ones", async () => {
    vi.mocked(api.apiKeys).mockResolvedValue([key(), key({ api_key_id: 2, name: "old", is_active: false,
      revoked_at: inDays(-2) })]);
    vi.mocked(api.revokeApiKey).mockResolvedValue(key({ is_active: false, revoked_at: inDays(0) }));
    renderKeys();
    await screen.findByText("old");
    expect(screen.queryByRole("button", { name: "Revoke old" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Revoke nightly export" }));
    await waitFor(() => expect(api.revokeApiKey).toHaveBeenCalledWith(1));
  });

  it("lets admins switch to everyone's keys", async () => {
    vi.mocked(api.apiKeys).mockResolvedValue([key()]);
    renderKeys(true);
    await screen.findByText("nightly export");
    await userEvent.click(screen.getByLabelText("All users' keys"));
    await waitFor(() => expect(api.apiKeys).toHaveBeenLastCalledWith(true));
    expect(await screen.findByRole("columnheader", { name: "Owner" })).toBeInTheDocument();
  });

  it("hides the all-users switch from analysts", async () => {
    vi.mocked(api.apiKeys).mockResolvedValue([]);
    renderKeys(false);
    await screen.findByText("No API keys yet.");
    expect(screen.queryByLabelText("All users' keys")).not.toBeInTheDocument();
  });
});
