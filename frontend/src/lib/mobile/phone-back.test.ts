import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";
import { animatePhoneBack } from "./phone-back";

const root = document.documentElement;
const original = Object.getOwnPropertyDescriptor(document, "startViewTransition");

function page(skipped = false) {
  const skip = vi.fn();
  const start = vi.fn((update: () => Promise<void>) => ({
    ready: skipped ? Promise.reject(new DOMException("Skipped", "AbortError")) : Promise.resolve(),
    finished: Promise.resolve().then(update),
    skipTransition: skip,
  }));
  Object.defineProperty(document, "startViewTransition", { value: start, configurable: true });
  const control = document.createElement("button");
  const click = vi.fn();
  control.addEventListener("click", click);
  document.body.append(control);
  const release = vi.fn(() => root.style.removeProperty("--edge-back-offset"));
  return { control, click, release, start, skip };
}

describe("phone back transition", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    if (original) Object.defineProperty(document, "startViewTransition", original);
    else Reflect.deleteProperty(document, "startViewTransition");
    root.removeAttribute("data-motion");
    root.style.removeProperty("--edge-back-offset");
    document.body.replaceChildren();
    useUnsavedChangesStore.getState().unregister("draft");
  });
  it("captures the current offset and runs the page action once while Next replaces its contents", async () => {
    const { control, click, release, skip } = page();
    root.style.setProperty("--edge-back-offset", "87px");
    control.addEventListener("click", () => setTimeout(() => control.remove(), 30));
    expect(animatePhoneBack(control, release)).toBe(true);
    expect(root.style.getPropertyValue("--phone-pop-start")).toBe("87px");
    expect(click).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(0);
    document.body.append("Loading");
    await vi.advanceTimersByTimeAsync(0);
    expect(root.hasAttribute("data-phone-pop")).toBe(true);
    await vi.advanceTimersByTimeAsync(35);
    expect(click).toHaveBeenCalledOnce();
    expect(release).toHaveBeenCalledOnce();
    expect(skip).not.toHaveBeenCalled();
    expect(root.hasAttribute("data-phone-pop")).toBe(false);
    expect(root.style.getPropertyValue("--phone-pop-start")).toBe("");
  });
  it("releases the gesture without clicking a control removed before capture", async () => {
    const { control, click, release } = page();
    expect(animatePhoneBack(control, release)).toBe(true);
    control.remove();
    await vi.advanceTimersByTimeAsync(0);
    expect(release).toHaveBeenCalledOnce();
    expect(click).not.toHaveBeenCalled();
    expect(root.hasAttribute("data-phone-pop")).toBe(false);
  });
  it("handles a skipped animation when navigation replaces the page synchronously", async () => {
    const { control, click, release, skip } = page(true);
    control.addEventListener("click", () => control.remove());
    expect(animatePhoneBack(control, release)).toBe(true);
    await vi.advanceTimersByTimeAsync(0);
    expect(click).toHaveBeenCalledOnce();
    expect(skip).not.toHaveBeenCalled();
    expect(root.hasAttribute("data-phone-pop")).toBe(false);
  });
  it("skips a stalled capture and never replays the navigation", async () => {
    const { control, click, release, skip } = page();
    expect(animatePhoneBack(control, release)).toBe(true);
    await vi.advanceTimersByTimeAsync(180);
    expect(click).toHaveBeenCalledOnce();
    expect(skip).toHaveBeenCalledOnce();
    expect(root.hasAttribute("data-phone-pop")).toBe(false);
  });
  it("leaves reduced motion, section pickers and draft confirmation to their controls", () => {
    const { control, release, start } = page();
    root.dataset.motion = "reduce";
    expect(animatePhoneBack(control, release)).toBe(false);
    root.removeAttribute("data-motion");
    control.setAttribute("data-phone-index", "");
    expect(animatePhoneBack(control, release)).toBe(false);
    control.removeAttribute("data-phone-index");
    useUnsavedChangesStore.getState().register("draft", { discard: vi.fn() });
    expect(animatePhoneBack(control, release)).toBe(false);
    expect(start).not.toHaveBeenCalled();
  });
});
