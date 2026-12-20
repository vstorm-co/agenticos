import { renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as phoneBack from "@/lib/mobile/phone-back";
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
    document.getSelection()?.removeAllRanges();
    document.body.innerHTML = "";
  });

  it("intercepts only a trusted, ordinary tap on a local back link that can animate", () => {
    const animate = vi.spyOn(phoneBack, "animatePhoneBack").mockReturnValue(true);
    const listeners = vi.spyOn(document, "addEventListener");
    renderHook(() => useEdgeSwipe());
    const onTap = listeners.mock.calls.find(
      ([type, , capture]) => type === "click" && capture === true,
    )?.[1];
    if (typeof onTap !== "function") throw new Error("Missing back tap listener");
    const link = document.createElement("a");
    link.href = "/pl/agents";
    link.dataset.phoneBack = "";
    const icon = document.createElement("span");
    link.append(icon);
    document.body.append(link);
    // jsdom's dispatchEvent always clears isTrusted, so exercise the registered
    // capture listener with the properties delivered by a physical tap.
    const tap = (options: MouseEventInit = {}, target: HTMLElement = icon) => {
      const event = {
        ...new MouseEvent("click"),
        button: 0,
        ...options,
        target,
        isTrusted: true,
        preventDefault: vi.fn(),
        stopPropagation: vi.fn(),
      };
      onTap(event);
      return event;
    };
    const accepted = tap();
    expect(animate).toHaveBeenCalledExactlyOnceWith(link, expect.any(Function));
    expect(accepted.preventDefault).toHaveBeenCalledOnce();
    expect(accepted.stopPropagation).toHaveBeenCalledOnce();
    animate.mockClear();
    expect(tap({ ctrlKey: true }).preventDefault).not.toHaveBeenCalled();
    expect(tap({}, document.body).preventDefault).not.toHaveBeenCalled();
    link.target = "_blank";
    expect(tap().preventDefault).not.toHaveBeenCalled();
    link.removeAttribute("target");
    link.setAttribute("download", "");
    expect(tap().preventDefault).not.toHaveBeenCalled();
    link.removeAttribute("download");
    link.href = "https://other.example/agents";
    expect(tap().preventDefault).not.toHaveBeenCalled();
    expect(animate).not.toHaveBeenCalled();
    link.href = "/pl/agents";
    animate.mockReturnValue(false);
    const declined = tap();
    expect(animate).toHaveBeenCalledOnce();
    expect(declined.preventDefault).not.toHaveBeenCalled();
    expect(declined.stopPropagation).not.toHaveBeenCalled();
  });

  it("leaves selected text and overflowing tables alone even at the edge", () => {
    const open = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open, close: vi.fn() }));
    document.body.innerHTML = `<main data-drawer-page><button data-phone-back></button>
      <p>Selected text</p><table><tbody><tr><td>Cell</td></tr></tbody></table></main>`;
    const back = vi.fn();
    document.querySelector("button")!.addEventListener("click", back);
    const text = document.querySelector("p")!;
    const selection = document.getSelection()!;
    selection.selectAllChildren(text);
    touch("touchstart", 10, 90, 0, text);
    touch("touchmove", 180, 90, 60, text);
    lift(80);
    selection.removeAllRanges();
    const table = document.querySelector("table")!;
    Object.defineProperty(table, "scrollWidth", { value: 800 });
    touch("touchstart", 10, 90, 100, table);
    touch("touchmove", 180, 90, 160, table);
    lift(180);
    expect(back).not.toHaveBeenCalled();
    expect(open).not.toHaveBeenCalled();
    expect(haptic).not.toHaveBeenCalled();
  });

  it("hands a short fast swipe to the transition without replaying the back action", () => {
    const animate = vi.spyOn(phoneBack, "animatePhoneBack").mockReturnValue(true);
    renderHook(() => useEdgeSwipe());
    document.body.innerHTML =
      "<main data-phone-back-surface><button data-phone-back></button></main>";
    const button = document.querySelector("button")!;
    const click = vi.spyOn(button, "click");
    touch("touchstart", 8, 30, 0, button);
    touch("touchmove", 52, 30, 45, button);
    lift(55);
    expect(animate).toHaveBeenCalledExactlyOnceWith(button, expect.any(Function));
    expect(click).not.toHaveBeenCalled();
    expect(root.style.getPropertyValue("--edge-back-offset")).toBe("44px");
    animate.mock.calls[0]?.[1]();
    expect(root.hasAttribute("data-edge-back")).toBe(false);
  });

  it("follows the thumb, resists a long pull and clears the offset on cancellation", () => {
    renderHook(() => useEdgeSwipe());
    document.body.innerHTML =
      "<main data-phone-back-surface><button data-phone-back></button></main>";
    const page = document.querySelector("main")!;
    const position = () => parseFloat(root.style.getPropertyValue("--edge-back-offset"));
    touch("touchstart", 10, 90, 0, page);
    touch("touchmove", 65, 90, 60, page);
    expect(position()).toBe(55);
    touch("touchmove", 210, 90, 150, page);
    const far = position();
    expect(far).toBeGreaterThan(120);
    expect(far).toBeLessThan(200);
    touch("touchmove", 280, 90, 180, page);
    expect(position()).toBeGreaterThan(far);
    fingers("touchcancel", [], 210);
    expect(root.style.getPropertyValue("--edge-back-offset")).toBe("");
    expect(root.style.getPropertyValue("--edge-back-progress")).toBe("");
  });

  it("returns from the standalone viewer without ever opening a drawer", () => {
    const back = vi.fn();
    renderHook(() => useEdgeSwipe());
    document.body.innerHTML =
      "<main data-phone-back-surface><header><a data-phone-back>Back</a></header></main>";
    const strip = document.querySelector("header")!;
    document.querySelector("a")!.addEventListener("click", back);
    touch("touchstart", 16, 85, 0, strip);
    touch("touchmove", 175, 85, 110, strip);
    expect(root.hasAttribute("data-edge-back")).toBe(true);
    lift(150);
    expect(back).toHaveBeenCalledOnce();
    touch("touchstart", 16, 85, 200);
    touch("touchmove", 175, 85, 310);
    expect(state()).toBeNull();
    lift(350);
    expect(back).toHaveBeenCalledOnce();
  });

  it("allows back over rows and buttons without opening the section picker", () => {
    const open = vi.fn();
    const back = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open, close: vi.fn() }));
    document.body.innerHTML =
      '<div data-drawer-page><div id="mobile-back-slot"><a>Parent</a></div><main></main></div>';
    const page = document.querySelector("main")!;
    document.querySelector("a")!.addEventListener("click", back);
    touch("touchstart", 18, 295, 0, page);
    touch("touchmove", 188, 296, 150, page);
    expect(root.hasAttribute("data-edge-back")).toBe(true);
    expect(back).not.toHaveBeenCalled();
    lift(240);
    expect(back).toHaveBeenCalledOnce();
    expect(root.hasAttribute("data-edge-back")).toBe(false);
    document.querySelector("a")!.remove();
    const index = document.createElement("button");
    const show = vi.fn();
    index.setAttribute("data-phone-index", "");
    index.addEventListener("click", show);
    page.append(index);
    const nested = document.createElement("a");
    nested.setAttribute("data-phone-back", "");
    nested.addEventListener("click", back);
    page.append(nested);
    const rows = document.createElement("table");
    rows.innerHTML = "<tbody><tr><td><button>Record</button></td></tr></tbody>";
    page.append(rows);
    const rowAction = rows.querySelector("button")!;
    touch("touchstart", 139, 280, 400, rowAction);
    touch("touchmove", 300, 280, 510, rowAction);
    lift(540);
    expect(back).toHaveBeenCalledTimes(2);
    expect(open).not.toHaveBeenCalled();
    nested.remove();
    touch("touchstart", 35, 270, 600, page);
    touch("touchmove", 156, 267, 640, page);
    lift(650);
    expect(show).not.toHaveBeenCalled();
    expect(open).toHaveBeenCalledOnce();
  });

  it("does not navigate on a short, cancelled, reversed or stale back gesture", () => {
    const open = vi.fn();
    const back = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open, close: vi.fn() }));
    document.body.innerHTML =
      "<div data-drawer-page><button data-phone-back></button><main></main></div>";
    const page = document.querySelector("main")!;
    const button = document.querySelector("button")!;
    button.addEventListener("click", back);
    for (const move of ["short", "cancel", "reverse", "stale"]) {
      touch("touchstart", 5, 270, 0, page);
      touch("touchmove", move === "short" ? 29 : 220, 270, 100, page);
      if (move === "reverse") touch("touchmove", 160, 270, 120, page);
      if (move === "stale") button.remove();
      fingers(move === "cancel" ? "touchcancel" : "touchend", [], 125);
      expect(root.hasAttribute("data-edge-back")).toBe(false);
    }
    expect(back).not.toHaveBeenCalled();
    expect(open).not.toHaveBeenCalled();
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

  it("pulls from the page without stealing message selection, controls, dialogs or inbox swipes", () => {
    const open = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open, close: vi.fn() }));
    const surface = document.createElement("section");
    surface.setAttribute("data-drawer-page", "");
    surface.innerHTML =
      '<div data-message-id="1" class="chat-gesture-body"></div><button></button><div data-no-edge-swipe></div><div role="dialog"></div><div role="slider"></div>';
    document.body.append(surface);
    const message = surface.querySelector("[data-message-id]")!;
    touch("touchstart", 42, 300, 0, message);
    touch("touchmove", 95, 300, 100, message);
    lift(120);
    for (const target of surface.children) {
      touch("touchstart", 180, 300, 0, target);
      touch("touchmove", 270, 300, 500, target);
      lift(600);
    }
    expect(open).not.toHaveBeenCalled();
    drawer();
    touch("touchstart", 180, 300, 0, surface);
    touch("touchmove", 270, 300, 500, surface);
    expect(open).toHaveBeenCalledOnce();
    expect(offset()).toBe("-210px");
  });

  it("keeps the left edge available even on a long answer", () => {
    const open = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open, close: vi.fn() }));
    document.body.innerHTML =
      '<div data-drawer-page><div data-message-id="1"><div class="chat-gesture-body"></div></div></div>';
    const body = document.querySelector(".chat-gesture-body")!;
    drawer();
    touch("touchstart", 16, 300, 0, body);
    touch("touchmove", 104, 301, 100, body);
    expect(open).toHaveBeenCalledOnce();
  });

  it("opens from the middle of a page outside chat and follows a nested target", () => {
    const open = vi.fn();
    renderHook(() => useEdgeSwipe({ isOpen: false, open, close: vi.fn() }));
    document.body.innerHTML = "<div data-drawer-page><main><section></section></main></div>";
    const content = document.querySelector("section")!;
    touch("touchstart", 195, 400, 0, content);
    touch("touchmove", 305, 404, 100, content);
    lift(120);
    vi.runAllTimers();
    expect(open).toHaveBeenCalledOnce();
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

  it("ignores drags outside the page and vertical or wrong-way drags", () => {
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
