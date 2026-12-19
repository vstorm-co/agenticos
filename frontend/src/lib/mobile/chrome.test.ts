import { afterEach, describe, expect, it, vi } from "vitest";

import { dismissKeyboardOnDrag, scrollerOnScreen, scrollToTop, setInterfaceStyle } from "./chrome";

afterEach(() => {
  delete window.__AGENTICOS_SHELL__;
  delete window.__TAURI__;
  document.body.innerHTML = "";
  vi.restoreAllMocks();
});

/** A box that scrolls, as jsdom has no layout: its heights are given. */
function scroller(overflowY: string, scrollHeight = 900, clientHeight = 400) {
  const box = document.createElement("div");
  box.style.overflowY = overflowY;
  Object.defineProperty(box, "scrollHeight", { configurable: true, value: scrollHeight });
  Object.defineProperty(box, "clientHeight", { configurable: true, value: clientHeight });
  box.scrollTo = vi.fn();
  return box;
}

function middleOfScreenIs(element: Element | null) {
  Object.defineProperty(document, "elementFromPoint", {
    configurable: true,
    value: vi.fn(() => element),
  });
}

function touch(target: EventTarget, type: "touchstart" | "touchmove", x: number, y: number) {
  const event = new Event(type, { bubbles: true });
  Object.defineProperty(event, "touches", { value: [{ clientX: x, clientY: y }] });
  target.dispatchEvent(event);
}

describe("setInterfaceStyle", () => {
  it("asks the app to draw its chrome in the console's theme", async () => {
    const invoke = vi.fn(async () => null);
    window.__AGENTICOS_SHELL__ = {
      platform: "ios",
      version: "0.2.0",
      window: "main",
      vibrancy: false,
    };
    window.__TAURI__ = { core: { invoke }, event: { listen: vi.fn() } };
    await setInterfaceStyle("dark");
    expect(invoke).toHaveBeenCalledWith("set_interface_style", { mode: "dark" });
  });
});

describe("the status bar's tap", () => {
  it("scrolls the box holding the middle of the screen back to the top", () => {
    const page = scroller("auto");
    const card = document.createElement("p");
    page.append(card);
    document.body.append(page);
    middleOfScreenIs(card);

    scrollToTop();

    expect(page.scrollTo).toHaveBeenCalledWith(expect.objectContaining({ top: 0 }));
  });

  it("skips a box that clips without scrolling, and one too short to scroll", () => {
    const page = scroller("auto");
    const clipped = scroller("hidden");
    const short = scroller("auto", 300, 400);
    const card = document.createElement("p");
    short.append(card);
    clipped.append(short);
    page.append(clipped);
    document.body.append(page);
    middleOfScreenIs(card);

    expect(scrollerOnScreen()).toBe(page);
  });

  it("does nothing on a page with nothing scrolled", () => {
    middleOfScreenIs(null);
    expect(scrollerOnScreen()).toBeNull();
    expect(() => scrollToTop()).not.toThrow();
  });
});

describe("dismissKeyboardOnDrag", () => {
  function typing() {
    const field = document.createElement("textarea");
    const page = document.createElement("div");
    document.body.append(field, page);
    field.focus();
    return { field, page };
  }

  it("puts the keyboard away when the page is dragged up or down", () => {
    const { field, page } = typing();
    const stop = dismissKeyboardOnDrag();
    touch(page, "touchstart", 100, 300);
    touch(page, "touchmove", 104, 310);
    expect(document.activeElement).toBe(field);
    touch(page, "touchmove", 106, 340);
    expect(document.activeElement).not.toBe(field);
    stop();
  });

  it("leaves a drag inside the field, a sideways swipe, and a page nobody types in", () => {
    const { field, page } = typing();
    const stop = dismissKeyboardOnDrag();
    touch(field, "touchstart", 100, 300);
    touch(field, "touchmove", 100, 360);
    expect(document.activeElement).toBe(field);

    touch(page, "touchstart", 100, 300);
    touch(page, "touchmove", 180, 330);
    expect(document.activeElement).toBe(field);

    const toggle = document.createElement("input");
    toggle.type = "checkbox";
    document.body.append(toggle);
    toggle.focus();
    touch(page, "touchstart", 100, 300);
    touch(page, "touchmove", 100, 360);
    expect(document.activeElement).toBe(toggle);
    stop();
  });

  it("stops listening when asked", () => {
    const { field, page } = typing();
    dismissKeyboardOnDrag()();
    touch(page, "touchstart", 100, 300);
    touch(page, "touchmove", 100, 360);
    expect(document.activeElement).toBe(field);
  });
});
