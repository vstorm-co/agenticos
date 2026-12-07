import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { toast } from "sonner";

import { PreConfirmationReview } from "./pre-confirmation-review";
import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import type { PreConfirmationItem, PreConfirmationList } from "@/lib/pre-confirmation-api";

/**
 * The review a first confirmation of the address leaves behind, against the
 * API it reads and writes. What it offers per item is what the server listed,
 * nothing more, and it is there only while a review is open.
 */
vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn() } };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const ROUTINE: PreConfirmationItem = {
  kind: "routine",
  id: "r-1",
  name: "Nightly export",
  organization_id: "o-1",
  organization_name: "Acme",
  parent_id: "a-1",
  created_at: "2026-11-01T00:00:00Z",
  is_active: false,
  actions: ["resume", "delete"],
};
const AGENT: PreConfirmationItem = {
  kind: "agent",
  id: "a-1",
  name: "Clerk",
  organization_id: "o-1",
  organization_name: "Acme",
  parent_id: null,
  created_at: "2026-11-01T00:00:00Z",
  is_active: null,
  actions: [],
};
const CONNECTION: PreConfirmationItem = {
  kind: "mcp_connection",
  id: "m-1",
  name: "Mailbox",
  organization_id: null,
  organization_name: null,
  parent_id: null,
  created_at: "2026-11-01T00:00:00Z",
  is_active: false,
  actions: ["delete"],
};

const OPEN: PreConfirmationList = {
  confirmed_at: "2026-11-30T10:00:00Z",
  items: [ROUTINE, AGENT, CONNECTION],
};

function serve(list: PreConfirmationList) {
  vi.mocked(apiClient.get).mockResolvedValue(list);
}

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return render(<PreConfirmationReview />, { wrapper });
}

const row = (name: string) => screen.getByText(name).closest("li") as HTMLElement;

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(apiClient.post).mockResolvedValue(null);
});

describe("the pre-confirmation review", () => {
  it("is not shown when there is nothing to review", async () => {
    serve({ confirmed_at: null, items: [] });
    const { container } = mount();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/users/me/pre-confirmation"));
    expect(container).toBeEmptyDOMElement();
  });

  it("names each item by kind, name and organization, offering only what it lists", async () => {
    serve(OPEN);
    mount();

    expect(await screen.findByText("Set up before you confirmed this address")).toBeVisible();
    const routine = row("Nightly export");
    expect(routine).toHaveTextContent("Routine");
    expect(routine).toHaveTextContent("Acme");
    expect(routine).toHaveTextContent("Paused");
    expect(within(routine).getByRole("button", { name: "Turn back on" })).toBeVisible();
    expect(within(routine).getByRole("button", { name: "Delete" })).toBeVisible();

    const agent = row("Clerk");
    expect(agent).toHaveTextContent("Agent");
    expect(within(agent).queryByRole("button")).toBeNull();

    const connection = row("Mailbox");
    expect(connection).toHaveTextContent("MCP connection");
    expect(within(connection).queryByRole("button", { name: "Turn back on" })).toBeNull();
    expect(within(connection).getByRole("button", { name: "Delete" })).toBeVisible();
  });

  it("turns an item back on and reads the list again", async () => {
    serve(OPEN);
    mount();
    await screen.findByText("Nightly export");
    await userEvent.click(
      within(row("Nightly export")).getByRole("button", { name: "Turn back on" }),
    );

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/users/me/pre-confirmation/routine/r-1/resume"),
    );
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(2));
    expect(toast.success).toHaveBeenCalledWith("Turned back on");
  });

  it("deletes an item only once the person confirms", async () => {
    serve(OPEN);
    mount();
    await screen.findByText("Mailbox");
    await userEvent.click(within(row("Mailbox")).getByRole("button", { name: "Delete" }));

    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("Delete Mailbox?");
    expect(apiClient.post).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(
        "/users/me/pre-confirmation/mcp_connection/m-1/delete",
      ),
    );
    expect(toast.success).toHaveBeenCalledWith("Deleted");
  });

  it("points to the routine when its sources must be reviewed before it runs again", async () => {
    serve(OPEN);
    vi.mocked(apiClient.post).mockRejectedValueOnce(
      new ApiError(403, "Review this routine's sources before running it again", {
        error: {
          code: "ROUTINE_SOURCES_REVIEW_REQUIRED",
          message: "Review this routine's sources before running it again",
        },
      }),
    );
    mount();
    await screen.findByText("Nightly export");
    await userEvent.click(
      within(row("Nightly export")).getByRole("button", { name: "Turn back on" }),
    );

    const alert = await within(row("Nightly export")).findByRole("alert");
    expect(alert).toHaveTextContent("Review this routine's sources before it can run again.");
    expect(within(alert).getByRole("link", { name: "Open the routine" })).toHaveAttribute(
      "href",
      "/routines?routine=r-1",
    );
    expect(toast.error).not.toHaveBeenCalled();
  });

  it("reports any other refusal as a toast", async () => {
    serve(OPEN);
    vi.mocked(apiClient.post).mockRejectedValueOnce(
      new ApiError(404, "Not found", { error: { code: "NOT_FOUND", message: "Not found" } }),
    );
    mount();
    await screen.findByText("Nightly export");
    await userEvent.click(
      within(row("Nightly export")).getByRole("button", { name: "Turn back on" }),
    );

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Not found"));
    expect(within(row("Nightly export")).queryByRole("alert")).toBeNull();
  });

  it("closes the review with Done, and says so when the close is refused", async () => {
    serve({ ...OPEN, items: [] });
    mount();
    expect(await screen.findByText("Nothing left to review.")).toBeVisible();

    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/users/me/pre-confirmation/dismiss"),
    );

    vi.mocked(apiClient.post).mockRejectedValueOnce(
      new ApiError(500, "Server error", { error: { code: "INTERNAL", message: "Server error" } }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Server error"));
  });
});
