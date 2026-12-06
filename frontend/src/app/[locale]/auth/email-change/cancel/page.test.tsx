import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import EmailChangeCancelPage from "./page";
import { apiClient, ApiError } from "@/lib/api-client";

let params = new URLSearchParams();

vi.mock("next/navigation", () => ({ useSearchParams: () => params }));
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  apiClient: { post: vi.fn() },
}));

beforeEach(() => {
  vi.clearAllMocks();
  params = new URLSearchParams({ token: "a-cancel-token" });
});

describe("cancelling an email change from the old address", () => {
  it("asks before cancelling, so a mail scanner opening the link cancels nothing", () => {
    render(<EmailChangeCancelPage />);

    expect(screen.getByText("Cancel the email address change?")).toBeInTheDocument();
    expect(apiClient.post).not.toHaveBeenCalled();
  });

  it("cancels it without signing in, once asked", async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce({ success: true });

    render(<EmailChangeCancelPage />);
    await userEvent.click(screen.getByRole("button", { name: "Cancel the change" }));

    expect(await screen.findByText("Change cancelled")).toBeInTheDocument();
    expect(apiClient.post).toHaveBeenCalledWith("/auth/email-change/cancel", {
      token: "a-cancel-token",
    });
  });

  it("says why a link was refused", async () => {
    vi.mocked(apiClient.post).mockRejectedValueOnce(
      new ApiError(401, "This link is invalid or has expired"),
    );

    render(<EmailChangeCancelPage />);
    await userEvent.click(screen.getByRole("button", { name: "Cancel the change" }));

    expect(await screen.findByText("Couldn't cancel the change")).toBeInTheDocument();
    expect(screen.getByText("This link is invalid or has expired")).toBeInTheDocument();
  });

  it("says a link that is not one is invalid", async () => {
    vi.mocked(apiClient.post).mockRejectedValueOnce(new Error("offline"));

    render(<EmailChangeCancelPage />);
    await userEvent.click(screen.getByRole("button", { name: "Cancel the change" }));

    expect(
      await screen.findByText("This link is invalid, has expired, or has already been used."),
    ).toBeInTheDocument();
  });

  it("says a malformed link is invalid instead of naming the validation error", async () => {
    vi.mocked(apiClient.post).mockRejectedValueOnce(
      new ApiError(422, "Backend API error: 422 Unprocessable Content"),
    );

    render(<EmailChangeCancelPage />);
    await userEvent.click(screen.getByRole("button", { name: "Cancel the change" }));

    expect(
      await screen.findByText("This link is invalid, has expired, or has already been used."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/422/)).not.toBeInTheDocument();
  });

  it("refuses a link without a token before asking anything", () => {
    params = new URLSearchParams();

    render(<EmailChangeCancelPage />);

    expect(screen.getByText("No token in this link.")).toBeInTheDocument();
    expect(apiClient.post).not.toHaveBeenCalled();
  });
});
