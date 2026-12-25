import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useSyncExternalStore, type ReactNode } from "react";
import { beforeEach, expect, it, vi } from "vitest";

import RoomPage from "./page";
import { apiClient, ApiError } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import { useAuthStore, useConversationStore, useOrgStore } from "@/stores";
import { ME, room } from "@/test-utils/rooms";
import type { Room } from "@/types/room";

const env = vi.hoisted(() => ({ phone: false, moved: new Set<() => void>() }));

import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";

vi.mock("next/navigation", () => ({
  usePathname: () => window.location.pathname,
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => {
    const search = useSyncExternalStore(
      (changed) => {
        env.moved.add(changed);
        return () => env.moved.delete(changed);
      },
      () => window.location.search,
    );
    return new URLSearchParams(search);
  },
  redirect: vi.fn(),
  permanentRedirect: vi.fn(),
}));
vi.mock("@/lib/api-client", async (original) => ({
  ...(await original<typeof import("@/lib/api-client")>()),
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => env.phone }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: (perm: string) => perm === "rooms:create", isLoading: false }),
}));
vi.mock("@/components/chat/chat-layout", () => ({
  ChatLayout: ({ children }: { children: ReactNode }) => children,
}));
// The transcript has its own suite. Here: which conversation the page hands it, and
// which one its stores hold.
vi.mock("@/components/chat/chat-container", () => ({
  ChatContainer: (props: {
    requestedConversationId: string;
    requestedMessageId: string | null;
    requestedQuestionRunId: string | null;
  }) => {
    const { currentConversationId, currentMessages } = useConversationStore();
    return (
      <article aria-label="Transcript">
        {[
          props.requestedConversationId,
          props.requestedMessageId ?? "-",
          props.requestedQuestionRunId ?? "-",
          currentConversationId ?? "loading",
          ...currentMessages.map((message) => message.content),
        ].join(" ")}
      </article>
    );
  },
}));

type Metadata = { kind: string; is_archived?: boolean };
let rooms: Record<string, Room[]>;
let metadata: Record<string, Metadata>;
let refused: Map<string, Error>;
let client: QueryClient;

function reads(path: string): string[] {
  return vi
    .mocked(apiClient.get)
    .mock.calls.map(([url]) => url)
    .filter((url) => url.startsWith(path));
}

function open(address: string) {
  window.history.replaceState(null, "", address);
  return render(
    <QueryClientProvider client={client}>
      <RoomPage />
    </QueryClientProvider>,
  );
}

const transcript = () => screen.findByRole("article", { name: "Transcript" });

beforeEach(() => {
  vi.clearAllMocks();
  env.phone = false;
  env.moved.clear();
  rooms = {
    "o-1": [room({ id: "r-board", name: "Board" }), room({ id: "r-launch", name: "Launch" })],
    "o-2": [room({ id: "r-sales", name: "Sales" })],
  };
  metadata = {};
  refused = new Map();
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  useOrgStore.setState({ activeOrgId: "o-1" });
  useAuthStore.setState({ user: { id: ME } as never });
  useConversationStore.getState().reset();
  const pushState = History.prototype.pushState;
  vi.spyOn(window.history, "pushState").mockImplementation(function (...args) {
    pushState.apply(window.history, args);
    act(() => env.moved.forEach((changed) => changed()));
  });
  vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
    for (const [path, error] of refused) if (url.startsWith(path)) throw error;
    if (url === "/orgs")
      return { items: Object.keys(rooms).map((id) => ({ id, rooms_enabled: true })) };
    if (url.startsWith("/rooms?")) {
      const joined = url.includes("joined=true");
      const items = joined ? (rooms[useOrgStore.getState().activeOrgId ?? ""] ?? []) : [];
      return { items, total: items.length };
    }
    const [, id = "", part = ""] = /^\/conversations\/([^/]+)\/(\w+)/.exec(url) ?? [];
    if (part === "messages")
      return {
        items: [
          {
            id: "m-1",
            conversation_id: id,
            role: "user",
            content: `Hello from ${id}`,
            created_at: "2026-12-21T10:00:00Z",
          },
        ],
        total: 1,
        cost: null,
      };
    if (part === "metadata") {
      const found = metadata[id];
      if (found) return { id, is_archived: false, ...found };
      throw new ApiError(404, "Not found");
    }
    throw new Error(`unexpected GET ${url}`);
  });
});

it("opens a linked room at the message and question the link names", async () => {
  open("/room?id=r-launch&message=m-1&question=r-launch:run-7");

  await waitFor(async () =>
    expect(await transcript()).toHaveTextContent("r-launch m-1 run-7 r-launch Hello from r-launch"),
  );
  expect(screen.getByRole("button", { name: "Launch" })).toHaveAttribute("aria-current", "page");
  // The main chat keeps the thread it had: a room lives in stores of its own.
  expect(useConversationStore.getState().currentConversationId).toBeNull();
});

it("closes an open room when the organization disables Rooms, even with cached data", async () => {
  open("/room?id=r-launch");
  await waitFor(async () => expect(await transcript()).toHaveTextContent("Hello from r-launch"));
  expect(screen.getByRole("button", { name: "Launch" })).toBeVisible();

  act(() => {
    client.setQueryData(qk.organizations.list(), [{ id: "o-1", rooms_enabled: false }]);
  });

  expect(await screen.findByText("Rooms are disabled for this organization.")).toBeVisible();
  expect(screen.queryByRole("article", { name: "Transcript" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Launch" })).toBeNull();
});

it("guards a linked room while Rooms are disabled before any room reads", async () => {
  env.phone = true;
  const read = vi.mocked(apiClient.get).getMockImplementation()!;
  vi.mocked(apiClient.get).mockImplementation(async (url, options) =>
    url === "/orgs"
      ? { items: [{ id: "o-1", rooms_enabled: false }] }
      : read(url, options),
  );
  client.setQueryData(qk.rooms.list("o-1"), rooms["o-1"]);
  open("/room?id=r-launch");

  expect(await screen.findByText("Rooms are disabled for this organization.")).toBeVisible();
  expect(screen.getByRole("link", { name: "Chat" })).toHaveAttribute("href", "/chat");
  expect(reads("/rooms")).toEqual([]);
  expect(reads("/conversations")).toEqual([]);
  expect(screen.queryByRole("article", { name: "Transcript" })).toBeNull();
});

it("ignores a question that belongs to another conversation", async () => {
  open("/room?id=r-launch&question=c-other:run-7");

  expect(await transcript()).toHaveTextContent(/^r-launch - - /);
});

it("asks for a room until one is picked, and drops the old link's message on the next", async () => {
  open("/room");
  expect(await screen.findByRole("heading", { name: "Choose a room" })).toBeVisible();
  expect(screen.queryByRole("article")).toBeNull();

  await userEvent.click(await screen.findByRole("button", { name: "Launch" }));
  await waitFor(async () => expect(await transcript()).toHaveTextContent("Hello from r-launch"));

  window.history.replaceState(null, "", "/room?id=r-launch&message=m-1#end");
  await userEvent.click(screen.getByRole("button", { name: "Board" }));
  await waitFor(async () =>
    expect(await transcript()).toHaveTextContent("r-board - - r-board Hello from r-board"),
  );
  expect(window.location.search + window.location.hash).toBe("?id=r-board");
});

it("reads a room again when it is opened again from the list", async () => {
  open("/room?id=r-launch");
  await waitFor(async () => expect(await transcript()).toHaveTextContent("Hello from r-launch"));
  const before = reads("/conversations/r-launch/messages").length;

  act(() => window.history.pushState(null, "", "/room"));
  expect(await screen.findByRole("heading", { name: "Choose a room" })).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Launch" }));

  await waitFor(async () => expect(await transcript()).toHaveTextContent("Hello from r-launch"));
  expect(reads("/conversations/r-launch/messages")).toHaveLength(before + 1);
});

it("asks before another room drops what still waits to be sent", async () => {
  open("/room?id=r-launch");
  const board = await screen.findByRole("button", { name: "Board" });
  const discard = vi.fn();
  act(() => useUnsavedChangesStore.getState().register("queue", { discard }));

  await userEvent.click(board);
  expect(window.location.search).toBe("?id=r-launch");
  await act(() => useUnsavedChangesStore.getState().answer("discard"));

  expect(discard).toHaveBeenCalled();
  expect(window.location.search).toBe("?id=r-board");
  act(() => useUnsavedChangesStore.getState().unregister("queue"));
});

it("says a transcript that failed to load failed, and reads it on Retry", async () => {
  refused.set("/conversations/r-launch/messages", new Error("offline"));
  open("/room?id=r-launch");

  expect(await screen.findByRole("alert")).toBeVisible();
  expect(window.location.search).toBe("?id=r-launch");
  refused.clear();
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));

  await waitFor(async () => expect(await transcript()).toHaveTextContent("Hello from r-launch"));
  expect(screen.queryByRole("alert")).toBeNull();
});

it("opens an archived room the list no longer names", async () => {
  metadata["r-old"] = { kind: "room", is_archived: true };
  open("/room?id=r-old");

  await waitFor(async () => expect(await transcript()).toHaveTextContent("Hello from r-old"));
});

it("never opens somebody's chat with an agent by its id", async () => {
  metadata["c-private"] = { kind: "chat" };
  open("/room?id=c-private");

  expect(await screen.findByRole("heading", { name: "This room is unavailable." })).toBeVisible();
  expect(screen.queryByRole("article")).toBeNull();
  expect(reads("/conversations/c-private/messages")).toEqual([]);
});

it("asks the server nothing about an id no conversation can have", async () => {
  open("/room?id=../orgs");

  expect(await screen.findByRole("heading", { name: "This room is unavailable." })).toBeVisible();
  expect(reads("/conversations/")).toEqual([]);
});

it("closes the room for somebody removed from it while reading", async () => {
  open("/room?id=r-launch");
  await waitFor(async () => expect(await transcript()).toHaveTextContent("Hello from r-launch"));

  rooms["o-1"] = [room({ id: "r-board", name: "Board" })];
  await act(() => client.invalidateQueries({ queryKey: qk.rooms.list("o-1") }));

  expect(await screen.findByRole("heading", { name: "This room is unavailable." })).toBeVisible();
  expect(screen.queryByText(/Hello from/)).toBeNull();
});

it("leaves the previous organization's room behind when the organization changes", async () => {
  open("/room?id=r-launch");
  await waitFor(async () => expect(await transcript()).toHaveTextContent("Hello from r-launch"));

  act(() => useOrgStore.setState({ activeOrgId: "o-2" }));

  expect(await screen.findByRole("button", { name: "Sales" })).toBeVisible();
  expect(await screen.findByRole("heading", { name: "This room is unavailable." })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Launch" })).toBeNull();
  expect(screen.queryByText(/Hello from/)).toBeNull();
});

it("shows a phone the list or the room, with the way back in the reader's language", async () => {
  env.phone = true;
  const list = open("/pl/room");
  const rows = await screen.findByRole("list", { name: "Rooms" });
  expect(await within(rows).findByRole("button", { name: "Launch" })).toBeVisible();
  expect(screen.queryByRole("link", { name: "Rooms" })).toBeNull();
  list.unmount();

  open("/pl/room?id=r-launch");
  await waitFor(async () => expect(await transcript()).toHaveTextContent("Hello from r-launch"));
  expect(screen.queryByRole("list", { name: "Rooms" })).toBeNull();
  expect(screen.getByRole("link", { name: "Rooms" })).toHaveAttribute("href", "/pl/room");
});
