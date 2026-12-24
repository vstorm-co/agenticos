import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { useFirstUnread, useReadWhenSeen } from "./use-room-reading";
import { ME, room } from "@/test-utils/rooms";
import type { ChatMessage } from "@/types";

function look(state: "visible" | "hidden") {
  vi.spyOn(document, "visibilityState", "get").mockReturnValue(state);
  act(() => void document.dispatchEvent(new Event("visibilitychange")));
}
afterEach(() => vi.restoreAllMocks());

const at = (minute: number) => `2026-12-14T09:${String(minute).padStart(2, "0")}:00Z`;
const says = (minute: number, by = "u-grace", more: Partial<ChatMessage> = {}): ChatMessage => ({
  id: `m-${minute}`,
  role: "user",
  content: "Hi", // i18n-exempt: fixture, not copy
  timestamp: new Date(at(minute)),
  sender: { user_id: by, name: by, has_avatar: false, avatar_color: null },
  ...more,
});
const unread = (last: number, count = 1) => room({ last_read_at: at(last), unread_count: count });

function open(first: { of: ReturnType<typeof room> | undefined; messages: ChatMessage[] }) {
  return renderHook(
    ({ of, messages, ready = true }: typeof first & { ready?: boolean }) =>
      useFirstUnread(of, messages, { ready, myId: ME }),
    { initialProps: first },
  );
}

describe("where the new messages start", () => {
  it("is the first one others wrote since, and stays once the opening reads the room", () => {
    const messages = [says(1), says(5, ME), says(6), says(7)];
    const { result, rerender } = open({ of: unread(4, 2), messages });
    expect(result.current).toBe("m-6");
    // Opening it recorded a newer reading, and somebody writes while the reader watches.
    rerender({ of: unread(8, 0), messages: [...messages, says(9)] });
    expect(result.current).toBe("m-6");
    // Answering says they are up to date.
    rerender({ of: unread(8, 0), messages: [...messages, says(9), says(10, ME)] });
    expect(result.current).toBeNull();
  });

  it("waits for the messages, and is not a notice or a withdrawn one", () => {
    const messages = [
      says(1),
      says(5, "u-grace", { roomEvent: { kind: "joined" } as never }),
      says(6, "u-grace", { roomRemoved: true }),
      says(7),
    ];
    const { result, rerender } = renderHook(
      ({ ready }) => useFirstUnread(unread(2), messages, { ready, myId: ME }),
      { initialProps: { ready: false } },
    );
    expect(result.current).toBeNull();
    rerender({ ready: true });
    expect(result.current).toBe("m-7");
  });

  it("is nowhere in a read room, outside a room, or while it lies further up", () => {
    expect(open({ of: unread(4, 0), messages: [says(1), says(5)] }).result.current).toBeNull();
    expect(open({ of: undefined, messages: [says(1)] }).result.current).toBeNull();
    expect(open({ of: unread(4), messages: [says(5), says(6)] }).result.current).toBeNull();
  });

  it("moves to what arrived while the tab was behind another", () => {
    const { result, rerender } = open({ of: unread(4, 0), messages: [says(1)] });
    look("hidden");
    look("visible");
    expect(result.current).toBeNull();
    look("hidden");
    rerender({ of: unread(4, 0), messages: [says(1), says(6)] });
    look("visible");
    expect(result.current).toBe("m-6");
    rerender({ of: room({ id: "r-other" }), messages: [says(1), says(6)] });
    expect(result.current).toBeNull();
  });
});

it("marks a room read once somebody can see it", () => {
  const markRead = vi.fn();
  const { result } = renderHook(() => useReadWhenSeen(markRead));
  act(() => result.current("r-1"));
  expect(markRead).toHaveBeenCalledTimes(1);
  look("hidden");
  act(() => result.current("r-1"));
  expect(markRead).toHaveBeenCalledTimes(1);
  look("visible");
  look("visible");
  expect(markRead).toHaveBeenCalledTimes(2);
});
