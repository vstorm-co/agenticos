/**
 * The conversation sidebar's filters, against a mocked API.
 *
 * What is worth pinning here is the half a unit test cannot see: that typing in
 * the box produces a *request* rather than a slice of the rows already on
 * screen, that the choice survives a reload because it is written to the URL,
 * and that an empty list says which of three things happened.
 *
 * The tab counts are gone rather than fixed, and one test says so. The pair that
 * used to sit there counted the pages fetched so far, so "Active 8 · Archived 2"
 * was what a deployment holding hundreds reported.
 */
import { useRemovalStore } from "@/stores/removal-store";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useEffect, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createTranslator } from "next-intl";
import en from "@/../messages/en.json";

import type { Conversation } from "@/types/conversation";
import type { User } from "@/types";
import { MainChatContext } from "./main-chat-context";
import { ResponsiveChatShell } from "@/components/layout/responsive-chat-shell";
import { ConversationSidebar } from "./conversation-sidebar";
import { apiClient } from "@/lib/api-client";
import { ChatWorkspaceProvider, useRequiredChatWorkspace } from "./chat-workspace-context";
import { useSourcesPanelStore } from "@/stores/sources-panel-store";
import { useChatListPreferencesStore } from "@/stores/chat-sidebar-store";
import { toast } from "sonner";
import * as invalidation from "@/lib/coalesced-invalidation";
import {
  useAuthStore,
  useAgentSelectionStore,
  useChatBandsStore,
  useChatSidebarStore,
  useConversationStore,
  useOfflineStore,
  useWorkingStore,
  useOrgStore,
} from "@/stores";
import { loadCatalog } from "@/test-utils/catalogs";

const pl = await loadCatalog("pl");
const de = await loadCatalog("de");
const tr = await loadCatalog("tr");

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
// The trigger split menu gates on whether any agent is runnable (`can_run`), not
// on the role - so a runnable one in this list is what makes the menu render. A
// gating suite below flips it to prove the menu tracks that signal.
let mockAgents: Array<{
  id: string;
  name: string;
  slug: string;
  status: string;
  can_run: boolean;
}> = [];
vi.mock("@/hooks/use-agents", () => ({
  useAgents: () => ({ agents: mockAgents }),
}));
// The event path is the portal grid, covered by the portal tests; stubbed here so
// the sidebar menu's own job - opening it - is what this suite checks.
vi.mock("@/components/triggers/new-event-trigger-dialog", () => ({
  NewEventTriggerDialog: ({ open }: { open: boolean }) =>
    open ? <div role="dialog" aria-label="New event trigger" /> : null,
}));

// Rooms read their own routes and the caller's permissions; `rooms-section`'s
// integration tests cover what it draws. Here only where the sidebar puts it.
vi.mock("@/components/rooms/rooms-section", () => ({
  RoomsSection: ({
    currentConversationId,
    onOpenRoom,
  }: {
    currentConversationId: string | null;
    onOpenRoom: (id: string) => void;
  }) => (
    <section aria-label="Rooms" data-current={currentConversationId ?? ""}>
      <button onClick={() => onOpenRoom("room-1")}>Team room</button>
    </section>
  ),
}));

let urlParams = new URLSearchParams();
vi.mock("next/navigation", () => ({
  useSearchParams: () => urlParams,
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/chat",
}));

/** What `/conversations/shared-with-me` answers with: nothing, unless a test shares something. */
let shared: Conversation[] = [];

function conversation(id: string, title: string, favourite = false): Conversation {
  return {
    id,
    title,
    created_at: "2026-07-01T00:00:00Z",
    updated_at: null,
    is_archived: false,
    is_favourite: favourite,
    agents: [],
  };
}

/** Whatever the list route should answer with next. */
function serve(items: ReturnType<typeof conversation>[], total = items.length) {
  vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
    if (path.endsWith("/shares") || path.includes("/members?")) return { items: [], total: 0 };
    if (path === "/me/permissions") return { permissions: [] };
    if (path.startsWith("/conversations/search?")) return { items: [] };
    if (path.includes("/messages")) return { items: [], total: 0 };
    if (path.startsWith("/conversations/shared-with-me"))
      return { items: shared, total: shared.length };
    if (path === "/orgs") return { items: [{ id: "fallback", is_personal: true }], total: 1 };
    // The trigger-menu gate sweeps /agents itself for a runnable one.
    if (path === "/agents") return { items: mockAgents, total: mockAgents.length };
    return { items, total };
  });
}

/** Every conversation-list request made so far, newest last. */
function listRequests(): string[] {
  return vi
    .mocked(apiClient.get)
    .mock.calls.map(([path]) => path as string)
    .filter(
      (path) =>
        !path.includes("/messages") &&
        !path.startsWith("/conversations/shared-with-me") &&
        !path.startsWith("/conversations/search?") &&
        path !== "/me/permissions" &&
        path !== "/agents" &&
        path !== "/orgs",
    );
}

let workspaceForTest: ReturnType<typeof useRequiredChatWorkspace> | null = null;
function WorkspaceControls() {
  const workspace = useRequiredChatWorkspace();
  useEffect(() => {
    workspaceForTest = workspace;
    return () => {
      workspaceForTest = null;
    };
  }, [workspace]);
  return (
    <>
      <button onClick={() => workspace.openEnvironment("browser")}>Open test Browser</button>
      <button onClick={() => workspace.openEnvironment("desktop")}>Open test Desktop</button>
      <button onClick={() => workspace.openPanel("files")}>Open test Files</button>
      <button onClick={workspace.close}>Close test workspace</button>
    </>
  );
}

function mount(withWorkspace = false, responsive = false) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>
      {responsive ? (
        <ResponsiveChatShell>
          <MainChatContext.Provider value={true}>{children}</MainChatContext.Provider>
        </ResponsiveChatShell>
      ) : (
        children
      )}
    </QueryClientProvider>
  );
  return {
    ...render(
      withWorkspace ? (
        <ChatWorkspaceProvider shared environmentPanels={["browser", "desktop"]}>
          <ConversationSidebar />
          <WorkspaceControls />
        </ChatWorkspaceProvider>
      ) : (
        <ConversationSidebar />
      ),
      { wrapper },
    ),
    client,
  };
}

/** The desktop list. `ConversationSidebar` also renders a mobile sheet. */
function list(): HTMLElement {
  return screen.getAllByRole("complementary")[0] as HTMLElement;
}

afterEach(() => vi.useRealTimers());

beforeEach(() => {
  vi.clearAllMocks();
  useAuthStore.setState({ user: null });
  useAgentSelectionStore.setState({ selectedAgentId: null });
  // These tests read the open list; the folded default has its own below.
  useChatListPreferencesStore.setState({
    groupedByUser: {},
    layoutByUser: {},
    expandedByUser: { "": true, reader: true },
  });
  useChatSidebarStore.getState().close();
  urlParams = new URLSearchParams();
  window.history.replaceState({}, "", "/chat");
  useConversationStore.getState().reset();
  useWorkingStore.getState().reset();
  useChatBandsStore.setState({ folded: [], opened: [] });
  shared = [];
  mockAgents = [
    { id: "a-1", name: "Analyst", slug: "analyst", status: "published", can_run: true },
  ];
  serve([conversation("c-1", "Quarterly numbers")]);
});

it("offers the same conversations away from chat without opening the page's id", async () => {
  urlParams = new URLSearchParams("id=admin-item&view=archived&agent=unrelated");
  window.history.replaceState({}, "", "/admin?" + urlParams);
  const visit = vi.fn();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <ConversationSidebar drawerVisit={visit} />
    </QueryClientProvider>,
  );
  await userEvent.click(await screen.findByText("Quarterly numbers"));
  expect(visit).toHaveBeenCalledWith("id", "c-1");
  expect(useConversationStore.getState().currentConversationId).toBeNull();
  expect(window.location.pathname + window.location.search).toBe("/admin?" + urlParams);
  expect(vi.mocked(apiClient.get).mock.calls.some(([path]) => path.includes("/admin-item/"))).toBe(
    false,
  );
});

describe("the list the URL asks for", () => {
  it("opens a routine run log supplied by the authorized chat listing", async () => {
    serve([conversation("routine-log", "Weekly routine report")]);
    mount();
    await userEvent.click(await within(list()).findByText("Weekly routine report"));
    await waitFor(() =>
      expect(useConversationStore.getState().currentConversationId).toBe("routine-log"),
    );
    expect(apiClient.get).toHaveBeenCalledWith(
      "/conversations/routine-log/messages?latest=true&limit=101",
      expect.anything(),
    );
  });

  it("customizes agent position, shared chats and date headings independently of rooms", async () => {
    useAuthStore.setState({ user: { id: "reader" } as User });
    mount();
    await within(list()).findByText("Quarterly numbers");
    expect(within(list()).queryByRole("region", { name: "Rooms" })).toBeNull();
    await userEvent.click(within(list()).getByRole("button", { name: "Filter and sort" }));
    await userEvent.click(screen.getByRole("tab", { name: "Layout" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Agents" }));
    await userEvent.click(screen.getByRole("option", { name: "Below the list" }));
    await userEvent.click(screen.getByRole("switch", { name: "Shared with you" }));
    await userEvent.click(screen.getByRole("switch", { name: "Group chats by day" }));
    expect(useChatListPreferencesStore.getState().layoutByUser["chat:reader"]).toMatchObject({
      agents: "below",
      shared: false,
      days: false,
    });
    expect(useChatListPreferencesStore.getState().layoutByUser["rooms:reader"]).toBeUndefined();
    await userEvent.click(screen.getByRole("button", { name: "Restore default layout" }));
    expect(screen.getByRole("switch", { name: "Shared with you" })).toBeChecked();
    expect(screen.getByRole("switch", { name: "Group chats by day" })).toBeChecked();
    expect(useChatListPreferencesStore.getState().layoutByUser["chat:reader"]).toBeUndefined();
  });

  it("starts from the URL it was given", async () => {
    urlParams = new URLSearchParams("agent=a-1&sort=title:asc&view=archived");
    mount();

    await waitFor(() => {
      const request = listRequests().at(-1) ?? "";
      expect(request).toContain("agent_id=a-1");
      expect(request).toContain("sort_by=title&sort_dir=asc");
      expect(request).toContain("archived_only=true");
    });
  });

  it("ignores a sort the route would refuse", async () => {
    // `owner` sorts the admin listing and is the plausible hand-typed guess.
    // Passed through it would answer 422 and the sidebar would show nothing.
    urlParams = new URLSearchParams("sort=owner");
    mount();

    await waitFor(() => expect(listRequests().at(-1)).toContain("sort_by=updated_at"));
  });
});

describe("a sidebar that leaves while refreshing", () => {
  it("opens a deep link when the initial organization resolves during invalidation", async () => {
    window.history.replaceState({}, "", "/chat?id=c-initial");
    useOrgStore.setState({ activeOrgId: null });
    let finish = () => {};
    const pending = new Promise<void>((resolve) => {
      finish = resolve;
    });
    const invalidate = vi.spyOn(invalidation, "invalidateSoon").mockReturnValue(pending);
    try {
      mount();
      await waitFor(() => expect(invalidate).toHaveBeenCalled());
      await act(async () => useOrgStore.getState().setActiveOrgId("fallback"));
      await act(async () => {
        finish();
        await pending;
      });
      await waitFor(() =>
        expect(useConversationStore.getState().currentConversationId).toBe("c-initial"),
      );
    } finally {
      invalidate.mockRestore();
    }
  });

  it("loads the transcript again after leaving during its first request", async () => {
    window.history.replaceState({}, "", "/chat?id=c-reopen");
    const serveNormally = vi.mocked(apiClient.get).getMockImplementation();
    let refuseFirst: (reason: unknown) => void = () => {};
    let messagesRead = 0;
    vi.mocked(apiClient.get).mockImplementation(async (path, options) => {
      if (path === "/conversations/c-reopen/messages?latest=true&limit=101") {
        messagesRead += 1;
        if (messagesRead === 1)
          return new Promise((_, reject) => {
            refuseFirst = reject;
          });
        return {
          items: [{ id: "m-restored", role: "assistant", content: "Already answered" }],
          total: 1,
        };
      }
      return serveNormally?.(path, options);
    });
    const first = mount();
    await waitFor(() => expect(messagesRead).toBe(1));
    first.unmount();
    mount();
    await waitFor(() => expect(messagesRead).toBe(2));
    await act(async () => refuseFirst(new DOMException("cancelled", "AbortError")));
    await waitFor(() =>
      expect(useConversationStore.getState().currentMessages[0]?.id).toBe("m-restored"),
    );
    expect(useConversationStore.getState().currentConversationId).toBe("c-reopen");
  });

  it("does not restore a linked transcript after unmount during invalidation", async () => {
    window.history.replaceState({}, "", "/chat?id=c-late");
    // The first read of a list refreshes nothing; the organization resolving does.
    useOrgStore.setState({ activeOrgId: null });
    let finish = () => {};
    const pending = new Promise<void>((resolve) => {
      finish = resolve;
    });
    let finishTranscript = (_: unknown) => {};
    const transcript = new Promise((resolve) => {
      finishTranscript = resolve;
    });
    const ordinaryGet = vi.mocked(apiClient.get).getMockImplementation();
    vi.mocked(apiClient.get).mockImplementation(async (path, options) => {
      if (path === "/conversations/c-late/messages?latest=true&limit=101") return transcript;
      return ordinaryGet?.(path, options);
    });
    const invalidate = vi.spyOn(invalidation, "invalidateSoon").mockReturnValue(pending);
    try {
      const { unmount } = mount();
      await waitFor(() => expect(invalidate).toHaveBeenCalled());
      await waitFor(() =>
        expect(vi.mocked(apiClient.get).mock.calls.map(([path]) => path)).toContain(
          "/conversations/c-late/messages?latest=true&limit=101",
        ),
      );
      unmount();
      await act(async () => {
        finish();
        finishTranscript({
          items: [{ id: "m-late", role: "assistant", content: "Late" }],
          total: 1,
        });
        await Promise.all([pending, transcript]);
      });
      expect(useConversationStore.getState().currentConversationId).toBeNull();
      expect(useConversationStore.getState().currentMessages).toEqual([]);
    } finally {
      invalidate.mockRestore();
    }
  });
});

describe("a link to another thread followed from this page", () => {
  it("opens the thread the address now names", async () => {
    // A notification's link is a same-page navigation: nothing remounts (#2108).
    urlParams = new URLSearchParams("id=c-1");
    window.history.replaceState({}, "", "/chat?id=c-1");
    serve([conversation("c-1", "First one"), conversation("c-2", "Answered while away")]);
    const { rerender } = mount();
    await screen.findAllByText("First one");
    await waitFor(() => expect(useConversationStore.getState().currentConversationId).toBe("c-1"));

    urlParams = new URLSearchParams("id=c-2");
    rerender(<ConversationSidebar />);

    await waitFor(() => expect(useConversationStore.getState().currentConversationId).toBe("c-2"));
  });
});

describe("what the sidebar says about the list", () => {
  it("says a thread is at work, in place of when it last moved", async () => {
    serve([
      {
        ...conversation("c-1", "Busy one"),
        running_since: new Date(Date.now() - 12_000).toISOString(),
      },
      conversation("c-2", "Quiet one"),
    ] as unknown as ReturnType<typeof conversation>[]);
    mount();
    await screen.findAllByText("Busy one");

    const busy = within(list())
      .getByText("Busy one")
      .closest("[data-conversation-layout]") as HTMLElement;
    expect(within(busy).getByText(/Working/)).toBeInTheDocument();
    const quiet = within(list())
      .getByText("Quiet one")
      .closest("[data-conversation-layout]") as HTMLElement;
    expect(within(quiet).queryByText(/Working/)).toBeNull();
  });

  it("says a thread is at work the moment this tab asks in it, before the server does", async () => {
    // A turn of a few seconds can start and end between two listings, or while
    // the live-update socket reconnects; the tab that asked knows (#2108).
    useWorkingStore.getState().start("c-2", new Date(Date.now() - 3_000).toISOString());
    serve([conversation("c-1", "Other one"), conversation("c-2", "Just asked")]);
    mount();
    await screen.findAllByText("Just asked");

    const asked = within(list())
      .getByText("Just asked")
      .closest("[data-conversation-layout]") as HTMLElement;
    expect(within(asked).getByText(/Working/)).toBeInTheDocument();
    const other = within(list())
      .getByText("Other one")
      .closest("[data-conversation-layout]") as HTMLElement;
    expect(within(other).queryByText(/Working/)).toBeNull();

    act(() => useWorkingStore.getState().setWaiting("c-2", "awaiting_answer"));
    expect(within(asked).getByText("Waiting for an answer")).toBeInTheDocument();
    expect(within(asked).queryByText(/Working/)).toBeNull();
    act(() => useWorkingStore.getState().setWaiting("c-2", null));
    expect(within(asked).getByText(/Working/)).toBeInTheDocument();
    act(() => useWorkingStore.getState().stop("c-2"));
    expect(within(asked).queryByText(/Working/)).toBeNull();
  });

  it("hands a thread this tab left mid-answer to the listing once it has the run", async () => {
    useWorkingStore.getState().start("c-2", new Date(Date.now() - 3_000).toISOString());
    useWorkingStore.getState().handOff("c-2");
    serve([
      {
        ...conversation("c-2", "Left mid-answer"),
        running_since: new Date(Date.now() - 3_000).toISOString(),
      },
    ] as unknown as ReturnType<typeof conversation>[]);
    mount();
    await screen.findAllByText("Left mid-answer");

    await waitFor(() => expect(useWorkingStore.getState().handedOff).toEqual({}));
    expect(useWorkingStore.getState().since).toEqual({});
    const row = within(list())
      .getByText("Left mid-answer")
      .closest("[data-conversation-layout]") as HTMLElement;
    expect(within(row).getByText(/Working/)).toBeInTheDocument();
  });

  it("keeps the local turn clock authoritative and ignores an already completed listed run", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const now = Date.now();
    useWorkingStore.getState().start("c-2", new Date(now - 3_000).toISOString());
    serve([
      {
        ...conversation("c-2", "Queued turns"),
        running_since: new Date(now - 120_000).toISOString(),
      },
    ]);
    const { client } = mount();
    await screen.findAllByText("Queued turns");
    const row = within(list())
      .getByText("Queued turns")
      .closest("[data-conversation-layout]") as HTMLElement;
    act(() => vi.advanceTimersByTime(1000));
    expect(within(row).getByText(/Working for 4s/)).toBeInTheDocument();
    act(() => {
      useWorkingStore.getState().finish("c-2");
      useWorkingStore.getState().stop("c-2");
    });
    expect(within(row).queryByText(/Working/)).not.toBeInTheDocument();
    // A genuinely new server-side turn still appears after the local completion.
    serve([
      {
        ...conversation("c-2", "Queued turns"),
        running_since: new Date(Date.now() + 1_000).toISOString(),
      },
    ]);
    await act(() => client.invalidateQueries());
    await waitFor(() => expect(within(row).getByText(/Working/)).toBeInTheDocument());
    vi.useRealTimers();
  });

  it("keeps an overlapping run visible after another run in that chat finishes", async () => {
    const started = new Date(Date.now() - 120_000).toISOString();
    serve([
      {
        ...conversation("c-2", "Overlapping work"),
        running_since: started,
        running_run_ids: ["done", "other"],
      },
    ]);
    const { client } = mount();
    await screen.findAllByText("Overlapping work");
    const row = within(list())
      .getByText("Overlapping work")
      .closest("[data-conversation-layout]") as HTMLElement;
    act(() => useWorkingStore.getState().finish("c-2", "done"));
    expect(within(row).getByText(/Working/)).toBeInTheDocument();
    serve([
      {
        ...conversation("c-2", "Overlapping work"),
        running_since: started,
        running_run_ids: ["done"],
      },
    ]);
    await act(() => client.invalidateQueries());
    await waitFor(() => expect(within(row).queryByText(/Working/)).not.toBeInTheDocument());
  });

  it("lets a handed-off mark go when the listing never shows the run", async () => {
    // A turn short enough to end between two listings: after the grace, the
    // listing that says nothing is running is right.
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      useWorkingStore.getState().start("c-2", new Date(Date.now() - 3_000).toISOString());
      useWorkingStore.getState().handOff("c-2");
      serve([conversation("c-2", "Quick one")]);
      mount();
      await screen.findAllByText("Quick one");
      const row = within(list())
        .getByText("Quick one")
        .closest("[data-conversation-layout]") as HTMLElement;
      expect(within(row).getByText(/Working/)).toBeInTheDocument();

      await act(async () => {
        await vi.advanceTimersByTimeAsync(20_000);
      });

      expect(within(row).queryByText(/Working/)).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("marks a chat holding messages this device has not sent", async () => {
    useOfflineStore.getState().setOutbox([
      { conversationId: null, count: 1, paused: 0, refused: 0 },
      { conversationId: "c-1", count: 3, paused: 1, refused: 1 },
    ]);
    serve([conversation("c-1", "Support"), conversation("c-2", "All sent")]);
    mount();
    await screen.findAllByText("Support");

    const marks = within(list()).getAllByRole("img", { name: /Waiting|Paused|Refused/ });
    expect(marks.map((mark) => mark.title)).toEqual(["Waiting 1 · Paused 1 · Refused 1"]);
    act(() => useOfflineStore.getState().reset());
    expect(within(list()).queryByRole("img", { name: /Waiting/ })).toBeNull();
  });

  it("marks a thread with an answer the reader has not seen, but not the open one", async () => {
    useConversationStore.getState().setCurrentConversationId("c-2");
    serve([
      { ...conversation("c-1", "New answer here"), unread: true },
      { ...conversation("c-2", "Open one"), unread: true },
      conversation("c-3", "Seen one"),
    ] as unknown as ReturnType<typeof conversation>[]);
    mount();
    await screen.findAllByText("New answer here");

    const row = (title: string) =>
      within(list()).getByText(title).closest("[data-conversation-layout]") as HTMLElement;
    expect(within(row("New answer here")).getByRole("status", { name: "New answer" })).toBeTruthy();
    expect(within(row("Open one")).queryByRole("status", { name: "New answer" })).toBeNull();
    expect(within(row("Seen one")).queryByRole("status", { name: "New answer" })).toBeNull();
  });

  it("reads the plain list by day, with no count over it", async () => {
    serve(
      [
        { ...conversation("c-1", "This morning"), updated_at: new Date().toISOString() },
        conversation("c-2", "Back in July"),
      ] as unknown as ReturnType<typeof conversation>[],
      214,
    );
    mount();
    await screen.findAllByText("This morning");

    expect(within(list()).getByText("Today")).toBeInTheDocument();
    expect(within(list()).getByText("Older")).toBeInTheDocument();
    expect(within(list()).queryByText("214 conversations")).toBeNull();
  });

  it("leads with the agents only while chats are grouped by project", async () => {
    const serveList = vi.mocked(apiClient.get).getMockImplementation()!;
    vi.mocked(apiClient.get).mockImplementation(async (path, options) =>
      path === "/agents/presence"
        ? {
            items: [
              {
                agent_id: "a-1",
                name: "Analyst",
                slug: "analyst",
                has_avatar: false,
                avatar_color: null,
                pinned: true,
                state: "idle",
                runs: [],
              },
            ],
            total: 1,
          }
        : serveList(path, options),
    );
    useOrgStore.setState({ activeOrgId: "fallback" });
    const grouped = mount();
    expect(await within(list()).findByRole("heading", { name: "Agents" })).toBeVisible();
    expect(within(list()).queryByRole("region", { name: "Rooms" })).toBeNull();
    grouped.unmount();

    useAuthStore.setState({ user: { id: "reader" } as User });
    useChatListPreferencesStore.setState({ groupedByUser: { reader: false } });
    mount();
    await screen.findAllByText("Quarterly numbers");
    expect(within(list()).queryByRole("heading", { name: "Agents" })).toBeNull();
    expect(within(list()).queryByRole("region", { name: "Rooms" })).toBeNull();
  });

  it("files the threads started in a project under it, above the days", async () => {
    vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
      if (path.includes("/messages")) return { items: [], total: 0 };
      if (path === "/orgs") return { items: [{ id: "fallback", is_personal: true }], total: 1 };
      if (path === "/agents") return { items: [], total: 0 };
      if (path.startsWith("/projects"))
        return { items: [{ id: "p-1", name: "Q3 launch" }], total: 1 };
      if (path.startsWith("/conversations/shared-with-me")) return { items: [], total: 0 };
      return {
        items: [
          { ...conversation("c-1", "Press release"), project_id: "p-1" },
          { ...conversation("c-2", "Old brief"), project_id: "p-gone" },
          { ...conversation("c-3", "Lunch ideas"), updated_at: new Date().toISOString() },
        ],
        total: 3,
      };
    });
    mount();
    await screen.findAllByText("Press release");

    const headings = within(list())
      .getAllByRole("button", { expanded: true })
      .map((heading) => heading.textContent);
    // Each project heading carries its initial's tile before the name.
    expect(headings.slice(0, 3)).toEqual(["QQ3 launch", "AA project", "Today"]);
  });

  it("lists the threads shared with the reader under their own heading, leaving out the owner's actions", async () => {
    shared = [{ ...conversation("c-shared", "Their pricing plan"), user_id: "someone-else" }];
    mount();
    await screen.findAllByText("Their pricing plan");

    const band = within(list()).getByRole("button", { name: /Shared with you/ });
    expect(band).toHaveAttribute("aria-expanded", "true");
    // Rename, share, archive and delete are the owner's; leaving is the reader's own.
    const row = within(list()).getByText("Their pricing plan").closest(".group") as HTMLElement;
    await userEvent.click(within(row).getByRole("button", { name: "Conversation actions" }));
    expect(screen.getByRole("menuitem", { name: "Remove from my chats" })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: "Rename" })).toBeNull();
    expect(screen.queryByRole("menuitem", { name: "Delete" })).toBeNull();
  });

  it("marks a fork with the conversation it came from, so it reads apart from its source", async () => {
    serve([
      conversation("c-1", "Quarterly numbers"),
      {
        ...conversation("c-2", "Quarterly numbers"),
        forked_from: { conversation_id: "c-1", message_id: "m-1", title: "Quarterly numbers" },
      },
    ]);
    mount();
    await within(list()).findAllByText("Quarterly numbers");

    expect(within(list()).getAllByRole("img", { name: "Fork of Quarterly numbers" })).toHaveLength(
      1,
    );
  });

  it("opens its actions as a menu that is announced and walked with the keyboard", async () => {
    serve([conversation("c-1", "Quarterly numbers")]);
    mount();
    await screen.findAllByText("Quarterly numbers");
    const trigger = within(list()).getByRole("button", { name: "Conversation actions" });
    expect(trigger).toHaveAttribute("aria-haspopup", "menu");
    expect(trigger).toHaveAttribute("aria-expanded", "false");

    trigger.focus();
    await userEvent.keyboard("{Enter}");

    expect(trigger).toHaveAttribute("aria-expanded", "true");
    const menu = screen.getByRole("menu");
    const items = within(menu).getAllByRole("menuitem");
    expect(items.map((item) => item.textContent)).toEqual([
      "Rename",
      "Share",
      "Favourite",
      "Archive",
      "Delete",
    ]);
    await waitFor(() => expect(items[0]).toHaveFocus());
    await userEvent.keyboard("{ArrowDown}");
    expect(items[1]).toHaveFocus();

    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).toBeNull();
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(useConversationStore.getState().currentConversationId).toBeNull();
  });

  it("renames from the menu, only when the dialog is submitted", async () => {
    serve([conversation("c-1", "Quarterly numbers")]);
    vi.mocked(apiClient.patch).mockResolvedValue({});
    mount();
    await screen.findAllByText("Quarterly numbers");

    await userEvent.click(within(list()).getByRole("button", { name: "Conversation actions" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Rename" }));
    const dialog = screen.getByRole("dialog", { name: "Rename" });
    expect(within(dialog).getByText("Conversation title")).toBeVisible();
    const field = within(dialog).getByDisplayValue("Quarterly numbers");
    await waitFor(() => expect(field).toHaveFocus());
    expect(within(dialog).getByRole("button", { name: "Save" })).toBeDisabled();
    expect(field).toHaveProperty("selectionStart", 0);
    expect(field).toHaveProperty("selectionEnd", "Quarterly numbers".length);
    await userEvent.clear(field);
    await userEvent.type(field, "Discard this title");
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(apiClient.patch).not.toHaveBeenCalled();
    await userEvent.click(within(list()).getByRole("button", { name: "Conversation actions" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Rename" }));
    const reopened = screen.getByRole("dialog", { name: "Rename" });
    const title = within(reopened).getByDisplayValue("Quarterly numbers");
    await userEvent.clear(title);
    await userEvent.type(title, "Q3 numbers");
    await userEvent.click(within(reopened).getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/conversations/c-1", { title: "Q3 numbers" }),
    );
  });

  it("opens no conversation when its menu is opened, or closed by clicking away", async () => {
    serve([conversation("c-1", "Quarterly numbers")]);
    mount();
    await screen.findAllByText("Quarterly numbers");
    const row = within(list()).getByText("Quarterly numbers").closest(".group") as HTMLElement;

    await userEvent.click(within(row).getByRole("button", { name: "Conversation actions" }));
    // A click on the menu itself, between its items.
    await userEvent.click(screen.getByRole("menu"));
    expect(useConversationStore.getState().currentConversationId).toBeNull();

    // While it is open the rest of the page takes no pointer, so a click away
    // only closes it.
    fireEvent.pointerDown(document.body);
    await waitFor(() => expect(screen.queryByRole("menu")).toBeNull());
    expect(useConversationStore.getState().currentConversationId).toBeNull();
  });

  it("takes a shared thread out of the reader's chats, and closes it if it was open", async () => {
    shared = [conversation("c-shared", "Their pricing plan")];
    vi.mocked(apiClient.delete).mockImplementation(async () => {
      shared = [];
      return undefined;
    });
    useConversationStore.getState().setCurrentConversationId("c-shared");
    mount();
    await screen.findAllByText("Their pricing plan");

    const row = within(list()).getByText("Their pricing plan").closest(".group") as HTMLElement;
    await userEvent.click(within(row).getByRole("button", { name: "Conversation actions" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Remove from my chats" }));

    expect(apiClient.delete).toHaveBeenCalledWith("/conversations/c-shared/shared-with-me");
    await waitFor(() => expect(within(list()).queryByText("Their pricing plan")).toBeNull());
    expect(useConversationStore.getState().currentConversationId).toBeNull();
    expect(toast.success).toHaveBeenCalledWith("Removed from your chats");
  });

  it("says so when a shared thread could not be removed, and keeps it", async () => {
    shared = [conversation("c-shared", "Their pricing plan")];
    vi.mocked(apiClient.delete).mockRejectedValue("boom");
    useConversationStore.getState().setCurrentConversationId("c-shared");
    mount();
    await screen.findAllByText("Their pricing plan");

    const row = within(list()).getByText("Their pricing plan").closest(".group") as HTMLElement;
    await userEvent.click(within(row).getByRole("button", { name: "Conversation actions" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Remove from my chats" }));

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith("Failed to remove the conversation"),
    );
    expect(useConversationStore.getState().currentConversationId).toBe("c-shared");
  });

  it("leaves out a shared thread its owner archived", async () => {
    shared = [
      conversation("c-live", "Their live plan"),
      { ...conversation("c-old", "Their old plan"), is_archived: true },
    ];
    mount();
    await screen.findAllByText("Their live plan");

    expect(within(list()).queryByText("Their old plan")).toBeNull();
  });

  it("leaves the shared heading out of the archive and out of an agent filter", async () => {
    shared = [conversation("c-shared", "Their pricing plan")];
    urlParams = new URLSearchParams("view=archived");
    mount();
    await screen.findAllByText("Quarterly numbers");

    expect(screen.queryByText("Their pricing plan")).toBeNull();
    expect(vi.mocked(apiClient.get).mock.calls.map(([path]) => path)).not.toContain(
      "/conversations/shared-with-me?skip=0&limit=50&include_archived=false",
    );
  });

  it("keeps one run, without days, in an order that is not by date", async () => {
    urlParams = new URLSearchParams("sort=title:asc");
    serve([
      { ...conversation("c-1", "Alpha"), updated_at: new Date().toISOString() },
    ] as unknown as ReturnType<typeof conversation>[]);
    mount();
    await screen.findAllByText("Alpha");

    expect(within(list()).queryByText("Today")).toBeNull();
  });

  it("keeps the settled chat list in place while opening a conversation", async () => {
    serve([conversation("c-1", "New chat history")]);
    const messages = Promise.withResolvers<{ items: never[]; total: number }>();
    const get = vi.mocked(apiClient.get).getMockImplementation()!;
    vi.mocked(apiClient.get).mockImplementation((path, options) =>
      path.startsWith("/conversations/c-1/messages") ? messages.promise : get(path, options),
    );
    mount();
    const title = await within(list()).findByText("New chat history");
    await userEvent.click(title);

    expect(useConversationStore.getState().isLoading).toBe(true);
    expect(title).toBeInTheDocument();
    await act(async () => messages.resolve({ items: [], total: 0 }));
    expect(useConversationStore.getState().isLoading).toBe(false);
  });

  it("distinguishes an empty deployment from an empty filter", async () => {
    serve([]);
    mount();

    expect(await screen.findAllByText("No conversations yet")).not.toHaveLength(0);
    expect(screen.queryByText("Nothing matches")).not.toBeInTheDocument();
  });

  it("offers a way out of a filter that matches nothing", async () => {
    urlParams = new URLSearchParams("agent=a-1");
    serve([]);
    mount();
    await screen.findAllByText("Nothing matches");

    serve([conversation("c-1", "Quarterly numbers")]);
    await userEvent.click(within(list()).getAllByRole("button", { name: "Clear filters" })[0]!);

    expect((await screen.findAllByText("Quarterly numbers"))[0]).toBeVisible();
    await waitFor(() => expect(window.location.search).not.toContain("agent="));
  });

  it("says the archive is empty rather than that nothing matched", async () => {
    serve([]);
    mount();

    await userEvent.click(within(list()).getByRole("button", { name: "Filter and sort" }));
    await userEvent.click(screen.getByRole("radio", { name: "Archived" }));

    expect((await screen.findAllByText("No archived conversations"))[0]).toBeVisible();
    await waitFor(() => expect(listRequests().at(-1)).toContain("archived_only=true"));
  });
});

/**
 * The sidebar as a 48px rail.
 *
 * It carried the whole list with the titles taken away, so every row was the same
 * face. It keeps the list's search and board, and a face only for a chat that wants
 * the reader: an unseen answer, a run still working, or one waiting on them.
 */
describe("the collapsed rail", () => {
  /** Mount, collapse the desktop sidebar, and hand back the rail. */
  async function collapse(): Promise<HTMLElement> {
    mount();
    await screen.findAllByRole("button", { name: "Collapse conversations sidebar" });
    await userEvent.click(
      within(list()).getByRole("button", { name: "Collapse conversations sidebar" }),
    );
    // The chevron sits in the rail's header, one level under the rail itself.
    return screen.getByRole("button", { name: "Expand conversations sidebar" }).parentElement!
      .parentElement as HTMLElement;
  }

  it("slides between the rail and the column only when somebody folds or opens it", async () => {
    mount();
    await screen.findAllByRole("button", { name: "Collapse conversations sidebar" });
    expect(document.querySelector(".chat-list-open, .chat-list-fold")).toBeNull();

    await userEvent.click(
      within(list()).getByRole("button", { name: "Collapse conversations sidebar" }),
    );
    expect(document.querySelector('[data-conversation-sidebar="collapsed"]')).toHaveClass(
      "chat-list-fold",
    );

    await userEvent.click(screen.getByRole("button", { name: "Expand conversations sidebar" }));
    expect(document.querySelector('[data-conversation-sidebar="workspace"]')).toHaveClass(
      "chat-list-open",
    );
  });

  it("offers only a new chat over the faces, with search and the board left to the open list", async () => {
    const rail = await collapse();

    expect(within(rail).getByRole("button", { name: "New chat" })).toBeInTheDocument();
    expect(within(rail).queryByRole("button", { name: "Search chats" })).toBeNull();
    expect(within(rail).queryByRole("link", { name: "Board" })).toBeNull();
    expect(within(rail).queryByRole("button", { name: "Filter and sort" })).toBeNull();
  });

  it("keeps earlier chats visible and reserves status marks for chats that need them", async () => {
    serve([
      { ...conversation("c-1", "Refund policy"), unread: true } as never,
      { ...conversation("c-2", "Quarterly numbers"), running_run_ids: ["r-1"] } as never,
      conversation("c-3", "Old notes"),
    ]);

    const rail = await collapse();

    const refund = await within(rail).findByRole("button", { name: "Refund policy" });
    expect(within(refund).getByRole("status", { name: "New answer" })).toBeInTheDocument();
    const numbers = within(rail).getByRole("button", { name: "Quarterly numbers" });
    expect(within(numbers).getByRole("status", { name: "Working" })).toBeInTheDocument();
    const older = within(rail).getByRole("button", { name: "Old notes" });
    expect(within(older).queryByRole("status")).toBeNull();
    await userEvent.click(older);
    await waitFor(() => expect(older).toHaveAttribute("aria-current", "true"));
  });

  it("uses the listed faces and reserves an unbranded avatar slot for an unknown participant", async () => {
    serve([
      {
        ...conversation("c-1", "Research notes"),
        agents: [
          { id: "researcher", slug: "researcher", name: "Researcher", has_avatar: true },
          { id: "writer", slug: "writer", name: "Writer", has_avatar: false },
        ],
        coding_agents: ["codex"],
      },
      conversation("c-2", "General notes"),
    ]);
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });

    const rail = await collapse();
    const research = await within(rail).findByRole("button", { name: "Research notes" });
    expect(
      Array.from(research.querySelectorAll("[data-agent-avatar]"), (face) =>
        face.getAttribute("data-agent-avatar"),
      ),
    ).toEqual(["researcher", "writer"]);
    expect(within(research).getByRole("img", { name: "Codex" })).toBeVisible();
    const general = within(rail).getByRole("button", { name: "General notes" });
    expect(within(general).queryByTestId("brand-glyph")).toBeNull();
    expect(general.querySelector("[data-conversation-placeholder]")).toHaveClass(
      "size-9",
      "rounded-full",
    );
    expect(general.querySelector("[data-agent-avatar]")).toBeNull();

    await userEvent.click(
      within(rail).getByRole("button", { name: "Expand conversations sidebar" }),
    );
    const expanded = within(list()).getByRole("button", { name: "General notes" });
    expect(expanded.parentElement?.querySelector('[data-testid="brand-glyph"]')).toBeNull();
    expect(expanded.parentElement?.querySelector("[data-conversation-placeholder]")).toHaveClass(
      "size-7",
      "rounded-full",
    );
  });

  it("shows a shared chat with a new answer too", async () => {
    shared = [{ ...conversation("c-shared", "Their pricing plan"), unread: true } as never];

    const rail = await collapse();

    expect(await within(rail).findByRole("button", { name: "Their pricing plan" })).toBeVisible();
  });

  it("opens a chat from the rail", async () => {
    serve([{ ...conversation("c-2", "Refund policy"), unread: true } as never]);
    const rail = await collapse();

    await userEvent.click(await within(rail).findByRole("button", { name: "Refund policy" }));

    await waitFor(() => expect(useConversationStore.getState().currentConversationId).toBe("c-2"));
  });

  it("names an untitled chat rather than showing a blank button", async () => {
    serve([{ ...conversation("c-1", ""), title: undefined, unread: true } as never]);

    const rail = await collapse();

    expect(await within(rail).findByRole("button", { name: "New conversation" })).toBeVisible();
  });
});

describe("the icons over the list", () => {
  it("starts a chat from the pen, with no menu under it", async () => {
    mount();
    await screen.findAllByText("Quarterly numbers");

    await userEvent.click(within(list()).getByRole("button", { name: "New chat" }));

    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("searches the server from a window, and opens the pick", async () => {
    mount();
    await screen.findAllByText("Quarterly numbers");

    await userEvent.click(within(list()).getByRole("button", { name: "Search chats" }));
    const dialog = await screen.findByRole("dialog", { name: "Search chats" });
    expect(within(dialog).getByText("Search chat titles and messages.")).toBeVisible();

    serve([conversation("c-9", "Refund policy")]);
    await userEvent.type(within(dialog).getByRole("combobox"), "refund");
    await waitFor(() => expect(listRequests().at(-1)).toContain("search=refund"));
    await userEvent.click(await within(dialog).findByRole("option", { name: /Refund policy/ }));

    await waitFor(() => expect(useConversationStore.getState().currentConversationId).toBe("c-9"));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("says when nothing matches the search", async () => {
    mount();
    await screen.findAllByText("Quarterly numbers");
    await userEvent.click(within(list()).getByRole("button", { name: "Search chats" }));
    const dialog = await screen.findByRole("dialog", { name: "Search chats" });

    serve([]);
    await userEvent.type(within(dialog).getByRole("combobox"), "nothing");

    expect(await within(dialog).findByText("No chat matches.")).toBeVisible();
  });
});

describe("the favourites band", () => {
  /**
   * The server puts the starred threads first - it has to, because the list is
   * paged - so what the sidebar owns is reading that run off the front and
   * heading it. A filter over the page would be a different feature: it would
   * find only the favourites that happened to be on the page already (#929).
   */
  it("heads the starred run and leaves the rest unheaded", async () => {
    serve([
      conversation("c-1", "Rota cover", true),
      conversation("c-2", "Refund policy"),
      conversation("c-3", "Quarterly numbers"),
    ]);
    mount();

    const heading = await within(list()).findByText("Favourites");
    expect(heading).toBeVisible();
    // One band heading, not two: the rest of the list keeps the count it always
    // had, and "Everything else" would be a label on the absence of a label.
    expect(within(list()).getAllByText("Favourites")).toHaveLength(1);
  });

  it("says nothing about favourites when there are none", async () => {
    serve([conversation("c-1", "Refund policy")]);
    mount();

    expect(await within(list()).findByText("Refund policy")).toBeVisible();
    expect(within(list()).queryByText("Favourites")).toBeNull();
  });

  it("stars a thread from the menu, which is the only place it is offered", async () => {
    // There is no star button on an unstarred row any more. It was a second
    // control for what this menu already does, and an `opacity-0` button still
    // takes its width - so every title in the list was eight characters
    // shorter to show a duplicate nobody was looking at.
    serve([conversation("c-1", "Refund policy")]);
    vi.mocked(apiClient.post).mockResolvedValue({});
    mount();
    await within(list()).findByText("Refund policy");

    expect(screen.queryByRole("menuitem", { name: "Favourite" })).toBeNull();

    await userEvent.click(within(list()).getByRole("button", { name: "Conversation actions" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Favourite" }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/conversations/c-1/favourite", {}),
    );
  });

  it("offers no share on a project's chat - the project decides who reads it", async () => {
    serve([
      { ...conversation("c-1", "Launch plan"), project_id: "p-1" },
      conversation("c-2", "My notes"),
    ] as ReturnType<typeof conversation>[]);
    mount();
    await within(list()).findByText("Launch plan");

    const [inProject, ownChat] = within(list()).getAllByRole("button", {
      name: "Conversation actions",
    });
    await userEvent.click(inProject!);
    expect(screen.queryByRole("menuitem", { name: "Share" })).toBeNull();
    await userEvent.keyboard("{Escape}");
    await userEvent.click(ownChat!);
    expect(screen.getByRole("menuitem", { name: "Share" })).toBeInTheDocument();
  });

  it.each([
    { view: "active", archived: false, archiveAction: "Archive" },
    { view: "archived", archived: true, archiveAction: "Restore" },
  ])(
    "limits management of $view project chats to their starter",
    async ({ view, archived, archiveAction }) => {
      useAuthStore.setState({ user: { id: "reader" } as User });
      useChatListPreferencesStore.setState({ groupedByUser: { reader: false } });
      urlParams = new URLSearchParams({ view });
      const rows: Conversation[] = [
        { ...conversation("theirs", "Their plan"), user_id: "starter" },
        { ...conversation("mine", "My plan"), user_id: "reader" },
      ].map((row) => ({ ...row, project_id: "p-1", is_archived: archived }));
      serve(rows);
      vi.mocked(apiClient.delete).mockResolvedValue(undefined);
      mount();

      const theirTitle = await within(list()).findByRole("button", { name: "Their plan" });
      const theirRow = theirTitle.closest<HTMLElement>("[data-conversation-layout]")!;
      await userEvent.click(within(theirRow).getByRole("button", { name: "Conversation actions" }));
      const theirMenu = within(screen.getByRole("menu"));
      expect(theirMenu.getByRole("menuitem", { name: "Favourite" })).toBeVisible();
      expect(theirMenu.queryByRole("menuitem", { name: "Rename" })).toBeNull();
      expect(theirMenu.queryByRole("menuitem", { name: archiveAction })).toBeNull();
      expect(theirMenu.queryByRole("menuitem", { name: "Delete" })).toBeNull();
      expect(theirMenu.queryByRole("menuitem", { name: "Remove from my chats" })).toBeNull();
      await userEvent.keyboard("{Escape}");

      await userEvent.click(theirTitle);
      await waitFor(() =>
        expect(useConversationStore.getState().currentConversationId).toBe("theirs"),
      );
      expect(apiClient.get).toHaveBeenCalledWith(
        "/conversations/theirs/messages?latest=true&limit=101",
        expect.anything(),
      );

      const myTitle = within(list()).getByRole("button", { name: "My plan" });
      const myRow = myTitle.closest<HTMLElement>("[data-conversation-layout]")!;
      await userEvent.click(within(myRow).getByRole("button", { name: "Conversation actions" }));
      const myMenu = within(screen.getByRole("menu"));
      expect(myMenu.getByRole("menuitem", { name: "Rename" })).toBeVisible();
      expect(myMenu.getByRole("menuitem", { name: archiveAction })).toBeVisible();
      await userEvent.click(myMenu.getByRole("menuitem", { name: "Delete" }));
      // Held where the row was, and only then sent.
      const undo = await within(list()).findByRole("button", { name: /My plan deleted/ });
      expect(apiClient.delete).not.toHaveBeenCalled();
      await userEvent.click(undo);
      expect(within(list()).getByRole("button", { name: "My plan" })).toBeVisible();
      act(() => useRemovalStore.getState().flush());
      expect(apiClient.delete).not.toHaveBeenCalled();

      await userEvent.click(within(myRow).getByRole("button", { name: "Conversation actions" }));
      await userEvent.click(screen.getByRole("menuitem", { name: "Delete" }));
      await act(async () => useRemovalStore.getState().flush());
      expect(apiClient.delete).toHaveBeenCalledWith("/conversations/mine");
    },
  );

  it("draws no star on a starred row, since the band it sits in says so", async () => {
    serve([conversation("c-1", "Rota cover", true)]);
    mount();
    await within(list()).findByText("Rota cover");

    expect(within(list()).getByText("Favourites")).toBeInTheDocument();
    expect(within(list()).queryByRole("button", { name: "Remove from favourites" })).toBeNull();
  });

  it("removes a favourite from the row's menu", async () => {
    serve([conversation("c-1", "Rota cover", true)]);
    vi.mocked(apiClient.delete).mockResolvedValue({});
    mount();
    await within(list()).findByText("Rota cover");

    await userEvent.click(within(list()).getByRole("button", { name: "Conversation actions" }));
    await userEvent.click(screen.getByRole("menuitem", { name: /Remove from favourites/ }));

    await waitFor(() =>
      expect(apiClient.delete).toHaveBeenCalledWith("/conversations/c-1/favourite"),
    );
  });

  it("folds a band to its heading, saying how many it holds", async () => {
    serve([conversation("c-1", "Rota cover", true), conversation("c-2", "Shift swap", true)]);
    mount();
    await within(list()).findByText("Rota cover");

    await userEvent.click(within(list()).getByRole("button", { name: /Favourites/ }));
    expect(within(list()).queryByRole("button", { name: "Rota cover" })).toBeNull();
    expect(within(list()).getByRole("button", { name: /Favourites/ })).toHaveTextContent("2");

    await userEvent.click(within(list()).getByRole("button", { name: /Favourites/ }));
    expect(within(list()).getByText("Rota cover")).toBeInTheDocument();
  });

  it("asks for the next page while the list does not fill the column", async () => {
    // Folded bands leave nothing to scroll, and scrolling was the only thing
    // that asked for more - so Yesterday never arrived.
    serve(Array.from({ length: 30 }, (_, i) => conversation(`c-${i}`, `Thread ${i}`)));
    mount();
    await within(list()).findByText("Thread 0");

    await waitFor(() => expect(listRequests().some((path) => path.includes("skip=30"))).toBe(true));
  });

  it("keeps a short list open, older bands and all", async () => {
    // Nothing from the last two days and eight older threads: the list used to
    // open onto "Previous 30 days" and "Older", both folded, and no thread.
    const old = (id: string, days: number) => ({
      ...conversation(id, `Thread ${id}`),
      updated_at: new Date(Date.now() - days * 86_400_000).toISOString(),
    });
    serve([old("a", 10), old("b", 12), old("c", 90)] as unknown as ReturnType<
      typeof conversation
    >[]);
    mount();

    expect(await within(list()).findByText("Thread a")).toBeVisible();
    expect(within(list()).getByText("Thread c")).toBeVisible();
  });

  it("folds the older bands on a long list, but never the newest band", async () => {
    const old = (id: string, days: number) => ({
      ...conversation(id, `Thread ${id}`),
      updated_at: new Date(Date.now() - days * 86_400_000).toISOString(),
    });
    serve(
      Array.from({ length: 25 }, (_, i) => old(`m${i}`, i < 5 ? 10 : 90)) as unknown as ReturnType<
        typeof conversation
      >[],
    );
    mount();

    // The newest band - Previous 30 days here - stays open; Older folds.
    expect(await within(list()).findByText("Thread m0")).toBeVisible();
    expect(within(list()).queryByRole("button", { name: "Thread m10" })).toBeNull();
    expect(within(list()).getByRole("button", { name: /Older/ })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
  });

  it("preserves an explicit fold even when the active conversation lands there", async () => {
    useChatBandsStore.setState({ folded: ["today"], opened: [] });
    useConversationStore.getState().setCurrentConversationId("c-1");
    serve([
      { ...conversation("c-1", "Just started"), updated_at: new Date().toISOString() },
    ] as unknown as ReturnType<typeof conversation>[]);
    mount();
    const today = await within(list()).findByRole("button", { name: /Today/ });
    expect(today).toHaveAttribute("aria-expanded", "false");
    expect(useChatBandsStore.getState().folded).toEqual(["today"]);
    expect(within(list()).queryByRole("button", { name: "Just started" })).toBeNull();
    await userEvent.click(today);
    expect(within(list()).getByText("Just started")).toBeVisible();
  });

  it("leads with the threads holding an answer not yet seen", async () => {
    serve([
      conversation("c-1", "Starred and new", true),
      { ...conversation("c-2", "New answer"), unread: true },
      { ...conversation("c-3", "Starred and new too", true), unread: true },
    ] as unknown as ReturnType<typeof conversation>[]);
    mount();
    await within(list()).findByText("New answer");

    const headings = within(list())
      .getAllByText(/^(Unread|Favourites)$/)
      .map((heading) => heading.textContent);
    expect(headings).toEqual(["Unread", "Favourites"]);
  });

  it("does not band the archive, where a star still exists but has no band", async () => {
    // A star survives archiving - the thread is still one somebody cares about
    // - but the band is the active list's. The server stops ordering by it, so
    // the sidebar must stop heading it.
    urlParams = new URLSearchParams("view=archived");
    serve([conversation("c-1", "Rota cover", true)]);
    mount();

    expect(await within(list()).findByText("Rota cover")).toBeVisible();
    expect(within(list()).queryByText("Favourites")).toBeNull();
  });
});

describe("conversations opened over the API (#2122)", () => {
  it("leaves them out by default, and labels them once shown", async () => {
    serve([
      { ...conversation("c-api", "Nightly report"), origin: "api" } as ReturnType<
        typeof conversation
      >,
    ]);
    mount();

    await waitFor(() => expect(listRequests().at(-1)).toContain("hide_api=true"));
    await userEvent.click(await within(list()).findByRole("button", { name: "Filter and sort" }));
    const hide = screen.getByRole("switch", { name: "Hide chats opened over the API" });
    expect(hide).toBeChecked();
    await userEvent.click(hide);

    await waitFor(() => expect(listRequests().at(-1)).not.toContain("hide_api"));
    expect(window.location.search).toContain("api=show");
    expect(within(list()).getByText("API")).toBeInTheDocument();
  });

  it("goes back to hiding them when the filters are cleared", async () => {
    urlParams = new URLSearchParams("api=show&agent=a-1");
    serve([]);
    mount();

    await waitFor(() => expect(listRequests().at(-1)).not.toContain("hide_api"));
    await userEvent.click(await within(list()).findByRole("button", { name: /clear/i }));

    await waitFor(() => expect(listRequests().at(-1)).toContain("hide_api=true"));
  });
});

describe("who a row is with", () => {
  it.each(["answerer=agenticos", "agent=agenticos"])(
    "shows all agents when a link addresses AgenticOS using %s",
    async (query) => {
      urlParams = new URLSearchParams(query);
      mount();
      expect(await within(list()).findByText("Quarterly numbers")).toBeVisible();
      await userEvent.click(within(list()).getByRole("button", { name: "Filter and sort" }));
      expect(screen.getByRole("combobox", { name: "Agent" })).toHaveTextContent("All agents");
    },
  );

  it("replaces the placeholder only when the conversation reports who answered", async () => {
    const { client } = mount();

    const chat = await within(list()).findByRole("button", { name: "Quarterly numbers" });
    const row = chat.parentElement;
    expect(row?.querySelector("[data-conversation-placeholder]")).toBeVisible();
    expect(row?.querySelector('[data-testid="brand-glyph"]')).toBeNull();
    await userEvent.click(chat);
    await waitFor(() => expect(chat).toHaveAttribute("aria-current", "page"));
    act(() => useAgentSelectionStore.setState({ selectedAgentId: "a-1" }));

    expect(row?.querySelector("[data-conversation-placeholder]")).toBeVisible();
    expect(row?.querySelector('[data-testid="brand-glyph"]')).toBeNull();
    expect(row?.querySelector("[data-agent-avatar]")).toBeNull();
    expect(row).not.toHaveTextContent("Analyst");

    serve([
      {
        ...conversation("c-1", "Quarterly numbers"),
        agents: [{ id: "a-2", slug: "writer", name: "Writer", has_avatar: false }],
      },
    ]);
    await act(() => client.invalidateQueries());
    await waitFor(() => expect(row?.querySelector('[data-agent-avatar="a-2"]')).toBeVisible());
    expect(row?.querySelector("[data-conversation-placeholder]")).toBeNull();
    expect(row).toHaveTextContent("Writer");
  });
});

it("lets the chat header drag the desktop window while keeping its actions accessible", async () => {
  mount();
  await screen.findAllByText("Quarterly numbers");
  const header = within(list()).getByRole("heading", { name: "Chats" }).parentElement;
  expect(header).toHaveAttribute("data-tauri-drag-region", "deep");
  await userEvent.click(within(list()).getByRole("button", { name: "Search chats" }));
  expect(await screen.findByRole("dialog", { name: "Search chats" })).toBeVisible();
});

it("shows the coding harness kept by the list API after reopening the sidebar", async () => {
  const saved: Conversation = {
    ...conversation("coding-history", "Landing page"),
    agents: [{ id: "assistant", slug: "assistant", name: "AgenticOS", has_avatar: false }],
    coding_agents: ["claude_code"],
  };
  serve([saved]);
  const view = mount();
  expect(await screen.findByText(/AgenticOS · Claude Code/)).toBeVisible();
  view.unmount();
  mount();
  expect(await screen.findByText(/AgenticOS · Claude Code/)).toBeVisible();
});

it("shows a failed shared list and retries without hiding the reader's own conversations", async () => {
  const user = userEvent.setup();
  const own = conversation("own", "My working notes");
  vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
    if (path.startsWith("/conversations/shared-with-me")) throw new Error("Offline");
    if (path === "/orgs") return { items: [{ id: "fallback", is_personal: true }], total: 1 };
    return { items: [own], total: 1 };
  });
  mount();
  expect(
    await within(list()).findByText("Shared conversations could not be loaded."),
  ).toBeVisible();
  expect(within(list()).getByText("My working notes")).toBeVisible();
  shared = [conversation("shared-recovered", "Team notes")];
  serve([own]);
  await user.click(within(list()).getByRole("button", { name: "Retry shared conversations" }));
  expect(await within(list()).findByText("Team notes")).toBeVisible();
  expect(
    within(list()).queryByText("Shared conversations could not be loaded."),
  ).not.toBeInTheDocument();
});

it("lets a reader favourite and unfavourite a shared conversation", async () => {
  shared = [conversation("shared-favourite", "Team pricing")];
  serve([]);
  vi.mocked(apiClient.post).mockImplementation(async () => {
    shared = [{ ...shared[0]!, is_favourite: true }];
  });
  vi.mocked(apiClient.delete).mockImplementation(async () => {
    shared = [{ ...shared[0]!, is_favourite: false }];
  });
  mount();
  await within(list()).findByText("Team pricing");
  const row = () => within(list()).getByText("Team pricing").closest(".group") as HTMLElement;
  await userEvent.click(within(row()).getByRole("button", { name: "Conversation actions" }));
  await userEvent.click(screen.getByRole("menuitem", { name: "Favourite" }));
  await waitFor(() =>
    expect(apiClient.post).toHaveBeenCalledWith("/conversations/shared-favourite/favourite", {}),
  );
  await userEvent.click(within(row()).getByRole("button", { name: "Conversation actions" }));
  await userEvent.click(await screen.findByRole("menuitem", { name: "Remove from favourites" }));
  await waitFor(() =>
    expect(apiClient.delete).toHaveBeenCalledWith("/conversations/shared-favourite/favourite"),
  );
});

it("lists a shared channel thread once even when channel participation also lists it", async () => {
  const row = conversation("shared-channel", "Shared channel planning");
  shared = [row];
  serve([row]);
  mount();
  await within(list()).findByText("Shared with you");
  expect(within(list()).getAllByText("Shared channel planning")).toHaveLength(1);
});

it("uses the usual favourite band for a starred shared thread while retaining its reader menu", async () => {
  shared = [conversation("shared-starred", "Shared favourite", true)];
  serve([]);
  mount();
  expect(await within(list()).findByRole("button", { name: "Favourites" })).toBeVisible();
  const row = within(list()).getByText("Shared favourite").closest(".group") as HTMLElement;
  await userEvent.click(within(row).getByRole("button", { name: "Conversation actions" }));
  expect(screen.getByRole("menuitem", { name: "Remove from my chats" })).toBeVisible();
  expect(screen.queryByRole("menuitem", { name: "Rename" })).not.toBeInTheDocument();
});

it("opens a conversation from its keyboard target and marks the current row", async () => {
  mount();
  const row = await within(list()).findByRole("button", { name: "Quarterly numbers" });
  row.focus();
  await userEvent.keyboard("{Enter}");
  await waitFor(() => expect(useConversationStore.getState().currentConversationId).toBe("c-1"));
  expect(row).toHaveAttribute("aria-current", "page");
  expect(within(list()).getByRole("button", { name: "Filter and sort" })).toBeVisible();
});

describe("sidebar layout previews", () => {
  it.each(["compact", "comfortable", "workspace"])(
    "keeps actions and active chat in the %s preview",
    async (layout) => {
      serve([
        {
          ...conversation("c-1", "Quarterly numbers"),
          agents: [{ id: "a-1", slug: "analyst", name: "Analyst", has_avatar: false }],
        },
      ]);
      urlParams = new URLSearchParams(`sidebar=${layout}&id=c-1`);
      useConversationStore.getState().setCurrentConversationId("c-1");
      mount();
      const row = await within(list()).findByRole("button", { name: /^Quarterly numbers$/ });
      expect(list()).toHaveAttribute("data-conversation-sidebar", layout);
      expect(row).toHaveAttribute("aria-current", "page");
      expect(row.closest("[data-conversation-layout]")).toHaveAttribute(
        "data-conversation-layout",
        layout,
      );
      expect(
        within(list()).getByRole("button", { name: "Conversation actions" }),
      ).toBeInTheDocument();
      expect(list().querySelector("[data-agent-avatar]") !== null).toBe(layout !== "compact");
    },
  );
  it.each(["", "sidebar=unknown"])("uses the project layout by default for %j", async (query) => {
    urlParams = new URLSearchParams(query);
    mount();
    await within(list()).findByRole("button", { name: /^Quarterly numbers$/ });
    expect(list()).toHaveAttribute("data-conversation-sidebar", "workspace");
  });
});

describe("the list's default fold", () => {
  it("opens on the list until the reader folds it, and remembers each choice", async () => {
    useChatListPreferencesStore.setState({ expandedByUser: {} });
    const view = mount();
    const collapse = await screen.findByRole("button", { name: "Collapse conversations sidebar" });
    expect(screen.queryByRole("button", { name: "Expand conversations sidebar" })).toBeNull();

    await userEvent.click(collapse);
    expect(
      await screen.findByRole("button", { name: "Expand conversations sidebar" }),
    ).toBeVisible();
    view.unmount();
    mount();
    await screen.findByRole("button", { name: "Expand conversations sidebar" });

    await userEvent.click(screen.getByRole("button", { name: "Expand conversations sidebar" }));
    expect(useChatListPreferencesStore.getState().expandedByUser[""]).toBe(true);
  });
});

describe("preserving the conversation list while switching workspace panels", () => {
  it.each([1100, 1500])("preserves manual expansion and collapse at %s px", async (width) => {
    const bounds = vi
      .spyOn(Element.prototype, "getBoundingClientRect")
      .mockReturnValue(new DOMRect(0, 0, width, 800));
    try {
      mount(true);
      await screen.findByRole("button", { name: "Collapse conversations sidebar" });
      for (const panel of ["Browser", "Desktop", "Files"]) {
        await userEvent.click(screen.getByRole("button", { name: `Open test ${panel}` }));
        expect(
          screen.getByRole("button", { name: "Collapse conversations sidebar" }),
        ).toBeVisible();
      }
      await userEvent.click(screen.getByRole("button", { name: "Collapse conversations sidebar" }));
      for (const panel of ["Browser", "Desktop", "Files"]) {
        await userEvent.click(screen.getByRole("button", { name: `Open test ${panel}` }));
        expect(screen.getByRole("button", { name: "Expand conversations sidebar" })).toBeVisible();
      }
      await userEvent.click(screen.getByRole("button", { name: "Close test workspace" }));
      expect(screen.getByRole("button", { name: "Expand conversations sidebar" })).toBeVisible();
      await userEvent.click(screen.getByRole("button", { name: "Expand conversations sidebar" }));
      act(() => useSourcesPanelStore.getState().open([]));
      expect(screen.getByRole("button", { name: "Collapse conversations sidebar" })).toBeVisible();
      act(() => useSourcesPanelStore.getState().close());
      expect(screen.getByRole("button", { name: "Collapse conversations sidebar" })).toBeVisible();
    } finally {
      bounds.mockRestore();
    }
  });

  it("keeps the phone drawer state independent of workspace navigation", async () => {
    const previousWidth = window.innerWidth;
    Object.defineProperty(window, "innerWidth", { configurable: true, value: 393 });
    try {
      mount(true);
      await screen.findByRole("button", { name: "Collapse conversations sidebar" });
      act(() => useChatSidebarStore.getState().open());
      const workspace = workspaceForTest;
      if (workspace === null) throw new Error("The test workspace was not mounted");
      for (const panel of ["browser", "desktop", "files"] as const) {
        act(() => workspace.openPanel(panel));
        expect(useChatSidebarStore.getState().isOpen).toBe(true);
      }
    } finally {
      Object.defineProperty(window, "innerWidth", { configurable: true, value: previousWidth });
      act(() => useChatSidebarStore.getState().close());
    }
  });
});

it.each([
  { locale: "en", messages: en, label: "Conversation title" },
  { locale: "pl", messages: pl, label: "Tytuł rozmowy" },
  { locale: "de", messages: de, label: de.chat.conversationTitle },
  { locale: "tr", messages: tr, label: "Sohbet başlığı" },
])(
  "resolves the rename field label from the actual $locale catalog",
  ({ locale, messages, label }) => {
    const t = createTranslator({
      locale,
      messages,
      namespace: "chat",
      onError: (error) => {
        throw error;
      },
    });
    expect(t("conversationTitle")).toBe(label);
  },
);

describe("one mobile conversation surface", () => {
  it("keeps search and a new chat visible and puts the board and filters under options", async () => {
    const user = userEvent.setup();
    useConversationStore.getState().setCurrentConversationId("c-1");
    act(() => useChatSidebarStore.getState().open());
    mount();
    const sheet = within(screen.getByRole("dialog", { name: "Chats" }));
    await sheet.findByText("Quarterly numbers");
    expect(sheet.getByRole("button", { name: "Search chats" })).toHaveTextContent("Search chats");
    const newChat = sheet.getByRole("button", { name: "New chat" });
    expect(newChat).toHaveTextContent("New chat");
    expect(sheet.queryByRole("link", { name: "Board" })).not.toBeInTheDocument();
    expect(sheet.queryByRole("button", { name: "Filter and sort" })).not.toBeInTheDocument();

    const options = sheet.getByRole("button", { name: "Chat list options" });
    options.focus();
    await user.keyboard("{Enter}");
    const popover = within(await screen.findByRole("dialog", { name: "Chat list options" }));
    expect(popover.getByRole("link", { name: "Board" })).toHaveAttribute("href", "/chat/board");
    expect(popover.getByRole("combobox", { name: "Sort" })).toBeVisible();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(options).toHaveFocus());

    await user.click(newChat);
    expect(screen.queryByRole("dialog", { name: "Chats" })).not.toBeInTheDocument();
    expect(useConversationStore.getState().currentConversationId).toBeNull();
  });

  it("replaces the list with sharing and restores the invoking action without a write", async () => {
    const user = userEvent.setup();
    act(() => useChatSidebarStore.getState().open());
    mount();
    const sheet = screen.getByRole("dialog", { name: "Chats" });
    await within(sheet).findByText("Quarterly numbers");
    const scroller = sheet.querySelector<HTMLDivElement>(".overflow-y-auto");
    if (!scroller) throw new Error("Conversation scroller missing");
    scroller.scrollTop = 120;
    fireEvent.scroll(scroller);
    await user.click(within(sheet).getByRole("button", { name: "Conversation actions" }));
    await user.click(screen.getByRole("menuitem", { name: "Share" }));
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
    expect(within(sheet).getByRole("heading", { name: "Share conversation" })).toBeVisible();
    await user.click(within(sheet).getByRole("button", { name: "Back" }));
    expect(within(sheet).getByRole("button", { name: "Conversation actions" })).toHaveFocus();
    expect(sheet.querySelector<HTMLDivElement>(".overflow-y-auto")?.scrollTop).toBe(120);
    expect(apiClient.post).not.toHaveBeenCalled();
    expect(apiClient.patch).not.toHaveBeenCalled();
  });

  it("edits a title inside the existing sheet and cancels without a write", async () => {
    const user = userEvent.setup();
    act(() => useChatSidebarStore.getState().open());
    mount();
    const sheet = screen.getByRole("dialog", { name: "Chats" });
    await within(sheet).findByText("Quarterly numbers");
    await user.click(within(sheet).getByRole("button", { name: "Conversation actions" }));
    await user.click(screen.getByRole("menuitem", { name: "Rename" }));
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
    const field = within(sheet).getByRole("textbox", { name: "Rename" });
    await waitFor(() => expect(field).toHaveFocus());
    await user.clear(field);
    await user.type(field, "Unsaved title");
    await user.keyboard("{Escape}");
    expect(apiClient.patch).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog", { name: "Chats" })).toBeVisible();
    expect(within(sheet).getByRole("button", { name: "Conversation actions" })).toHaveFocus();
    expect(within(sheet).getByText("Quarterly numbers")).toBeVisible();
  });

  it("replaces the list with search and returns without stacked open dialogs", async () => {
    const user = userEvent.setup();
    act(() => useChatSidebarStore.getState().open());
    mount();
    const sheet = screen.getByRole("dialog", { name: "Chats" });
    await within(sheet).findByText("Quarterly numbers");
    await user.click(within(sheet).getByRole("button", { name: "Search chats" }));
    const search = await screen.findByRole("dialog", { name: "Search chats" });
    await waitFor(() => expect(within(search).getByRole("combobox")).toHaveFocus());
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
    expect(screen.queryByRole("dialog", { name: "Chats" })).not.toBeInTheDocument();
    await user.click(within(search).getByRole("button", { name: "Close" }));
    const returned = await screen.findByRole("dialog", { name: "Chats" });
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
    expect(within(returned).getByRole("button", { name: "Search chats" })).toHaveFocus();
  });
});

describe("a user-scoped flat recent list", () => {
  it("requests all project scopes without favourite pinning and draws one recency-ordered list", async () => {
    useAuthStore.setState({
      user: {
        id: "reader",
        email: "reader@example.com",
        is_active: true,
        created_at: "2026-01-01T00:00:00Z",
      },
    });
    serve([
      { ...conversation("old", "Old starred", true), updated_at: "2026-07-01T12:00:00Z" },
      {
        ...conversation("project", "Recent project"),
        project_id: "p1",
        updated_at: "2026-07-03T12:00:00Z",
      },
      { ...conversation("middle", "Middle chat"), updated_at: "2026-07-02T12:00:00Z" },
    ]);
    const mounted = mount();
    await userEvent.click(within(list()).getByRole("button", { name: "Filter and sort" }));
    expect(screen.getByRole("switch", { name: "Group chats by project" })).toBeChecked();
    await userEvent.click(screen.getByRole("switch", { name: "Group chats by project" }));
    await waitFor(() =>
      expect(
        listRequests().some(
          (path) => path.includes("favourites_first=false") && !path.includes("project_scope="),
        ),
      ).toBe(true),
    );
    await within(list()).findByText("Recent project");
    const titles = ["Old starred", "Recent project", "Middle chat"];
    const order = Array.from(list().querySelectorAll("[data-conversation-layout]")).map((row) =>
      titles.find((title) => row.textContent?.includes(title)),
    );
    expect(order).toEqual(["Recent project", "Middle chat", "Old starred"]);
    expect(within(list()).queryByText("Favourites")).not.toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Group chats by project" })).not.toBeChecked();
    mounted.unmount();
    mount();
    await userEvent.click(within(list()).getByRole("button", { name: "Filter and sort" }));
    expect(screen.getByRole("switch", { name: "Group chats by project" })).not.toBeChecked();
    await userEvent.click(screen.getByRole("switch", { name: "Group chats by project" }));
    expect(useChatListPreferencesStore.getState().groupedByUser.reader).toBe(true);
  });
});

it("opens an automatically collapsed list in a drawer and restores the list when space returns", async () => {
  const bounds = vi
    .spyOn(Element.prototype, "getBoundingClientRect")
    .mockReturnValue(new DOMRect(0, 0, 1340, 800));
  try {
    mount(true, true);
    await screen.findByRole("button", { name: "Collapse conversations sidebar" });
    await userEvent.click(screen.getByRole("button", { name: "Open test Browser" }));
    for (const panel of ["Desktop", "Files", "Browser"]) {
      await userEvent.click(screen.getByRole("button", { name: `Open test ${panel}` }));
      expect(screen.getByRole("button", { name: "Expand conversations sidebar" })).toBeVisible();
    }
    await userEvent.click(screen.getByRole("button", { name: "Expand conversations sidebar" }));
    const drawer = await screen.findByRole("dialog", { name: "Chats" });
    expect(within(drawer).getByText("Quarterly numbers")).toBeVisible();
    await userEvent.click(within(drawer).getByRole("button", { name: "Close" }));
    await userEvent.click(screen.getByRole("button", { name: "Close test workspace" }));
    expect(screen.getByRole("button", { name: "Collapse conversations sidebar" })).toBeVisible();
  } finally {
    bounds.mockRestore();
  }
});

it("keeps an unfinished rename when a resize automatically folds the list", async () => {
  let width = 1340;
  let resize = () => {};
  const bounds = vi
    .spyOn(Element.prototype, "getBoundingClientRect")
    .mockImplementation(() => new DOMRect(0, 0, width, 800));
  vi.stubGlobal(
    "ResizeObserver",
    class implements ResizeObserver {
      constructor(private readonly callback: ResizeObserverCallback) {}
      observe(target: Element) {
        if (target.hasAttribute("data-chat-shell")) resize = () => this.callback([], this);
      }
      unobserve() {}
      disconnect() {}
    },
  );
  try {
    vi.mocked(apiClient.patch).mockResolvedValue({});
    mount(true, true);
    await screen.findAllByText("Quarterly numbers");
    await userEvent.click(within(list()).getByRole("button", { name: "Conversation actions" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Rename" }));
    const dialog = screen.getByRole("dialog", { name: "Rename" });
    const field = within(dialog).getByDisplayValue("Quarterly numbers");
    await userEvent.clear(field);
    await userEvent.type(field, "Keep this draft");
    act(() => {
      width = 1000;
      resize();
    });
    expect(within(dialog).getByDisplayValue("Keep this draft")).toHaveFocus();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/conversations/c-1", {
        title: "Keep this draft",
      }),
    );
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Expand conversations sidebar" })).toHaveFocus(),
    );
  } finally {
    bounds.mockRestore();
    vi.unstubAllGlobals();
  }
});

describe("a chat's work status", () => {
  // The reader the list preferences above hold open.
  const ME = "reader";
  const chat = (id: string, title: string, status: Conversation["work_status"]) => ({
    ...conversation(id, title),
    user_id: ME,
    work_status: status,
  });

  beforeEach(() => {
    useAuthStore.setState({ user: { id: ME } as User });
  });
  afterEach(() => {
    urlParams = new URLSearchParams();
  });

  it("marks a row with its status and folds the finished ones into a Done band", async () => {
    serve([chat("c-1", "Offer letter", "in_progress"), chat("c-2", "Old invoice", "done")]);
    mount();

    expect(
      await within(list()).findByRole("img", { name: "Status: In progress" }),
    ).toBeInTheDocument();
    const band = within(list()).getByRole("button", { name: /Done/ });
    expect(band).toHaveAttribute("aria-expanded", "false");
    expect(band).toHaveTextContent("1");
    expect(within(list()).queryByRole("button", { name: "Old invoice" })).toBeNull();

    await userEvent.click(band);
    expect(within(list()).getByText("Old invoice")).toBeInTheDocument();
    // Open, the band keeps its count, and its rows carry no check of their own.
    expect(band).toHaveTextContent("1");
    expect(within(list()).queryByRole("img", { name: "Status: Done" })).toBeNull();
  });

  it("leaves a To do row unmarked, where a hollow circle read as a radio button", async () => {
    serve([chat("c-1", "Offer letter", "todo")]);
    mount();

    await within(list()).findByText("Offer letter");
    expect(within(list()).queryByRole("img", { name: "Status: To do" })).toBeNull();
  });

  it("sets the status from the row's menu", async () => {
    serve([chat("c-1", "Offer letter", null)]);
    vi.mocked(apiClient.patch).mockResolvedValue({});
    mount();
    await within(list()).findByText("Offer letter");

    await userEvent.click(within(list()).getByRole("button", { name: "Conversation actions" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Status" }));
    await userEvent.click(await screen.findByRole("menuitemradio", { name: "To do" }));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/conversations/c-1", { work_status: "todo" }),
    );
  });

  it("offers no status to a reader the chat was shared with to view", async () => {
    serve([]);
    shared = [
      { ...conversation("s-1", "Their plan"), user_id: "u-olga", share_permission: "view" },
    ];
    mount();
    await within(list()).findByText("Their plan");

    await userEvent.click(within(list()).getByRole("button", { name: "Conversation actions" }));
    expect(screen.queryByRole("menuitem", { name: "Status" })).toBeNull();
    shared = [];
  });

  it("lists only the status picked in the URL", async () => {
    urlParams = new URLSearchParams("status=in_progress");
    serve([chat("c-1", "Offer letter", "in_progress")]);
    mount();
    await within(list()).findByText("Offer letter");

    const lists = listRequests().filter((path) => path.startsWith("/conversations?"));
    expect(lists.length).toBeGreaterThan(0);
    expect(lists.every((path) => path.includes("work_status=in_progress"))).toBe(true);
    // The shared band would list every status, so it is not asked for under a filter.
    expect(
      vi
        .mocked(apiClient.get)
        .mock.calls.some(([path]) => String(path).startsWith("/conversations/shared-with-me")),
    ).toBe(false);
  });
});
