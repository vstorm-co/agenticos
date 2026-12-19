import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ConversationBoard } from "./conversation-board";
import { mayChangeStatus } from "@/hooks/use-conversation-board";
import { apiClient, ApiError } from "@/lib/api-client";
import { useAuthStore } from "@/stores/auth-store";
import type { Conversation, User, WorkStatus } from "@/types";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), patch: vi.fn() } };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
const layout = vi.hoisted(() => ({ phone: false }));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => layout.phone }));

const ME = "u-me";

function chat(
  id: string,
  status: WorkStatus | null,
  extra: Partial<Conversation> = {},
): Conversation {
  return {
    id,
    user_id: ME,
    title: `Chat ${id}`,
    created_at: "2026-12-01T10:00:00Z",
    updated_at: null,
    is_archived: false,
    work_status: status,
    ...extra,
  };
}

/** What the server holds: own chats and those shared with the reader, by status. */
let own: Conversation[] = [];
let shared: Conversation[] = [];

function columnOf(url: string): string {
  return new URL(url, "http://x").searchParams.get("work_status") ?? "";
}

function serve() {
  vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
    const column = columnOf(url);
    const source = url.startsWith("/conversations/shared-with-me") ? shared : own;
    const items = source.filter((item) => (item.work_status ?? "none") === column);
    return { items, total: items.length };
  });
}

function renderBoard(children: ReactNode = <ConversationBoard />) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{children}</QueryClientProvider>);
}

function lane(name: string) {
  return screen.getByRole("region", { name });
}

beforeEach(() => {
  vi.clearAllMocks();
  layout.phone = false;
  useAuthStore.setState({ user: { id: ME } as User });
  own = [];
  shared = [];
  serve();
});

afterEach(() => {
  useAuthStore.setState({ user: null });
});

describe("ConversationBoard", () => {
  it("shows each status as a column, with own and shared chats once each, newest first", async () => {
    own = [
      chat("a", "todo", { updated_at: "2026-12-02T10:00:00Z" }),
      chat("both", "todo", { updated_at: "2026-12-01T09:00:00Z" }),
      chat("c", "done"),
    ];
    shared = [
      chat("b", "todo", {
        user_id: "u-olga",
        share_permission: "edit",
        updated_at: "2026-12-03T10:00:00Z",
      }),
      chat("both", "todo", { share_permission: "view" }),
    ];
    renderBoard();

    const todo = lane("To do");
    await waitFor(() =>
      expect(
        within(todo)
          .getAllByRole("link")
          .map((link) => link.textContent),
      ).toHaveLength(3),
    );
    expect(
      within(todo)
        .getAllByRole("link")
        .map((link) => link.getAttribute("aria-label")),
    ).toEqual(["Open Chat b", "Open Chat a", "Open Chat both"]);
    expect(within(todo).getByRole("heading")).toHaveTextContent("4");
    expect(within(lane("Done")).getByRole("link", { name: "Open Chat c" })).toHaveAttribute(
      "href",
      "/chat?id=c",
    );
    expect(within(lane("In progress")).getByText("No chats")).toBeInTheDocument();
  });

  it("orders the lanes as work goes, the chats with no status last", () => {
    renderBoard();
    expect(
      screen.getAllByRole("region").map((region) => region.getAttribute("aria-label")),
    ).toEqual(["To do", "In progress", "Done", "No status"]);
  });

  it("shows one lane at a time under tabs on a phone", async () => {
    layout.phone = true;
    own = [chat("a", "todo"), chat("c", "done")];
    renderBoard();
    expect(screen.getAllByRole("region")).toHaveLength(1);
    expect(await within(lane("To do")).findByRole("link", { name: "Open Chat a" })).toBeVisible();
    // The tabs carry the counts the lane headings carry at a desk.
    await waitFor(() =>
      expect(screen.getByRole("tab", { name: /Done/ })).toHaveTextContent("Done1"),
    );
    expect(screen.getByRole("tab", { name: /In progress/ })).toHaveTextContent("In progress0");
    await userEvent.click(screen.getByRole("tab", { name: /Done/ }));
    expect(screen.queryByRole("region", { name: "To do" })).not.toBeInTheDocument();
    expect(await within(lane("Done")).findByRole("link", { name: "Open Chat c" })).toBeVisible();
  });

  it("moves a card from its menu, at once, and asks the server to keep it", async () => {
    own = [chat("a", null)];
    vi.mocked(apiClient.patch).mockImplementation(async () => {
      own = [chat("a", "in_progress")];
      return own[0];
    });
    const user = userEvent.setup();
    renderBoard();

    await user.click(await screen.findByRole("button", { name: "Move Chat a" }));
    await user.click(screen.getByRole("menuitem", { name: "In progress" }));

    expect(apiClient.patch).toHaveBeenCalledExactlyOnceWith("/conversations/a", {
      work_status: "in_progress",
    });
    expect(
      await within(lane("In progress")).findByRole("link", { name: "Open Chat a" }),
    ).toBeInTheDocument();
    expect(within(lane("No status")).queryByRole("link")).not.toBeInTheDocument();
  });

  it("puts the card back with the server's reason when the move is refused", async () => {
    own = [chat("a", "todo")];
    vi.mocked(apiClient.patch).mockRejectedValue(new ApiError(404, "Conversation not found"));
    const user = userEvent.setup();
    renderBoard();

    await user.click(await screen.findByRole("button", { name: "Move Chat a" }));
    await user.click(screen.getByRole("menuitem", { name: "Done" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Conversation not found"));
    expect(within(lane("To do")).getByRole("link", { name: "Open Chat a" })).toBeInTheDocument();
    expect(within(lane("Done")).queryByRole("link")).not.toBeInTheDocument();
  });

  it("moves a card while a column it is not going to could not be read", async () => {
    own = [chat("a", null)];
    serve();
    const read = vi.mocked(apiClient.get).getMockImplementation()!;
    vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
      if (columnOf(url) === "done") throw new ApiError(500, "Database unavailable");
      return read(url);
    });
    vi.mocked(apiClient.patch).mockImplementation(async () => {
      own = [chat("a", "todo")];
      return own[0];
    });
    const user = userEvent.setup();
    renderBoard();
    expect(await within(lane("Done")).findByRole("alert")).toHaveTextContent(
      "Database unavailable",
    );

    await user.click(await screen.findByRole("button", { name: "Move Chat a" }));
    await user.click(screen.getByRole("menuitem", { name: "To do" }));

    expect(
      await within(lane("To do")).findByRole("link", { name: "Open Chat a" }),
    ).toBeInTheDocument();
    expect(within(lane("Done")).getByRole("alert")).toBeInTheDocument();
  });

  it("lets a chat shared to view be opened and not moved", async () => {
    shared = [chat("v", "todo", { user_id: "u-olga", share_permission: "view" })];
    renderBoard();

    const card = await within(lane("To do")).findByRole("link", { name: "Open Chat v" });
    expect(card.closest("[data-board-card]")).toHaveAttribute("draggable", "false");
    expect(screen.queryByRole("button", { name: "Move Chat v" })).not.toBeInTheDocument();
  });

  it("offers a retry when a column cannot be read", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(new ApiError(500, "Database unavailable"));
    renderBoard();

    const done = lane("Done");
    expect(await within(done).findByRole("alert")).toHaveTextContent("Database unavailable");
    serve();
    await userEvent.setup().click(within(done).getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(within(done).queryByRole("alert")).not.toBeInTheDocument());
  });
});

describe("mayChangeStatus", () => {
  it("allows the owner and an editor, and nobody who may only read", () => {
    expect(mayChangeStatus(chat("a", null), ME)).toBe(true);
    expect(mayChangeStatus(chat("a", null, { user_id: "x", share_permission: "edit" }), ME)).toBe(
      true,
    );
    expect(mayChangeStatus(chat("a", null, { user_id: "x", share_permission: "view" }), ME)).toBe(
      false,
    );
    expect(mayChangeStatus(chat("a", null), undefined)).toBe(false);
  });
});
