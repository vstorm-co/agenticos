import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ConversationBoard } from "./conversation-board";
import { mayChangeStatus } from "@/hooks/use-conversation-board";
import { apiClient, ApiError } from "@/lib/api-client";
import type { PresenceRun } from "@/lib/agent-presence-api";
import { useAuthStore } from "@/stores/auth-store";
import type { Conversation, User, WorkStatus } from "@/types";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), patch: vi.fn() } };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
const presence = vi.hoisted(() => ({ runs: [] as Partial<PresenceRun>[] }));
vi.mock("@/hooks/use-agent-presence", () => ({
  useAgentPresence: () => ({ data: { items: [{ runs: presence.runs }] } }),
}));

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
  presence.runs = [];
  useAuthStore.setState({ user: { id: ME } as User });
  own = [];
  shared = [];
  serve();
});

afterEach(() => {
  useAuthStore.setState({ user: null });
});

const open = (group: string) =>
  within(lane(group))
    .getAllByRole("link", { name: /^Open/ })
    .map((link) => link.getAttribute("aria-label"));

describe("ConversationBoard", () => {
  it("keeps every chat in its status, what needs somebody first and said on its card", async () => {
    own = [
      chat("quiet", "todo", { updated_at: "2026-12-05T10:00:00Z" }),
      chat("answered", "todo", { unread: true }),
      chat("works", "todo"),
      chat("resumed", "todo", { running_since: "2026-12-01T10:00:00Z" }),
      chat("asks", "todo"),
      chat("wonders", "in_progress"),
      chat("finished", "done"),
    ];
    presence.runs = [
      { conversation_id: null, state: "working" },
      { conversation_id: "finished", state: "resting" as PresenceRun["state"] },
      { conversation_id: "works", state: "working", approvals: [], questions: [] },
      {
        conversation_id: "asks",
        state: "waiting",
        waiting_for: "approval",
        questions: [],
        approvals: [{ tool_name: "agenticos_invite_member" }] as PresenceRun["approvals"],
      },
      {
        conversation_id: "wonders",
        state: "waiting",
        waiting_for: "answer",
        approvals: [],
        questions: [{ questions: [{ question: "Which quarter?" }] }] as PresenceRun["questions"],
      },
    ];
    renderBoard();

    await screen.findByRole("link", { name: "Open Chat asks" });
    expect(
      screen.getAllByRole("region").map((region) => region.getAttribute("aria-label")),
    ).toEqual(["No status", "To do", "In progress", "Done"]);
    expect(open("To do")).toEqual([
      "Open Chat asks",
      "Open Chat works",
      "Open Chat resumed",
      "Open Chat answered",
      "Open Chat quiet",
    ]);
    const cards = within(lane("To do")).getAllByRole("listitem");
    // What it asks for in the approval card's own words, not the tool's name.
    expect(cards[0]).toHaveTextContent("Invite this person to the organization?");
    expect(within(cards[0]!).getByText("Review")).toHaveAttribute("href", "/chat?id=asks");
    expect(cards[1]).toHaveTextContent("Agent at work");
    expect(cards[3]).toHaveTextContent("To read");
    expect(lane("In progress")).toHaveTextContent("Which quarter?");
    expect(within(lane("In progress")).getByText("Answer")).toBeInTheDocument();
  });

  it("shows own and shared chats once each, newest first", async () => {
    own = [
      chat("a", "todo", { updated_at: "2026-12-02T10:00:00Z" }),
      chat("both", "todo", { updated_at: "2026-12-01T09:00:00Z" }),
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
    await screen.findByRole("link", { name: "Open Chat a" });
    expect(open("To do")).toEqual(["Open Chat b", "Open Chat a", "Open Chat both"]);
  });

  it("says a lane is empty and still takes a card there", async () => {
    renderBoard();
    await waitFor(() => expect(screen.getAllByText("No chats")).toHaveLength(4));
    for (const region of screen.getAllByRole("region"))
      expect(region).toHaveAttribute("data-kanban-accepts", "true");
  });

  it("opens a long lane with its first cards and counts the ones it did not read", async () => {
    own = Array.from({ length: 21 }, (_, index) => chat(`n${index}`, "done"));
    const read = vi.mocked(apiClient.get).getMockImplementation()!;
    vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
      const page = (await read(url)) as { items: Conversation[]; total: number };
      return page.items.length ? { ...page, total: 140 } : page;
    });
    renderBoard();
    await screen.findByRole("link", { name: "Open Chat n0" });
    expect(open("Done")).toHaveLength(20);
    expect(lane("Done")).toHaveTextContent("140");
    await userEvent.click(within(lane("Done")).getByRole("button", { name: "Show more" }));
    expect(open("Done")).toHaveLength(21);
    expect(lane("Done")).toHaveTextContent("The newest 21 of 140");
  });

  describe("dragging", () => {
    const over = vi.fn<(x: number, y: number) => Element | null>();
    beforeEach(() => {
      document.elementFromPoint = over;
    });
    afterEach(() => {
      Reflect.deleteProperty(document, "elementFromPoint");
    });

    function drag(name: string, target: string) {
      const card = screen.getByRole("link", { name });
      over.mockReturnValue(lane(target));
      fireEvent.pointerDown(card, { pointerId: 1, button: 0, clientX: 10, clientY: 10 });
      fireEvent.pointerMove(card, { pointerId: 1, clientX: 90, clientY: 30 });
      return card;
    }

    it("moves a chat to the lane its card is dropped in", async () => {
      own = [chat("a", "todo")];
      vi.mocked(apiClient.patch).mockImplementation(async () => {
        own = [chat("a", "done")];
        return own[0];
      });
      renderBoard();
      await screen.findByRole("link", { name: "Open Chat a" });

      const card = drag("Open Chat a", "Done");
      expect(document.querySelector("[data-kanban-drag-preview]")).toHaveTextContent("Chat a");
      expect(lane("Done")).toHaveAttribute("data-drag-over", "true");
      fireEvent.pointerUp(card, { pointerId: 1, clientX: 90, clientY: 30 });

      await waitFor(() => expect(open("Done")).toEqual(["Open Chat a"]));
      expect(apiClient.patch).toHaveBeenCalledExactlyOnceWith("/conversations/a", {
        work_status: "done",
      });
      expect(document.querySelector("[data-kanban-drag-preview]")).toBeNull();
    });

    it("clears the status in the lane without one, and leaves a card dropped where it was", async () => {
      own = [chat("a", "todo"), chat("b", null)];
      vi.mocked(apiClient.patch).mockResolvedValue(chat("a", null));
      renderBoard();
      await screen.findByRole("link", { name: "Open Chat a" });

      fireEvent.pointerUp(drag("Open Chat b", "No status"), { pointerId: 1 });
      expect(apiClient.patch).not.toHaveBeenCalled();
      fireEvent.pointerUp(drag("Open Chat a", "No status"), { pointerId: 1 });
      await waitFor(() =>
        expect(apiClient.patch).toHaveBeenCalledExactlyOnceWith("/conversations/a", {
          work_status: null,
        }),
      );
    });

    it("does not lift a chat its reader may not change", async () => {
      shared = [chat("v", "todo", { user_id: "u-olga", share_permission: "view" })];
      renderBoard();
      await screen.findByRole("link", { name: "Open Chat v" });
      fireEvent.pointerUp(drag("Open Chat v", "Done"), { pointerId: 1 });
      expect(document.querySelector("[data-kanban-drag-preview]")).toBeNull();
      expect(apiClient.patch).not.toHaveBeenCalled();
    });
  });

  it("moves a chat from its menu, at once, and asks the server to keep it", async () => {
    own = [chat("a", "todo")];
    vi.mocked(apiClient.patch).mockImplementation(async () => {
      own = [chat("a", "in_progress")];
      return own[0];
    });
    const user = userEvent.setup();
    renderBoard();

    await user.click(await screen.findByRole("button", { name: "Move Chat a" }));
    await user.click(screen.getByRole("menuitemradio", { name: "In progress" }));

    expect(apiClient.patch).toHaveBeenCalledExactlyOnceWith("/conversations/a", {
      work_status: "in_progress",
    });
    await waitFor(() => expect(open("In progress")).toEqual(["Open Chat a"]));
    expect(lane("To do")).toHaveTextContent("No chats");
  });

  it("puts the chat back with the server's reason when the move is refused", async () => {
    own = [chat("a", "todo")];
    vi.mocked(apiClient.patch).mockRejectedValue(new ApiError(404, "Conversation not found"));
    const user = userEvent.setup();
    renderBoard();

    await user.click(await screen.findByRole("button", { name: "Move Chat a" }));
    await user.click(screen.getByRole("menuitemradio", { name: "Done" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Conversation not found"));
    expect(open("To do")).toEqual(["Open Chat a"]);
  });

  it("lets a chat shared to view be opened and not moved", async () => {
    shared = [chat("v", "todo", { user_id: "u-olga", share_permission: "view" })];
    renderBoard();

    expect(await screen.findByRole("link", { name: "Open Chat v" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Move Chat v" })).not.toBeInTheDocument();
  });

  it("shows what it could read beside the failure, and a retry", async () => {
    own = [chat("a", "todo")];
    const read = vi.mocked(apiClient.get).getMockImplementation()!;
    vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
      if (columnOf(url) === "done") throw new ApiError(500, "Database unavailable");
      return read(url);
    });
    renderBoard();

    expect(await screen.findByRole("alert")).toHaveTextContent("Database unavailable");
    expect(open("To do")).toEqual(["Open Chat a"]);
    serve();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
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
