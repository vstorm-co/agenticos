import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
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
  it("lists what waits, then what works, then unread answers, then the statuses people set", async () => {
    own = [
      chat("sorted", "todo"),
      chat("asks", "in_progress"),
      chat("works", null),
      chat("answered", "todo", { unread: true }),
      chat("finished", "done"),
    ];
    presence.runs = [
      { conversation_id: "works", state: "working", approvals: [], questions: [] },
      {
        conversation_id: "asks",
        state: "waiting",
        waiting_for: "approval",
        questions: [],
        approvals: [{ tool_name: "agenticos_invite_member" }] as PresenceRun["approvals"],
      },
    ];
    renderBoard();

    await waitFor(() =>
      expect(
        screen.getAllByRole("region").map((region) => region.getAttribute("aria-label")),
      ).toEqual(["Waiting for you", "Agent at work", "To read", "To do", "Done"]),
    );
    expect(open("Waiting for you")).toEqual(["Open Chat asks"]);
    // What it asks for in the approval card's own words, not the tool's name.
    expect(lane("Waiting for you")).toHaveTextContent("Invite this person to the organization?");
    expect(open("Agent at work")).toEqual(["Open Chat works"]);
    expect(open("To read")).toEqual(["Open Chat answered"]);
    expect(open("To do")).toEqual(["Open Chat sorted"]);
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
    await screen.findByRole("region", { name: "To do" });
    expect(open("To do")).toEqual(["Open Chat b", "Open Chat a", "Open Chat both"]);
  });

  it("keeps finished chats folded until asked for", async () => {
    own = [chat("c", "done")];
    renderBoard();
    const show = await screen.findByRole("button", { name: "Show Done" });
    expect(screen.queryByRole("link", { name: "Open Chat c" })).not.toBeInTheDocument();
    await userEvent.click(show);
    expect(screen.getByRole("link", { name: "Open Chat c" })).toHaveAttribute("href", "/chat?id=c");
  });

  it("says there are no chats only when every read came back empty", async () => {
    renderBoard();
    expect(await screen.findByText("No chats")).toBeInTheDocument();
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
    await screen.findByRole("region", { name: "In progress" });
    expect(open("In progress")).toEqual(["Open Chat a"]);
    expect(screen.queryByRole("region", { name: "To do" })).not.toBeInTheDocument();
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
    expect(screen.queryByText("No chats")).not.toBeInTheDocument();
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
