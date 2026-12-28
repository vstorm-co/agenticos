import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";
import { crossfade, isSwapping, pageArrived, swapOnClick } from "./page-swap";

const root = document.documentElement;
/** What a stubbed transition was given, and how it ends. */
let swaps: { update: Promise<void>; skip: ReturnType<typeof vi.fn>; finish: () => void }[] = [];

function stubTransitions() {
  Object.defineProperty(document, "startViewTransition", {
    configurable: true,
    value: (update: () => void | Promise<void>) => {
      let finish = () => {};
      const finished = new Promise<void>((resolve) => (finish = resolve));
      const skip = vi.fn();
      swaps.push({ update: Promise.resolve().then(update), skip, finish });
      return { ready: Promise.reject(new Error("skipped")), finished, skipTransition: skip };
    },
  });
}

const followed = vi.fn((event: Event) => event.preventDefault());
const link = (id: string) => document.getElementById(id)!;
const click = (id: string, init: MouseEventInit = {}) =>
  link(id).dispatchEvent(
    new MouseEvent("click", { bubbles: true, cancelable: true, button: 0, ...init }),
  );
const place = (id: string, left: number, top: number) =>
  vi.spyOn(link(id), "getBoundingClientRect").mockReturnValue(new DOMRect(left, top, 10, 10));

beforeEach(() => {
  swaps = [];
  window.history.replaceState(null, "", "/agents");
  document.body.innerHTML = `
    <nav><a id="here" href="/agents" aria-current="page">Agents</a>
      <a id="tables" href="/tables"><span id="label">Tables</span></a></nav>
    <main id="main"><a id="card" href="/skills">Skill</a>
      <a id="back" data-phone-back href="/dashboard">Back</a>
      <a id="query" href="/agents?tab=x">Tab</a>
      <a id="blank" target="_blank" href="/tables">New tab</a>
      <a id="file" download href="/tables">File</a>
      <a id="away" href="https://example.com/x">Away</a>
      <div data-tab-indicator="line"><a id="tab" href="/settings">Settings</a></div>
      <button id="button">Button</button></main>`;
  document.addEventListener("click", followed);
  window.addEventListener("click", swapOnClick, true);
  stubTransitions();
});

afterEach(async () => {
  for (const swap of swaps) swap.finish();
  await vi.waitFor(() => expect(isSwapping()).toBe(false));
  window.removeEventListener("click", swapOnClick, true);
  document.removeEventListener("click", followed);
  followed.mockClear();
  Reflect.deleteProperty(document, "startViewTransition");
  document.body.innerHTML = "";
  root.removeAttribute("style");
});

describe("a link to another page", () => {
  it("is captured first, then followed once by the link's own handlers", async () => {
    place("here", 0, 100);
    place("tables", 0, 200);
    click("label");
    expect(followed).not.toHaveBeenCalled();
    expect(root).toHaveAttribute("data-page-swap", "slide");
    expect(link("main")).toHaveAttribute("data-swap-surface");
    await vi.waitFor(() => expect(followed).toHaveBeenCalledOnce());
    expect(followed.mock.calls[0]![0].target).toBe(link("label"));
    pageArrived();
    await swaps[0]!.update;
    expect(swaps[0]!.skip).not.toHaveBeenCalled();
    swaps[0]!.finish();
    await vi.waitFor(() => expect(isSwapping()).toBe(false));
    expect(link("main")).not.toHaveAttribute("data-swap-surface");
  });

  it.each([
    ["below", [0, 200], ["0", "1"]],
    ["above", [0, 20], ["0", "-1"]],
    ["to the right", [90, 101], ["1", "0"]],
  ] as const)("slides the way its entry lies in the menu: %s", (_, [left, top], [x, y]) => {
    place("here", 0, 100);
    place("tables", left, top);
    click("tables");
    pageArrived();
    expect(root.style.getPropertyValue("--swap-x")).toBe(x);
    expect(root.style.getPropertyValue("--swap-y")).toBe(y);
  });

  it("goes onward from a link on the page, and back from its back button", () => {
    click("card");
    expect(root.style.getPropertyValue("--swap-y")).toBe("1");
    click("back");
    expect(root.style.getPropertyValue("--swap-x")).toBe("-1");
    // The second click ends the first swap instead of waiting for it.
    expect(swaps[0]!.skip).toHaveBeenCalled();
  });

  it("keeps the newer swap when the older one ends", async () => {
    click("card");
    click("tables");
    swaps[0]!.finish();
    await Promise.resolve();
    expect(isSwapping()).toBe(true);
  });

  it("only fades when the link is a tab", () => {
    click("tab");
    expect(root).toHaveAttribute("data-page-swap", "fade");
  });

  it("lets go of a page that is slow to come", async () => {
    click("card");
    await swaps[0]!.update;
    expect(isSwapping()).toBe(false);
    expect(swaps[0]!.skip).toHaveBeenCalled();
  });

  it("leaves alone what opens no other page here", () => {
    for (const id of ["query", "blank", "file", "away", "button"]) click(id);
    click("card", { metaKey: true });
    click("card", { ctrlKey: true });
    click("card", { shiftKey: true });
    click("card", { altKey: true });
    click("card", { button: 1 });
    document.dispatchEvent(new MouseEvent("click"));
    expect(swaps).toHaveLength(0);
  });

  it("asks about an unsaved draft without a picture in the way", () => {
    const state = useUnsavedChangesStore.getState();
    useUnsavedChangesStore.setState({ sources: { draft: { label: "Draft" } } } as never);
    click("card");
    expect(swaps).toHaveLength(0);
    expect(followed).toHaveBeenCalledOnce();
    useUnsavedChangesStore.setState(state);
  });

  it.each(["data-phone-pop", "data-edge-drawer"])("steps aside while %s moves", (attribute) => {
    root.setAttribute(attribute, "");
    click("card");
    root.removeAttribute(attribute);
    expect(swaps).toHaveLength(0);
  });

  it("follows at once under reduced motion", () => {
    root.dataset.motion = "reduce";
    click("card");
    delete root.dataset.motion;
    expect(swaps).toHaveLength(0);
    expect(followed).toHaveBeenCalledOnce();
  });
});

describe("a tab", () => {
  it("crossfades the sheet it is on", async () => {
    const change = vi.fn();
    crossfade(link("button"), change);
    expect(change).not.toHaveBeenCalled();
    expect(root).toHaveAttribute("data-page-swap", "fade");
    await swaps[0]!.update;
    expect(change).toHaveBeenCalledOnce();
  });

  it("captures only the dialog it is in", () => {
    link("main").insertAdjacentHTML("beforeend", '<div role="dialog" id="d"><b id="in"></b></div>');
    crossfade(link("in"), vi.fn());
    expect(link("d")).toHaveAttribute("data-swap-surface");
    expect(link("main")).not.toHaveAttribute("data-swap-surface");
  });

  it("changes at once outside a page, and without view transitions", () => {
    const change = vi.fn();
    crossfade(null, change);
    Reflect.deleteProperty(document, "startViewTransition");
    crossfade(link("button"), change);
    expect(change).toHaveBeenCalledTimes(2);
    expect(swaps).toHaveLength(0);
  });
});
