import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { TABLE_HEARTBEAT_MS, useLiveUpdates } from "./use-live-updates";
import { useAuthStore, useLiveFeedStore, useOrgStore } from "@/stores";

vi.mock("@/components/public-config/public-config-provider", () => ({
  usePublicConfig: () => ({ wsUrl: "wss://api.example.com" }),
}));

/** A browser socket that opens when told to and keeps what it was sent. */
class FakeSocket {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSED = 3;
  static opened: FakeSocket[] = [];
  readyState = FakeSocket.CONNECTING;
  sent: string[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((event: MessageEvent<string>) => void) | null = null;
  onclose: ((event: CloseEvent) => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(public url: string) {
    FakeSocket.opened.push(this);
  }
  open() {
    this.readyState = FakeSocket.OPEN;
    this.onopen?.();
  }
  send(data: string) {
    this.sent.push(data);
  }
  close() {
    this.readyState = FakeSocket.CLOSED;
  }
}

const PLACE = { tableId: "t-1", recordId: "r-1", columnId: "c-1" };

let client: QueryClient;

function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function viewingFramesOn(socket: FakeSocket) {
  return socket.sent.filter((data) => data.includes('"viewing"')).length;
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("WebSocket", FakeSocket);
  FakeSocket.opened = [];
  client = new QueryClient();
  useLiveFeedStore.setState({ connected: false, viewing: null });
  useOrgStore.setState({ activeOrgId: "org-1" });
  useAuthStore.setState({ accessToken: "jwt-1", user: null });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("useLiveUpdates over a real socket lifecycle", () => {
  // The routine token refresh reruns the socket's effect, and the open socket is
  // reused rather than reopened, so it never says it opened again: the feed
  // stayed "disconnected" and a person editing a cell vanished from colleagues'
  // view 45 seconds later (Codex on #3945).
  it("keeps saying where the person is across an access-token refresh", () => {
    const { unmount } = renderHook(() => useLiveUpdates(), { wrapper });
    const [socket] = FakeSocket.opened;
    if (!socket) throw new Error("no socket opened");
    act(() => socket.open());
    act(() => useLiveFeedStore.getState().setViewing(PLACE));
    expect(viewingFramesOn(socket)).toBe(1);

    act(() => useAuthStore.setState({ accessToken: "jwt-2" }));
    act(() => vi.advanceTimersByTime(TABLE_HEARTBEAT_MS));

    expect(FakeSocket.opened).toHaveLength(1);
    expect(useLiveFeedStore.getState().connected).toBe(true);
    expect(viewingFramesOn(socket)).toBeGreaterThanOrEqual(2);
    unmount();
  });

  it("is not connected while a reused socket is still opening, until it opens", () => {
    const { unmount } = renderHook(() => useLiveUpdates(), { wrapper });
    const [socket] = FakeSocket.opened;
    if (!socket) throw new Error("no socket opened");

    act(() => useAuthStore.setState({ accessToken: "jwt-2" }));
    expect(useLiveFeedStore.getState().connected).toBe(false);
    act(() => socket.open());

    expect(FakeSocket.opened).toHaveLength(1);
    expect(useLiveFeedStore.getState().connected).toBe(true);
    unmount();
  });
});
