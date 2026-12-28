import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { useSpeaking } from "./use-speaking";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("rings while there is a voice, and lets the sound go afterwards", () => {
  vi.useFakeTimers();
  let level = 128;
  const close = vi.fn();
  vi.stubGlobal(
    "AudioContext",
    class {
      createMediaStreamSource = () => ({ connect: vi.fn(), disconnect: vi.fn() });
      createAnalyser = () => ({
        fftSize: 0,
        getByteTimeDomainData: (samples: Uint8Array) => samples.fill(level),
      });
      close = close;
    },
  );
  const stream = {} as MediaStream;
  const { result, unmount } = renderHook(() => useSpeaking(stream));
  act(() => vi.advanceTimersByTime(200));
  expect(result.current).toBe(false);
  level = 150;
  act(() => vi.advanceTimersByTime(200));
  expect(result.current).toBe(true);
  unmount();
  expect(close).toHaveBeenCalled();
});

it("stays quiet without a sound to hear", () => {
  expect(renderHook(() => useSpeaking(null)).result.current).toBe(false);
});
