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
    const row = document.createElement("div");
    const { result, unmount } = renderHook(() => useMessageTouch({ onLongPress }));
    function start(target: Element = row, fingers = 1) {
      result.current.handlers.onTouchStart({ ...touches(fingers), target, currentTarget: row });
    }
    return { row, start, handlers: result.current.handlers, onLongPress, unmount };
  }

  it.each(["a", "button", "summary", "[data-message-text]"])("leaves %s to the system", (tag) => {
    const { row, start, onLongPress } = setup();
    row.innerHTML = tag.startsWith("[")
      ? "<span data-message-text><strong>text</strong></span>"
      : "<" + tag + "><strong>text</strong></" + tag + ">";
    start(row.querySelector("strong")!);
    act(() => vi.advanceTimersByTime(LONG_PRESS_MS));
    expect(onLongPress).not.toHaveBeenCalled();
  });

  it("opens once on a steady hold and clears the pressed style", () => {
    const { row, start, handlers, onLongPress } = setup();
    start();
    expect(row.dataset.gesture).toBe("press");
    handlers.onTouchMove(touches(1, 3));
    act(() => vi.advanceTimersByTime(LONG_PRESS_MS));
    expect(onLongPress).toHaveBeenCalledOnce();
    expect(row.dataset.gesture).toBeUndefined();
  });

  it.each(["move", "drawer", "pinch", "cancel", "lift", "unmount"])(
    "cancels the timer on %s",
    (action) => {
      const { row, start, onLongPress, handlers, unmount } = setup();
      start();
      try {
        if (action === "move") handlers.onTouchMove(touches(1, 20));
        if (action === "drawer") document.documentElement.dataset.edgeDrawer = "drag";
        if (action === "pinch") start(row, 2);
        if (action === "cancel") handlers.onTouchCancel();
        if (action === "lift") handlers.onTouchEnd();
        if (action === "unmount") unmount();
        act(() => vi.advanceTimersByTime(LONG_PRESS_MS));
        expect(onLongPress).not.toHaveBeenCalled();
        expect(row.dataset.gesture).toBeUndefined();
      } finally {
        delete document.documentElement.dataset.edgeDrawer;
      }
    },
  );
});
