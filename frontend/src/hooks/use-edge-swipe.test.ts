import { renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EDGE, SETTLE_MS, SLOP, useEdgeSwipe } from "./use-edge-swipe";

const haptic = vi.hoisted(() => vi.fn());
vi.mock("@/lib/mobile/haptics", () => ({ haptic }));

/** One finger at (x, y), at `t` ms - the timestamps set the release's speed. */
function touch(
  type: "touchstart" | "touchmove",
  x: number,
  y: number,
  t = 0,
  target: EventTarget = document.body,
) {
  fingers(type, [{ clientX: x, clientY: y }], t, target);
}

function fingers(
  type: "touchstart" | "touchmove" | "touchend" | "touchcancel",
  touches: { clientX: number; clientY: number }[],
  t = 0,
  target: EventTarget = document.body,
) {
  const event = new Event(type, { bubbles: true }) as TouchEvent;
  Object.defineProperty(event, "touches", { value: touches });
  Object.defineProperty(event, "timeStamp", { value: t });
  target.dispatchEvent(event);
}

function lift(t = 0) {
  fingers("touchend", [], t);
}

function phone(matches: boolean) {
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query) => ({ matches, media: query }) as MediaQueryList,
  );
}

const root = document.documentElement;
const state = () => root.getAttribute("data-edge-drawer");
const offset = () => root.style.getPropertyValue("--edge-drawer-offset");

/** A drawer the hook can measure: 300px wide. */
function drawer(): HTMLElement {
  const panel = document.createElement("div");
  panel.setAttribute("data-edge-drawer-panel", "");
  panel.getBoundingClientRect = () => new DOMRect(0, 0, 300, 800);
  document.body.append(panel);
  return panel;
}

describe("useEdgeSwipe", () => {
  beforeEach(() => {
    phone(true);
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    haptic.mockClear();
    document.body.innerHTML = "";
  });

  it("opens the drawer as soon as a pull from the left edge takes, with a tick", () => {
    const open = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open, close: vi.fn() }));
    touch("touchstart", EDGE - 4, 300);
    touch("touchmove", EDGE - 4 + SLOP + 2, 302, 16);
    expect(open).toHaveBeenCalledOnce();
    expect(haptic).toHaveBeenCalledWith("selection");
    expect(state()).toBe("drag");
  });

  it("starts farther in without jumping by the distance to the edge", () => {
    drawer();
    const open = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open, close: vi.fn() }));
    touch("touchstart", 56, 240);
    touch("touchmove", 58, 240, 16);
    expect(open).not.toHaveBeenCalled();
    touch("touchmove", 68, 242, 40);
    expect(open).toHaveBeenCalledOnce();
    expect(offset()).toBe("-288px");
  });

  it("leaves a vertical scroll alone even when the finger later moves sideways", () => {
    const open = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open, close: vi.fn() }));
    touch("touchstart", 12, 300);
    touch("touchmove", 15, 322, 20);
    touch("touchmove", 150, 334, 100);
    expect(open).not.toHaveBeenCalled();
  });

  it("ignores an old flick after a pause and restores a cancelled drag", () => {
    drawer();
    const close = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open: vi.fn(), close }));
    touch("touchstart", 4, 300);
    touch("touchmove", 80, 300, 30);
    lift(350);
    expect(offset()).toBe("-300px");
    vi.runAllTimers();
    expect(close).toHaveBeenCalledOnce();
    touch("touchstart", 4, 300, 400);
    touch("touchmove", 260, 300, 460);
    fingers("touchcancel", [], 465);
    expect(offset()).toBe("-300px");
  });

  it("moves by the distance dragged and dims the page in proportion", () => {
    drawer();
    renderHook(() => useEdgeSwipe({ isOpen: false, open: vi.fn(), close: vi.fn() }));
    touch("touchstart", 4, 300);
    touch("touchmove", 20, 300, 16);
    touch("touchmove", 154, 300, 300);
    expect(offset()).toBe("-150px");
    expect(root.style.getPropertyValue("--edge-drawer-progress")).toBe("0.5");
    touch("touchmove", 500, 300, 600);
    expect(offset()).toBe("0px");
  });

  it("finishes opening past half way, and lets the page have the drawer back", () => {
    const panel = drawer();
    const close = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open: vi.fn(), close }));
    touch("touchstart", 4, 300);
    touch("touchmove", 20, 300, 16);
    touch("touchmove", 200, 300, 1000);
    lift(1100);
    expect(state()).toBe("settle");
    expect(offset()).toBe("0px");
    vi.advanceTimersByTime(SETTLE_MS);
    expect(state()).toBeNull();
    expect(offset()).toBe("");
    expect(panel).toHaveAttribute("data-edge-settled");
    expect(close).not.toHaveBeenCalled();
  });

  it("springs back shut short of half way, closing once it has", () => {
    drawer();
    const close = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open: vi.fn(), close }));
    touch("touchstart", 4, 300);
    touch("touchmove", 20, 300, 16);
    touch("touchmove", 100, 300, 1000);
    lift(1100);
    expect(offset()).toBe("-300px");
    expect(close).not.toHaveBeenCalled();
    vi.advanceTimersByTime(SETTLE_MS);
    expect(close).toHaveBeenCalledOnce();
    vi.runAllTimers();
  });

  it("finishes a flung gesture whichever way it was heading, however far it got", () => {
    drawer();
    const close = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open: vi.fn(), close }));
    touch("touchstart", 4, 300);
    touch("touchmove", 20, 300, 16);
    // 60px in 20ms: well past the fling speed.
    touch("touchmove", 80, 300, 36);
    lift(40);
    expect(offset()).toBe("0px");
    vi.advanceTimersByTime(SETTLE_MS);
    expect(close).not.toHaveBeenCalled();
  });

  it("pushes the open drawer back to the left with the finger, and shuts it", () => {
    drawer();
    const close = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: true, open: vi.fn(), close }));
    touch("touchstart", 200, 300);
    touch("touchmove", 200 - SLOP - 2, 302, 16);
    touch("touchmove", 20, 300, 1000);
    expect(offset()).toBe("-180px");
    lift(1100);
    vi.advanceTimersByTime(SETTLE_MS);
    expect(close).toHaveBeenCalledOnce();
    vi.runAllTimers();
    expect(state()).toBeNull();
  });

  it("cleans up a closed drawer when its document has no animation frame", () => {
    const target = document.implementation.createHTMLDocument();
    const close = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: true, open: vi.fn(), close, target }));
    touch("touchstart", 200, 300, 0, target.body);
    touch("touchmove", 20, 300, 16, target.body);
    fingers("touchend", [], 20, target.body);
    vi.advanceTimersByTime(SETTLE_MS);

    expect(close).toHaveBeenCalledOnce();
    expect(target.documentElement.getAttribute("data-edge-drawer")).toBeNull();
  });

  it("leaves a drag away from the edge, mostly vertical, or the wrong way, to the page", () => {
    const open = vi.fn();
    const close = vi.fn();
    const { rerender } = renderHook(({ isOpen }) => useEdgeSwipe({ isOpen, open, close }), {
      initialProps: { isOpen: false },
    });
    touch("touchstart", EDGE + 40, 300);
    touch("touchmove", EDGE + 140, 300);
    touch("touchstart", 4, 300);
    touch("touchmove", 4 + SLOP + 4, 300 + SLOP * 2);
    touch("touchstart", 20, 300);
    touch("touchmove", 0, 300);
    rerender({ isOpen: true });
    touch("touchstart", 100, 300);
    touch("touchmove", 200, 300);
    lift();
    vi.runAllTimers();
    expect(open).not.toHaveBeenCalled();
    expect(close).not.toHaveBeenCalled();
    expect(state()).toBeNull();
  });

  it("keeps following a drag after opening the drawer rerenders its caller", () => {
    drawer();
    const open = vi.fn();
    const { rerender } = renderHook(
      ({ isOpen }) => useEdgeSwipe({ isOpen, open, close: vi.fn() }),
      { initialProps: { isOpen: false } },
    );
    touch("touchstart", 4, 300);
    touch("touchmove", 20, 300, 16);
    rerender({ isOpen: true });
    touch("touchmove", 120, 300, 300);
    expect(offset()).toBe("-184px");
  });

  it("lets the canvas and anything scrolled sideways keep their own drag", () => {
    const open = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open, close: vi.fn() }));
    const canvas = document.createElement("div");
    canvas.className = "react-flow";
    const scroller = document.createElement("div");
    Object.defineProperty(scroller, "scrollLeft", { value: -40 });
    const code = document.createElement("pre");
    const editor = document.createElement("div");
    editor.setAttribute("contenteditable", "true");
    const track = document.createElement("ul");
    track.setAttribute("data-no-edge-swipe", "");
    document.body.append(canvas, scroller, code, editor, track);
    for (const target of [canvas, scroller, code, editor, track]) {
      touch("touchstart", 4, 300, 0, target);
      touch("touchmove", 4 + SLOP * 4, 300, 16, target);
    }
    expect(open).not.toHaveBeenCalled();
  });

  it("does nothing where the navigation is a column, not a drawer", () => {
    phone(false);
    const open = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open, close: vi.fn() }));
    touch("touchstart", 4, 300);
    touch("touchmove", 4 + SLOP * 4, 300);
    expect(open).not.toHaveBeenCalled();
  });

  it("forgets a drag once the finger lifts, so a later move alone opens nothing", () => {
    const open = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open, close: vi.fn() }));
    for (const end of ["touchend", "touchcancel"] as const) {
      touch("touchstart", 4, 300);
      fingers(end, []);
      touch("touchmove", 4 + SLOP * 4, 300);
    }
    expect(open).not.toHaveBeenCalled();
  });

  it("leaves a two-finger gesture to the page, and ignores a new touch while settling", () => {
    drawer();
    const open = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open, close: vi.fn() }));
    fingers("touchstart", [
      { clientX: 4, clientY: 300 },
      { clientX: 60, clientY: 300 },
    ]);
    touch("touchmove", 4 + SLOP * 4, 300);
    fingers("touchstart", []);
    touch("touchmove", 4 + SLOP * 4, 300);
    expect(open).not.toHaveBeenCalled();

    touch("touchstart", 4, 300);
    touch("touchmove", 200, 300, 1000);
    lift(1100);
    touch("touchstart", 4, 300);
    touch("touchmove", 60, 300, 1200);
    expect(state()).toBe("settle");
  });

  it("settles the drawer when a second finger lands in the middle of a drag", () => {
    drawer();
    const close = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open: vi.fn(), close }));
    touch("touchstart", 4, 300);
    touch("touchmove", 20, 300, 16);
    touch("touchmove", 100, 300, 1000);
    fingers(
      "touchstart",
      [
        { clientX: 100, clientY: 300 },
        { clientX: 220, clientY: 500 },
      ],
      1100,
    );
    expect(state()).toBe("settle");
    expect(offset()).toBe("-300px");
    lift(1200);
    vi.advanceTimersByTime(SETTLE_MS);
    expect(close).toHaveBeenCalledOnce();
    vi.runAllTimers();
    expect(state()).toBeNull();
    expect(offset()).toBe("");
  });

  it("settles at once under reduced motion, and lets go of the root on unmount", () => {
    drawer();
    root.setAttribute("data-motion", "reduce");
    const close = vi.fn();
    const { unmount } = renderHook(() => useEdgeSwipe({ isOpen: true, open: vi.fn(), close }));
    touch("touchstart", 200, 300);
    touch("touchmove", 20, 300, 1000);
    lift(1100);
    vi.advanceTimersByTime(0);
    expect(close).toHaveBeenCalledOnce();
    root.removeAttribute("data-motion");

    touch("touchstart", 200, 300);
    touch("touchmove", 100, 300, 2000);
    vi.advanceTimersToNextFrame();
    expect(state()).toBe("drag");
    unmount();
    expect(state()).toBeNull();
    expect(offset()).toBe("");
  });

  it("cancels the pending frame when unmounted just after closing", () => {
    const { unmount } = renderHook(() =>
      useEdgeSwipe({ isOpen: true, open: vi.fn(), close: vi.fn() }),
    );
    touch("touchstart", 240, 300);
    touch("touchmove", 10, 300, 800);
    lift(950);
    vi.advanceTimersByTime(SETTLE_MS);
    unmount();
    root.setAttribute("data-edge-drawer", "drag");
    try {
      vi.advanceTimersToNextFrame();
      expect(state()).toBe("drag");
    } finally {
      root.removeAttribute("data-edge-drawer");
    }
  });

  it("listens to nothing without a document, as on the server", () => {
    const open = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open, close: vi.fn(), target: null }));
    touch("touchstart", 4, 300);
    touch("touchmove", 4 + SLOP * 4, 300);
    expect(open).not.toHaveBeenCalled();
  });
});
