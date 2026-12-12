import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { CustomStatusDialog } from "./custom-status-dialog";
import { ApiError } from "@/lib/api-client";
import { useOrgStore } from "@/stores";
import { useAuthStore } from "@/stores/auth-store";
import type { User } from "@/types";

const http = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(), delete: vi.fn() }));
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  apiClient: http,
}));

const ME: User = { id: "me", email: "me@example.com", is_active: true, created_at: "2026-01-01" };
const NOW = new Date(2026, 11, 9, 10, 15);

function draw(onOpenChange = vi.fn()) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <CustomStatusDialog userId="me" open onOpenChange={onOpenChange} />
    </QueryClientProvider>,
  );
  return onOpenChange;
}

/** Types a local date and time the way the browser's own picker would set it. */
function until(value: string) {
  fireEvent.change(screen.getByLabelText("Until"), { target: { value } });
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
  useOrgStore.setState({ activeOrgId: "org-1" });
  useAuthStore.setState({ sessionOwnerId: "me", user: ME });
  http.get.mockResolvedValue({ items: [{ user_id: "me", state: "available" }] });
  http.put.mockImplementation(async (_path: string, body: Record<string, unknown>) => ({
    user_id: "me",
    ...body,
  }));
});

afterEach(() => vi.useRealTimers());

describe("CustomStatusDialog", () => {
  it("starts on an hour of focus", () => {
    draw();

    expect(screen.getByRole("radio", { name: "Focus" })).toBeChecked();
    expect(screen.getByLabelText("Until")).toHaveValue("2026-12-09T11:15");
  });

  it("says in one line what each state means", async () => {
    draw();
    expect(
      screen.getByText("Mention notifications reach your devices without a sound."),
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole("radio", { name: "Away" }));

    expect(
      screen.getByText("Colleagues see that you are out and when you are back."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/without a sound/)).not.toBeInTheDocument();
  });

  it("sets the chosen state, end and line of text, then closes", async () => {
    const onOpenChange = draw();
    await userEvent.click(screen.getByRole("radio", { name: "Away" }));
    until("2026-12-12T09:00");
    await userEvent.type(screen.getByLabelText("What you are doing (optional)"), "Conference");

    await userEvent.click(screen.getByRole("button", { name: "Set status" }));

    await waitFor(() =>
      expect(http.put).toHaveBeenCalledWith("/me/status", {
        state: "away",
        until: new Date(2026, 11, 12, 9, 0).toISOString(),
        text: "Conference",
      }),
    );
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("sends no text when the line is left blank", async () => {
    draw();

    await userEvent.click(screen.getByRole("button", { name: "Set status" }));

    await waitFor(() =>
      expect(http.put).toHaveBeenCalledWith("/me/status", expect.objectContaining({ text: null })),
    );
  });

  it("refuses focus longer than a day before asking the server", async () => {
    draw();
    until("2026-12-10T12:00");

    await userEvent.click(screen.getByRole("button", { name: "Set status" }));

    expect(screen.getByText("Focus lasts at most 24 hours.")).toBeInTheDocument();
    expect(screen.getByLabelText("Until")).toHaveAttribute("aria-invalid", "true");
    expect(http.put).not.toHaveBeenCalled();
  });

  it("refuses an end in the past", async () => {
    draw();
    until("2026-12-09T09:00");

    await userEvent.click(screen.getByRole("button", { name: "Set status" }));

    expect(screen.getByText("Choose a time that has not passed yet.")).toBeInTheDocument();
    expect(http.put).not.toHaveBeenCalled();
  });

  it("refuses an empty end", async () => {
    draw();
    until("");

    await userEvent.click(screen.getByRole("button", { name: "Set status" }));

    expect(screen.getByText("Choose a date and a time.")).toBeInTheDocument();
    expect(http.put).not.toHaveBeenCalled();
  });

  it("accepts away past a day, which focus would not", async () => {
    draw();
    await userEvent.click(screen.getByRole("radio", { name: "Away" }));
    until("2026-12-11T10:00");

    await userEvent.click(screen.getByRole("button", { name: "Set status" }));

    await waitFor(() => expect(http.put).toHaveBeenCalled());
    expect(screen.queryByText("Away lasts at most 30 days.")).not.toBeInTheDocument();
  });

  it("refuses away past thirty days", async () => {
    draw();
    await userEvent.click(screen.getByRole("radio", { name: "Away" }));
    until("2027-01-09T10:15");

    await userEvent.click(screen.getByRole("button", { name: "Set status" }));

    expect(screen.getByText("Away lasts at most 30 days.")).toBeInTheDocument();
    expect(http.put).not.toHaveBeenCalled();
  });

  it("says why the status was not set when the refusal names no field", async () => {
    const onOpenChange = draw();
    http.put.mockRejectedValue(new ApiError(503, "The service is unavailable"));

    await userEvent.click(screen.getByRole("button", { name: "Set status" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("The service is unavailable");
    expect(onOpenChange).not.toHaveBeenCalledWith(false);
  });

  it("shows the server's refusal on the end it names", async () => {
    const onOpenChange = draw();
    http.put.mockRejectedValue(
      new ApiError(422, "Invalid request", {
        error: {
          code: "VALIDATION_ERROR",
          message: "Invalid request",
          details: { fields: [{ field: "until", message: "Away lasts at most 30 days" }] },
        },
      }),
    );

    await userEvent.click(screen.getByRole("button", { name: "Set status" }));

    expect(await screen.findByText("Away lasts at most 30 days")).toBeInTheDocument();
    expect(onOpenChange).not.toHaveBeenCalledWith(false);
  });

  it("keeps the line of text to what the server stores", () => {
    draw();

    expect(screen.getByLabelText("What you are doing (optional)")).toHaveAttribute(
      "maxLength",
      "100",
    );
  });
});
