import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ANSWER_TICK_MS, useAnswerTick } from "./use-answer-tick";

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

const hook = (working: boolean) =>
  renderHook(({ now, chat }) => useAnswerTick(now, chat), {
    initialProps: { now: working, chat: "one" },
  });

it("ticks for a moment when the work ends", () => {
  const { result, rerender } = hook(false);
  rerender({ now: true, chat: "one" });
  expect(result.current).toBe(false);
  rerender({ now: false, chat: "one" });
  expect(result.current).toBe(true);
  act(() => void vi.advanceTimersByTime(ANSWER_TICK_MS));
  expect(result.current).toBe(false);
});

it("does not tick for work left behind in another chat", () => {
  const { result, rerender } = hook(true);
  rerender({ now: false, chat: "two" });
  expect(result.current).toBe(false);
});
