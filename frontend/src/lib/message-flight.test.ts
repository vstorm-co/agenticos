import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useMotionStore } from "@/stores/motion-store";

import { landMessage, launchMessage } from "./message-flight";

function box(left: number, top: number, width = 200, height = 40): HTMLElement {
  const element = document.createElement("div");
  element.getBoundingClientRect = () => ({ left, top, width, height }) as DOMRect;
  document.body.append(element);
  return element;
}

const copy = () => document.querySelector<HTMLElement>("[data-message-flight]");

describe("a sent message", () => {
  let now = 1000;
  let frames: FrameRequestCallback[] = [];
  beforeEach(() => {
    now = 1000;
    frames = [];
    vi.spyOn(performance, "now").mockImplementation(() => now);
    vi.stubGlobal("requestAnimationFrame", (run: FrameRequestCallback) => frames.push(run));
    vi.stubGlobal("cancelAnimationFrame", () => undefined);
  });
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    document.body.replaceChildren();
    useMotionStore.setState({ motion: "system" });
  });
  const later = (ms: number) => {
    now += ms;
    frames.splice(0).forEach((run) => run(now));
  };

  it("flies from the composer to its place, which waits unseen", () => {
    launchMessage("Hi", box(10, 500));
    const message = box(300, 100);
    landMessage("Hi", message);
    expect(copy()?.style.transform).toBe("translate(10px, 500px)");
    expect(message.style.visibility).toBe("hidden");
    later(310);
    expect(copy()?.style.transform).toBe("translate(281.875px, 125px)");
    later(310);
    expect(copy()).toBeNull();
    expect(message.style.visibility).toBe("");
  });

  it("lands at once when the message leaves the page or the caller asks", () => {
    launchMessage("Hi", box(10, 500));
    const message = box(300, 100);
    landMessage("Hi", message);
    message.remove();
    later(20);
    expect(copy()).toBeNull();

    launchMessage("Hi", box(10, 500));
    landMessage("Hi", box(300, 100))?.();
    expect(copy()).toBeNull();
  });

  it("carries only the message just sent, and only one that can be followed", () => {
    landMessage("Hi", box(300, 100));
    launchMessage("Hi", undefined);
    landMessage("Hi", box(300, 100));
    launchMessage("Hi", box(10, 500));
    landMessage("Another", box(300, 100));
    landMessage("Hi", box(300, 100, 200, 2000));
    launchMessage("Hi", box(10, 500));
    now += 5000;
    landMessage("Hi", box(300, 100));
    launchMessage("Hi", box(10, 500));
    useMotionStore.setState({ motion: "reduce" });
    landMessage("Hi", box(300, 100));
    expect(copy()).toBeNull();
  });
});
