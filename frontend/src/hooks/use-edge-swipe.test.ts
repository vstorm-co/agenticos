import { renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EDGE, PULL, useEdgeSwipe } from "./use-edge-swipe";

const haptic = vi.hoisted(() => vi.fn());
vi.mock("@/lib/mobile/haptics", () => ({ haptic }));

function touch(
  type: "touchstart" | "touchmove",
  x: number,
  y: number,
  target: EventTarget = document.body,
) {
  fingers(type, [{ clientX: x, clientY: y }], target);
}

function fingers(
  type: "touchstart" | "touchmove" | "touchend" | "touchcancel",
  touches: { clientX: number; clientY: number }[],
  target: EventTarget = document.body,
) {
  const event = new Event(type, { bubbles: true }) as TouchEvent;
  Object.defineProperty(event, "touches", { value: touches });
  target.dispatchEvent(event);
}

function phone(matches: boolean) {
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query) => ({ matches, media: query }) as MediaQueryList,
  );
}

describe("useEdgeSwipe", () => {
  beforeEach(() => phone(true));
  afterEach(() => {
    vi.restoreAllMocks();
    haptic.mockClear();
    document.body.innerHTML = "";
  });

  it("opens the drawer on a swipe in from the left edge, with a tick", () => {
    const open = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open, close: vi.fn() }));
    touch("touchstart", EDGE - 4, 300);
    touch("touchmove", EDGE - 4 + PULL + 4, 310);
    expect(open).toHaveBeenCalledOnce();
    expect(haptic).toHaveBeenCalledWith("selection");
  });

  it("leaves a drag that starts away from the edge, or mostly up and down, to the page", () => {
    const open = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open, close: vi.fn() }));
    touch("touchstart", EDGE + 40, 300);
    touch("touchmove", EDGE + 40 + PULL * 2, 300);
    touch("touchstart", 4, 300);
    touch("touchmove", 4 + PULL + 4, 300 + PULL);
    expect(open).not.toHaveBeenCalled();
  });

  it("closes the open drawer on a swipe back to the left", () => {
    const close = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: true, open: vi.fn(), close }));
    touch("touchstart", 200, 300);
    touch("touchmove", 200 - PULL - 4, 305);
    expect(close).toHaveBeenCalledOnce();
  });

  it("lets the canvas and anything scrolled sideways keep their own drag", () => {
    const open = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open, close: vi.fn() }));
    const canvas = document.createElement("div");
    canvas.className = "react-flow";
    const code = document.createElement("pre");
    Object.defineProperty(code, "scrollLeft", { value: 40 });
    document.body.append(canvas, code);
    for (const target of [canvas, code]) {
      touch("touchstart", 4, 300, target);
      touch("touchmove", 4 + PULL + 4, 300, target);
    }
    expect(open).not.toHaveBeenCalled();
  });

  it("does nothing where the navigation is a column, not a drawer", () => {
    phone(false);
    const open = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open, close: vi.fn() }));
    touch("touchstart", 4, 300);
    touch("touchmove", 4 + PULL + 4, 300);
    expect(open).not.toHaveBeenCalled();
  });

  it("forgets a drag once the finger lifts, so a later move alone opens nothing", () => {
    const open = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open, close: vi.fn() }));
    for (const end of ["touchend", "touchcancel"] as const) {
      touch("touchstart", 4, 300);
      fingers(end, []);
      touch("touchmove", 4 + PULL + 4, 300);
    }
    expect(open).not.toHaveBeenCalled();
  });

  it("leaves a two-finger gesture to the page", () => {
    const open = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open, close: vi.fn() }));
    fingers("touchstart", [
      { clientX: 4, clientY: 300 },
      { clientX: 60, clientY: 300 },
    ]);
    touch("touchmove", 4 + PULL + 4, 300);
    fingers("touchstart", []);
    touch("touchmove", 4 + PULL + 4, 300);
    expect(open).not.toHaveBeenCalled();
  });

  it("listens to nothing without a document, as on the server", () => {
    const open = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open, close: vi.fn(), target: null }));
    touch("touchstart", 4, 300);
    touch("touchmove", 4 + PULL + 4, 300);
    expect(open).not.toHaveBeenCalled();
  });
});
