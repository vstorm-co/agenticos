import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { qk } from "@/lib/query-keys";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useAuthStore, useConversationStore, useOfflineStore } from "@/stores";
import type { User } from "@/types";
import { BACK_MS, OfflineBanner } from "./offline-banner";

const { available, keepConsoleCode, refreshOutboxCounts } = vi.hoisted(() => ({
  available: { value: true },
  keepConsoleCode: vi.fn(() => Promise.resolve()),
  refreshOutboxCounts: vi.fn(() => Promise.resolve()),
}));
vi.mock("@/lib/offline/device-cache", () => ({
  offlineAvailable: () => available.value,
  keepConsoleCode,
  refreshOutboxCounts,
}));

const route = vi.hoisted(() => ({ path: "/chat" }));
vi.mock("@/lib/locale-navigation", () => ({ usePathname: () => route.path }));

function goOffline(offline: boolean) {
  vi.spyOn(navigator, "onLine", "get").mockReturnValue(!offline);
  act(() => {
    window.dispatchEvent(new Event(offline ? "offline" : "online"));
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  available.value = true;
  route.path = "/chat";
  vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);
  useOfflineStore.getState().reset();
  useConversationStore.getState().reset();
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("OfflineBanner", () => {
  it("is nothing online with nothing waiting", () => {
    const { container } = render(<OfflineBanner />);

    expect(container).toBeEmptyDOMElement();
    expect(keepConsoleCode).toHaveBeenCalled();
    expect(refreshOutboxCounts).not.toHaveBeenCalled();
  });

  it("reads what waits in the outboxes once somebody is signed in", () => {
    useAuthStore.setState({ user: { id: "u-1" } as User });
    render(<OfflineBanner />);

    expect(refreshOutboxCounts).toHaveBeenCalled();
    useAuthStore.setState({ user: null });
  });

  it("says the network is gone", () => {
    render(<OfflineBanner />);
    goOffline(true);

    expect(screen.getByRole("status")).toHaveTextContent("You're offline.");
  });

  it("says since when the screen is a copy, and stops once the network is back", () => {
    render(<OfflineBanner />);
    goOffline(true);
    act(() => useOfflineStore.getState().servedFromDevice(new Date("2026-10-22T08:30:00")));
    expect(screen.getByRole("status")).toHaveTextContent("saved on this device");

    goOffline(false);
    expect(screen.getByRole("status")).toHaveTextContent("Back online.");
    expect(useOfflineStore.getState().savedAt).toBeNull();
  });

  it("says the server cannot be reached when the device has a network", () => {
    useOfflineStore.getState().servedFromDevice(new Date("2026-10-22T08:30:00"));
    render(<OfflineBanner />);

    expect(screen.getByRole("status")).toHaveTextContent("Can't reach the server");
  });

  it("lists all other queues and updates after the first one drains", async () => {
    const client = new QueryClient();
    // Another conversation list may be loading alongside the cached one.
    client.getQueryCache().build(client, { queryKey: qk.conversations.list("loading") });
    client.setQueryData(qk.conversations.list("recent"), {
      items: [{ id: "a", title: "Support" }],
    });
    const remaining = { conversationId: "b&c", count: 1, paused: 0, refused: 1 };
    useConversationStore.getState().setCurrentConversationId("c-open");
    useOfflineStore
      .getState()
      .setOutbox([
        { conversationId: "c-open", count: 1, paused: 0, refused: 0 },
        { conversationId: "a", count: 2, paused: 1, refused: 0 },
        remaining,
      ]);
    render(
      <QueryClientProvider client={client}>
        <OfflineBanner />
      </QueryClientProvider>,
    );
    const trigger = screen.getByRole("button", { name: /3 messages in 2 chats.*View queue/ });
    expect(trigger).toHaveClass("min-h-12");
    await userEvent.click(trigger);
    expect(screen.getByRole("link", { name: /Support 2 Waiting 1 · Paused 1/ })).toHaveAttribute(
      "href",
      "/chat?id=a",
    );
    expect(screen.getByRole("link", { name: /Chat b&c 1 Refused 1/ })).toHaveAttribute(
      "href",
      "/chat?id=b%26c",
    );
    act(() => useOfflineStore.getState().setOutbox([remaining]));
    expect(screen.getAllByRole("link")).toHaveLength(1);
    expect(screen.queryByText("Support")).toBeNull();
    await userEvent.keyboard("{Escape}");
    expect(screen.getByRole("button", { name: /1 message in 1 chat/ })).toBeInTheDocument();
  });

  it("shows a new chat's outbox outside chat even without an active conversation", async () => {
    route.path = "/runs";
    useOfflineStore
      .getState()
      .setOutbox([{ conversationId: null, count: 1, paused: 0, refused: 0 }]);
    render(
      <QueryClientProvider client={new QueryClient()}>
        <OfflineBanner />
      </QueryClientProvider>,
    );
    await userEvent.click(screen.getByRole("button", { name: /View queue/ }));
    expect(screen.getByRole("link", { name: /New chat/ })).toHaveAttribute(
      "href",
      "/chat?new=outbox",
    );
  });

  it("names no outbox in a browser tab, which keeps none", () => {
    available.value = false;
    useOfflineStore
      .getState()
      .setOutbox([{ conversationId: "c-1", count: 1, paused: 0, refused: 0 }]);
    const { container } = render(<OfflineBanner />);

    expect(container).toBeEmptyDOMElement();
    expect(keepConsoleCode).not.toHaveBeenCalled();
  });

  it.each([true, false])("says the network is gone, and then back (app: %s)", (app) => {
    vi.useFakeTimers();
    available.value = app;
    const { container } = render(<OfflineBanner />);
    goOffline(true);
    expect(screen.getByRole("status")).toHaveTextContent(/offline/);

    goOffline(false);
    expect(screen.getByRole("status")).toHaveTextContent("Back online.");
    act(() => void vi.advanceTimersByTime(BACK_MS));
    expect(container).toBeEmptyDOMElement();
    vi.useRealTimers();
  });
});
