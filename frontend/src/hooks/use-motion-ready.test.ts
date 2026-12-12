import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { useMotionReady } from "./use-motion-ready";

afterEach(() => vi.useRealTimers());

it("holds motion back until a frame has been painted, and cancels on unmount", () => {
  vi.useFakeTimers();
  const cancel = vi.spyOn(window, "cancelAnimationFrame");
  const { result, unmount } = renderHook(() => useMotionReady());
  expect(result.current).toBe(false);
  act(() => vi.advanceTimersToNextFrame());
  expect(result.current).toBe(true);
  unmount();
  expect(cancel).toHaveBeenCalled();
});
