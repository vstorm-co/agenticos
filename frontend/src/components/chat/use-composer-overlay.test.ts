import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useComposerOverlay } from "./use-composer-overlay";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
  document.documentElement.style.removeProperty("--keyboard-rest-height");
});

it("opens immediately when the keyboard hasn't displaced the dock", () => {
  const { result } = renderHook(useComposerOverlay);
  act(() => result.current[1](true));
  expect(result.current[0]).toBe(true);
});

it("waits for the keyboard and discards a pending open on close", () => {
  vi.useFakeTimers();
  document.documentElement.style.setProperty("--keyboard-rest-height", "800px");
  const viewport = { height: 480, scale: 1 };
  vi.stubGlobal("visualViewport", viewport);
  const { result } = renderHook(useComposerOverlay);
  act(() => result.current[1](true));
  act(() => vi.advanceTimersByTime(60));
  expect(result.current[0]).toBe(false);
  viewport.height = 800;
  act(() => vi.advanceTimersByTime(32));
  expect(result.current[0]).toBe(true);
  vi.stubGlobal("visualViewport", { height: 480, scale: 1 });
  act(() => {
    result.current[1](false);
    result.current[1](true);
    result.current[1](false);
  });
  act(() => vi.advanceTimersByTime(500));
  expect(result.current[0]).toBe(false);
});
