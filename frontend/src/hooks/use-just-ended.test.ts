import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { JUST_ENDED_MS, useJustEnded } from "./use-just-ended";

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

it("names what has just ended, for a while, and not what is back at work", () => {
  const { result, rerender } = renderHook(({ ids }) => useJustEnded(ids), {
    initialProps: { ids: ["a", "b"] },
  });
  expect(result.current.size).toBe(0);
  rerender({ ids: ["b"] });
  expect([...result.current]).toEqual(["a"]);
  rerender({ ids: [] });
  expect([...result.current]).toEqual(["a", "b"]);
  rerender({ ids: ["a"] });
  expect([...result.current]).toEqual(["b"]);
  act(() => void vi.advanceTimersByTime(JUST_ENDED_MS));
  expect(result.current.size).toBe(0);
});
