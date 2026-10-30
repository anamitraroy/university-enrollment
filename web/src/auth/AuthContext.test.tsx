import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "../api/client";
import { me } from "../test/fixtures";
import { renderWithAuth } from "../test/render";
import { generatePassword, useAuth } from "./AuthContext";

vi.mock("../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/client")>();
  return { ...actual, api: { ...actual.api, me: vi.fn(), login: vi.fn(), logout: vi.fn() } };
});

function Probe() {
  const auth = useAuth();
  return (
    <div>
      <span data-testid="status">{auth.status}</span>
      <span data-testid="who">{auth.user?.email ?? "nobody"}</span>
      <button type="button" onClick={() => void auth.signOut()}>Sign out</button>
    </div>
  );
}

const status = () => screen.getByTestId("status");

beforeEach(() => {
  vi.mocked(api.me).mockReset();
  vi.mocked(api.login).mockReset();
  vi.mocked(api.logout).mockReset();
});

describe("AuthProvider", () => {
  it("treats 401 from /auth/me as signed out, not as an error", async () => {
    vi.mocked(api.me).mockRejectedValue(new ApiError(401, "Sign in required", null, "unauthenticated"));
    renderWithAuth(<Probe />);
    await waitFor(() => expect(status()).toHaveTextContent("signed_out"));
  });

  it("reports other failures of /auth/me as an error", async () => {
    vi.mocked(api.me).mockRejectedValue(new ApiError(500, "boom", "req-1"));
    renderWithAuth(<Probe />);
    await waitFor(() => expect(status()).toHaveTextContent("error"));
  });

  it("signing out returns to the signed-out state straight away", async () => {
    // Regression test: signOut used queryClient.clear(), which left the signed-in layout on screen.
    vi.mocked(api.me).mockResolvedValue(me());
    vi.mocked(api.logout).mockResolvedValue(undefined);
    renderWithAuth(<Probe />);
    await waitFor(() => expect(status()).toHaveTextContent("signed_in"));
    expect(screen.getByTestId("who")).toHaveTextContent("admin@example.edu");

    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(status()).toHaveTextContent("signed_out"));
    expect(api.logout).toHaveBeenCalledTimes(1);
  });

  it("signs out locally even when the logout request fails", async () => {
    vi.mocked(api.me).mockResolvedValue(me());
    vi.mocked(api.logout).mockRejectedValue(new ApiError(0, "Cannot reach the server.", null));
    renderWithAuth(<Probe />);
    await waitFor(() => expect(status()).toHaveTextContent("signed_in"));
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(status()).toHaveTextContent("signed_out"));
  });

  it("drops to signed out when any request finds the session expired", async () => {
    vi.mocked(api.me).mockResolvedValue(me());
    renderWithAuth(<Probe />);
    await waitFor(() => expect(status()).toHaveTextContent("signed_in"));

    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValue(new Response(
      JSON.stringify({ error: { code: "unauthenticated", message: "Session expired" } }), { status: 401 })));
    await act(async () => {
      await api.terms().catch(() => undefined);   // the real request function, not a mock
    });
    await waitFor(() => expect(status()).toHaveTextContent("signed_out"));
  });
});

describe("generatePassword", () => {
  it("makes four groups of four unambiguous characters", () => {
    const pw = generatePassword();
    expect(pw).toMatch(/^[a-hjkmnp-z2-9]{4}(-[a-hjkmnp-z2-9]{4}){3}$/);
    expect(generatePassword()).not.toBe(pw);
  });
});
