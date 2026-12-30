import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useMotionStore } from "@/stores/motion-store";

import { useSmoothText, wordCut } from "./use-smooth-text";

function stubMotion(reduce: boolean) {
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: reduce && query.includes("reduce") }));
}

describe("useSmoothText", () => {
  beforeEach(() => {
    useMotionStore.setState({ motion: "system" });
    vi.useFakeTimers({
      toFake: [
        "requestAnimationFrame",
        "cancelAnimationFrame",
        "performance",
        "setTimeout",
        "clearTimeout",
      ],
    });
    stubMotion(false);
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("shows a finished message whole", () => {
    const { result } = renderHook(() => useSmoothText("All done.", false));

    expect(result.current).toBe("All done.");
  });

  it("shows a replay immediately and batches a burst through the next paint, even mid-word", () => {
    const { result, rerender } = renderHook(({ text }) => useSmoothText(text, true), {
      initialProps: { text: "Already visible" },
    });
    expect(result.current).toBe("Already visible");
    expect(vi.getTimerCount()).toBe(0);
    rerender({ text: "Already visible a" });
    rerender({ text: "Already visible again" });
    expect(result.current).toBe("Already visible");
    act(() => vi.advanceTimersByTime(40));
    expect(result.current).toBe("Already visible again");
    expect(vi.getTimerCount()).toBe(0);
  });

  it("spreads one large burst over a few paints and ends whole", () => {
    const { result, rerender } = renderHook(({ text }) => useSmoothText(text, true), {
      initialProps: { text: "" },
    });
    const burst = "word ".repeat(60).trim();
    rerender({ text: burst });
    act(() => vi.advanceTimersByTime(40));
    expect(result.current.length).toBeGreaterThan(0);
    expect(result.current.length).toBeLessThan(burst.length / 2);
    expect(burst.startsWith(result.current)).toBe(true);
    act(() => vi.advanceTimersByTime(700));
    expect(result.current).toBe(burst);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("leaves no invisible final word while the next event is pending", () => {
    const { result, rerender } = renderHook(({ text, live }) => useSmoothText(text, live), {
      initialProps: { text: "", live: true },
    });
    rerender({ text: "Hej,", live: true });
    act(() => vi.advanceTimersByTime(40));
    expect(result.current).toBe("Hej,");
    rerender({ text: "Hej, hello", live: true });
    rerender({ text: "Hej, hello!", live: false });
    expect(result.current).toBe("Hej, hello!");
    expect(vi.getTimerCount()).toBe(0);
  });

  it("never cuts an emoji in half", () => {
    const text = "😀😀😀😀😀😀😀😀😀😀😀😀😀😀😀😀😀😀😀😀";
    const { result, rerender } = renderHook(({ value }) => useSmoothText(value, false, true), {
      initialProps: { value: "" },
    });
    rerender({ value: text });

    for (let frame = 0; frame < 60; frame += 1) {
      act(() => vi.advanceTimersByTime(40));
      const last = result.current.charCodeAt(result.current.length - 1);
      expect(last >= 0xd800 && last <= 0xdbff).toBe(false);
    }
    expect(result.current).toBe(text);
  });

  it("starts over from a shorter text in the same slot", () => {
    const { result, rerender } = renderHook(({ text }) => useSmoothText(text, true), {
      initialProps: { text: "A long first message. ".repeat(20) },
    });
    rerender({ text: "New" });

    expect(result.current).toBe("New");
  });

  it("gives the text as it arrives to anyone who asked for less motion", () => {
    stubMotion(true);
    const { result, rerender } = renderHook(({ text }) => useSmoothText(text, true), {
      initialProps: { text: "" },
    });
    rerender({ text: "Straight away." });

    expect(result.current).toBe("Straight away.");
  });
});

describe("wordCut", () => {
  it("moves a cut inside a word to the end of that word", () => {
    expect(wordCut("one two three", 5)).toBe(7);
  });

  it("leaves a cut already on a space where it is", () => {
    expect(wordCut("one two", 3)).toBe(3);
  });

  it("shows the last word once the text is final", () => {
    expect(wordCut("one tw", 5)).toBe(6);
  });

  it("does not wait on a run too long to be a word", () => {
    // A URL, or a script written without spaces: it is revealed in steps rather
    // than held back until whitespace that may never come.
    const unbroken = "文字文字文字文字文字文字文字文字文字文字";
    expect(wordCut(unbroken, 2)).toBe(18);
    expect(wordCut(unbroken, 18)).toBe(unbroken.length);
  });
});
