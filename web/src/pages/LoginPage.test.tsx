import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { me } from "../test/fixtures";
import { renderWithAuth } from "../test/render";
import { LoginPage } from "./LoginPage";

vi.mock("../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/client")>();
  return { ...actual, api: { ...actual.api, me: vi.fn(), login: vi.fn() } };
});

function Status() {
  return <output data-testid="status">{useAuth().status}</output>;
}

async function fillIn(email: string, password: string) {
  await userEvent.type(screen.getByLabelText("Email"), email);
  await userEvent.type(screen.getByLabelText("Password"), password);
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
}

beforeEach(() => {
  vi.mocked(api.me).mockReset().mockRejectedValue(new ApiError(401, "Sign in required", null, "unauthenticated"));
  vi.mocked(api.login).mockReset();
});

describe("LoginPage", () => {
  it("keeps the button disabled until both fields are filled", async () => {
    renderWithAuth(<LoginPage />);
    const button = screen.getByRole("button", { name: "Sign in" });
    expect(button).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Email"), "ada@example.edu");
    expect(button).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Password"), "x");
    expect(button).toBeEnabled();
  });

  it("shows the API's message and clears the password after a failed sign-in", async () => {
    vi.mocked(api.login).mockRejectedValue(
      new ApiError(401, "Email or password is incorrect, or the account is locked.", "req-1", "invalid_credentials"));
    renderWithAuth(<LoginPage />);
    await fillIn("ada@example.edu", "wrong-password");
    expect(await screen.findByRole("alert")).toHaveTextContent("Email or password is incorrect");
    expect(screen.getByLabelText("Password")).toHaveValue("");
    expect(screen.getByLabelText("Email")).toHaveValue("ada@example.edu");
  });

  it("explains rate limiting in plain words", async () => {
    vi.mocked(api.login).mockRejectedValue(new ApiError(429, "Too Many Requests", null));
    renderWithAuth(<LoginPage />);
    await fillIn("ada@example.edu", "pw");
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many sign-in attempts. Wait a minute");
  });

  it("signs the user in on success", async () => {
    vi.mocked(api.login).mockResolvedValue(me());
    renderWithAuth(<><LoginPage /><Status /></>);
    await fillIn("admin@example.edu", "correct horse battery");
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("signed_in"));
    expect(api.login).toHaveBeenCalledWith("admin@example.edu", "correct horse battery");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
