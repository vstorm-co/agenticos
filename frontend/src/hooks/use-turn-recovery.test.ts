import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { useTurnRecovery } from "./use-turn-recovery";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

it("looks for a lost turn further apart each time, and stops once it is back", async () => {
  const look = vi.fn().mockRejectedValueOnce(new Error("offline")).mockResolvedValue(true);
  const { rerender } = renderHook(({ waiting }) => useTurnRecovery(waiting, look), {
    initialProps: { waiting: false },
  });
  await act(() => vi.advanceTimersByTimeAsync(60_000));
  expect(look).not.toHaveBeenCalled();
  rerender({ waiting: true });
  for (const [wait, calls] of [
    [1_000, 1],
    [3_000, 2],
    [6_000, 3],
    [15_000, 4],
    [15_000, 5],
  ] as const) {
    await act(() => vi.advanceTimersByTimeAsync(wait));
    expect(look).toHaveBeenCalledTimes(calls);
  }
  rerender({ waiting: false });
  await act(() => vi.advanceTimersByTimeAsync(60_000));
  expect(look).toHaveBeenCalledTimes(5);
});

it("schedules nothing for a look that ends after the chat was closed", async () => {
  let finish = () => {};
  const look = vi.fn(() => new Promise<void>((resolve) => (finish = resolve)));
  const { unmount } = renderHook(() => useTurnRecovery(true, look));
  await act(() => vi.advanceTimersByTimeAsync(1_000));
  unmount();
  finish();
  await vi.advanceTimersByTimeAsync(60_000);
  expect(look).toHaveBeenCalledTimes(1);
});
