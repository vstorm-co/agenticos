import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ForgotPasswordForm } from "./forgot-password-form";
import { apiClient, ApiError } from "@/lib/api-client";

vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  apiClient: { post: vi.fn() },
}));

const searchParams = vi.hoisted(() => ({ value: new URLSearchParams() }));
vi.mock("next/navigation", () => ({ useSearchParams: () => searchParams.value }));

const LANDING = "/invitations/pending?flow=0123456789abcdef0123456789abcdef";

beforeEach(() => {
  vi.clearAllMocks();
  searchParams.value = new URLSearchParams();
});

async function submit() {
  render(<ForgotPasswordForm />);
  await userEvent.type(screen.getByLabelText("Email"), "person@example.invalid");
  await userEvent.click(screen.getByRole("button", { name: "Send reset link" }));
}

describe("password reset delivery feedback", () => {
  it.each([
    new TypeError("Failed to fetch"),
    new ApiError(429, "Too many requests"),
    new ApiError(503, "Unavailable"),
  ])("keeps the form retryable instead of claiming delivery after %s", async (error) => {
    vi.mocked(apiClient.post).mockRejectedValue(error);
    await submit();
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(screen.getByRole("button", { name: "Send reset link" })).toBeEnabled();
    expect(screen.getByLabelText("Email")).toHaveValue("person@example.invalid");
  });

  it.each([undefined, new ApiError(404, "Not found")])(
    "keeps account existence private for %s",
    async (error) => {
      if (error) vi.mocked(apiClient.post).mockRejectedValue(error);
      else vi.mocked(apiClient.post).mockResolvedValue({});
      await submit();
      expect(await screen.findByText("Check your inbox")).toBeVisible();
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    },
  );
});

describe("where the reset leads back to", () => {
  it("asks for a link that returns to the invitation the visitor was signing in for", async () => {
    // An invitee who forgot their password used to reach the console with no
    // invitation left: the reset link knew nothing of where they were going (#3730).
    searchParams.value = new URLSearchParams({ returnTo: LANDING });
    vi.mocked(apiClient.post).mockResolvedValue({});

    await submit();

    expect(apiClient.post).toHaveBeenCalledWith("/auth/password-reset/request", {
      email: "person@example.invalid",
      return_to: LANDING,
    });
    expect(await screen.findByRole("link", { name: "Back to sign in" })).toHaveAttribute(
      "href",
      `/login?returnTo=${encodeURIComponent(LANDING)}`,
    );
  });

  it("sends no destination a fresh session would not honour", async () => {
    // The backend refuses one anyway; sending it would fail the whole request.
    searchParams.value = new URLSearchParams({ returnTo: "https://evil.example/agents" });
    vi.mocked(apiClient.post).mockResolvedValue({});

    await submit();

    expect(apiClient.post).toHaveBeenCalledWith("/auth/password-reset/request", {
      email: "person@example.invalid",
    });
  });

  it("links back to a plain sign-in when there is nowhere to return to", () => {
    render(<ForgotPasswordForm />);

    expect(screen.getByRole("link", { name: "Back to sign in" })).toHaveAttribute("href", "/login");
  });
});
