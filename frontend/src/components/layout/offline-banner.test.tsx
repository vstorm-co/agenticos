import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useAuthStore, useOfflineStore } from "@/stores";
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

function goOffline(offline: boolean) {
  vi.spyOn(navigator, "onLine", "get").mockReturnValue(!offline);
  act(() => {
    window.dispatchEvent(new Event(offline ? "offline" : "online"));
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  available.value = true;
  vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);
  useOfflineStore.getState().reset();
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

  it.each([true, false])("leaves waiting messages to the chat list (app: %s)", (app) => {
    available.value = app;
    useOfflineStore
      .getState()
      .setOutbox([{ conversationId: "c-1", count: 1, paused: 0, refused: 0 }]);
    const { container } = render(<OfflineBanner />);

    expect(container).toBeEmptyDOMElement();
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
