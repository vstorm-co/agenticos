import { act, renderHook } from "@testing-library/react";
import type { TouchEvent } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { LONG_PRESS_MS, useMessageTouch } from "./use-message-touch";

vi.mock("@/lib/mobile/haptics", () => ({ haptic: vi.fn() }));

/** A touch event with `fingers` down, the first at `x`. */
function touches(fingers: number, x = 0): TouchEvent {
  const list = Array.from({ length: fingers }, (_, index) => ({
    clientX: x + index * 40,
    clientY: 0,
  }));
  return { touches: list, target: null } as unknown as TouchEvent;
}

describe("useMessageTouch", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  function setup() {
    const onLongPress = vi.fn();
    const onReply = vi.fn();
    const { result } = renderHook(() => useMessageTouch({ onLongPress, onReply, towards: 1 }));
    return { handlers: () => result.current.handlers, onLongPress, onReply };
  }

  it("opens the actions when one finger rests on the message", () => {
    const { handlers, onLongPress } = setup();
    act(() => handlers().onTouchStart(touches(1)));
    act(() => vi.advanceTimersByTime(LONG_PRESS_MS));
    expect(onLongPress).toHaveBeenCalledOnce();
  });

  it("replies when one finger pulls the message far enough and lets go", () => {
    const { handlers, onReply } = setup();
    act(() => handlers().onTouchStart(touches(1)));
    act(() => handlers().onTouchMove(touches(1, 30)));
    act(() => handlers().onTouchMove(touches(1, 70)));
    act(() => handlers().onTouchEnd(touches(0)));
    expect(onReply).toHaveBeenCalledOnce();
  });

  it("leaves a swipe taken by the navigation drawer out of the reply gesture", () => {
    const { handlers, onReply, onLongPress } = setup();
    act(() => handlers().onTouchStart(touches(1, 16)));
    document.documentElement.setAttribute("data-edge-drawer", "drag");
    try {
      act(() => handlers().onTouchMove(touches(1, 120)));
      act(() => vi.advanceTimersByTime(LONG_PRESS_MS));
      act(() => handlers().onTouchEnd(touches(0)));
      expect(onReply).not.toHaveBeenCalled();
      expect(onLongPress).not.toHaveBeenCalled();
    } finally {
      document.documentElement.removeAttribute("data-edge-drawer");
    }
  });

  it("opens nothing once a second finger lands on a resting one", () => {
    const { handlers, onLongPress } = setup();
    act(() => handlers().onTouchStart(touches(1)));
    act(() => handlers().onTouchStart(touches(2)));
    act(() => vi.advanceTimersByTime(LONG_PRESS_MS * 2));
    expect(onLongPress).not.toHaveBeenCalled();
  });

  it("does not reply to a pull a second finger joined", () => {
    const { handlers, onReply } = setup();
    act(() => handlers().onTouchStart(touches(1)));
    act(() => handlers().onTouchMove(touches(1, 30)));
    act(() => handlers().onTouchMove(touches(1, 70)));
    act(() => handlers().onTouchMove(touches(2, 70)));
    act(() => handlers().onTouchEnd(touches(1, 70)));
    act(() => handlers().onTouchEnd(touches(0)));
    expect(onReply).not.toHaveBeenCalled();
  });

  it("does not reply when a finger is still down as the pull ends", () => {
    const { handlers, onReply } = setup();
    act(() => handlers().onTouchStart(touches(1)));
    act(() => handlers().onTouchMove(touches(1, 30)));
    act(() => handlers().onTouchMove(touches(1, 70)));
    act(() => handlers().onTouchEnd(touches(1, 70)));
    expect(onReply).not.toHaveBeenCalled();
  });
});
