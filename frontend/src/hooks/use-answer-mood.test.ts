import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import type { ChatMessage } from "@/types";

import { PLEASED_MS, useAnswerMood } from "./use-answer-mood";

const answer = (overrides: Partial<ChatMessage>): ChatMessage => ({
  id: "m-1",
  role: "assistant",
  content: "Hi",
  timestamp: new Date(0),
  ...overrides,
});
const show = (first: Partial<ChatMessage>) =>
  renderHook((message: ChatMessage) => useAnswerMood(message), { initialProps: answer(first) });

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

it("is pleased for a moment with an answer it was watched finishing", () => {
  const { result, rerender } = show({ isStreaming: true });
  rerender(answer({}));
  expect(result.current).toBe("done");
  act(() => void vi.advanceTimersByTime(PLEASED_MS));
  expect(result.current).toBeUndefined();
});

it("is not pleased with an answer read back, nor with one that failed", () => {
  expect(show({}).result.current).toBeUndefined();
  const { result, rerender } = show({ isStreaming: true });
  rerender(answer({ runFailed: true }));
  expect(result.current).toBe("failed");
});

it("looks for a signal while its answer waits for the network", () => {
  vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
  expect(show({ isStreaming: true }).result.current).toBe("offline");
  expect(show({}).result.current).toBeUndefined();
  vi.restoreAllMocks();
});
