import { renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { useFollowContent } from "./use-follow-content";

/** Captures the observer so a test can say when the content grew. */
function installObserver() {
  const seen: {
    grew?: () => void;
    observed?: Element;
    watched: Element[];
    disconnected: boolean;
  } = {
    watched: [],
    disconnected: false,
  };
  class FakeResize {
    constructor(callback: () => void) {
      seen.grew = callback;
    }
    observe(element: Element) {
      seen.observed ??= element;
      seen.watched.push(element);
    }
    disconnect() {
      seen.disconnected = true;
    }
  }
  vi.stubGlobal("ResizeObserver", FakeResize);
  return seen;
}

function scroller(): HTMLElement {
  const element = document.createElement("div");
  Object.defineProperty(element, "scrollHeight", { value: 900 });
  return element;
}

describe("useFollowContent", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("pins the scroller to its bottom whenever the content grows", () => {
    const seen = installObserver();
    const scrolling = scroller();
    const content = document.createElement("div");

    const { unmount } = renderHook(() =>
      useFollowContent({ current: scrolling }, { current: content }),
    );
    expect(seen.observed).toBe(content);
    // The scroller too, which shrinks when a phone's keyboard opens (#2066).
    expect(seen.watched).toEqual([content, scrolling]);

    seen.grew?.();
    expect(scrolling.scrollTop).toBe(900);

    unmount();
    expect(seen.disconnected).toBe(true);
  });

  it("stops at the element it is given, once that reaches the top", () => {
    const seen = installObserver();
    const scrolling = scroller();
    const start = document.createElement("div");
    const at = vi.spyOn(start, "getBoundingClientRect");
    renderHook(() =>
      useFollowContent(
        { current: scrolling },
        { current: document.createElement("div") },
        undefined,
        () => start,
      ),
    );
    at.mockReturnValue({ top: 1200 } as DOMRect);
    seen.grew?.();
    expect(scrolling.scrollTop).toBe(900);

    at.mockReturnValue({ top: -100 } as DOMRect);
    seen.grew?.();
    expect(scrolling.scrollTop).toBe(800);
  });

  it("leaves a reader who scrolled up where they are", () => {
    const seen = installObserver();
    const scrolling = scroller();

    renderHook(() =>
      useFollowContent(
        { current: scrolling },
        { current: document.createElement("div") },
        () => true,
      ),
    );
    seen.grew?.();

    expect(scrolling.scrollTop).toBe(0);
  });

  it("does nothing without the elements or an observer to watch them", () => {
    const seen = installObserver();
    renderHook(() => useFollowContent({ current: null }, { current: null }));
    expect(seen.observed).toBeUndefined();

    vi.stubGlobal("ResizeObserver", undefined);
    expect(() =>
      renderHook(() =>
        useFollowContent({ current: scroller() }, { current: document.createElement("div") }),
      ),
    ).not.toThrow();
  });
});
