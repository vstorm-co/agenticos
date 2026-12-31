import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";
import { crossfade, fadeIn, isSwapping, pageArrived, swapOnClick, turnChat } from "./page-swap";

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
  await Promise.all(swaps.map((swap) => swap.update));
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

  it("changes a dialog's tab at once, fading in its new panel and not the dialog", async () => {
    link("main").insertAdjacentHTML(
      "beforeend",
      '<div role="dialog" id="d"><b id="in"></b><p class="tab-panel" id="panel" data-state="active"><i class="tab-panel" id="inner" data-state="active"></i></p></div>',
    );
    const animate = vi.fn();
    link("panel").animate = animate;
    link("inner").animate = vi.fn();
    const change = vi.fn();
    crossfade(link("in"), change);
    expect(change).toHaveBeenCalledOnce();
    expect(swaps).toHaveLength(0);

    await new Promise((resolve) => requestAnimationFrame(resolve));
    expect(animate).toHaveBeenCalledOnce();
    expect(link("inner").animate).not.toHaveBeenCalled();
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

describe("a tab whose view comes a moment later", () => {
  it("holds the old one until the new one is drawn", async () => {
    let done = false;
    crossfade(link("button"), () => {
      setTimeout(() => link("main").append("next"), 20);
    });
    void swaps[0]!.update.then(() => (done = true));
    await new Promise((resolve) => setTimeout(resolve, 5));
    expect(done).toBe(false);
    await swaps[0]!.update;
    expect(link("main")).toHaveTextContent("next");
  });

  it("does not cover a dialog open above it", () => {
    document.body.insertAdjacentHTML("beforeend", '<div role="dialog" data-state="open"></div>');
    const change = vi.fn();
    crossfade(link("button"), change);
    expect(change).toHaveBeenCalledOnce();
    expect(swaps).toHaveLength(0);
  });
});

describe("a tab that is a link to the page it is on", () => {
  beforeEach(() => {
    link("tab").setAttribute("href", "/agents?tab=x");
  });

  it("fades, and is followed once", async () => {
    click("tab");
    expect(root).toHaveAttribute("data-page-swap", "fade");
    await swaps[0]!.update;
    expect(followed).toHaveBeenCalledOnce();
  });

  it("has nothing to turn to when it is the open one", () => {
    link("tab").setAttribute("aria-current", "page");
    click("tab");
    expect(swaps).toHaveLength(0);
  });
});

describe("a button that switches views", () => {
  beforeEach(() => {
    link("main").insertAdjacentHTML(
      "beforeend",
      `<div data-view-switch><button id="on" aria-pressed="true">A</button>
        <button id="off" aria-pressed="false">B</button>
        <button id="menu" aria-haspopup="menu">More</button></div>
      <button id="raw" data-view-switch="toggle" aria-pressed="true">Raw</button>`,
    );
  });

  it("fades to the other view", async () => {
    click("off");
    expect(followed).not.toHaveBeenCalled();
    await swaps[0]!.update;
    expect(followed).toHaveBeenCalledOnce();
  });

  it("leaves the view already open, and what opens a menu", () => {
    click("on");
    click("menu");
    expect(swaps).toHaveLength(0);
  });

  it("fades back from a view it turned on itself", () => {
    click("raw");
    expect(swaps).toHaveLength(1);
  });
});

describe("another conversation", () => {
  beforeEach(() => {
    link("main").insertAdjacentHTML("beforeend", '<section id="pane" data-chat-pane></section>');
    vi.spyOn(link("pane"), "getClientRects").mockReturnValue([{}] as unknown as DOMRectList);
  });

  it("holds the old one until the new messages are in, beside a list that stays", async () => {
    const opened = turnChat(() => {
      link("pane").innerHTML = '<div id="log" aria-busy="true"></div>';
      setTimeout(() => link("log").removeAttribute("aria-busy"), 30);
      return "next";
    });
    expect(link("pane")).toHaveAttribute("data-swap-surface");
    await swaps[0]!.update;
    expect(link("log")).not.toHaveAttribute("aria-busy");
    await expect(opened).resolves.toBe("next");
  });

  it("lets go of one that is slow", async () => {
    void turnChat(() => {
      link("pane").innerHTML = '<div id="log" aria-busy="true"></div>';
    });
    await swaps[0]!.update;
    expect(link("log")).toHaveAttribute("aria-busy");
  });

  it("turns the whole page where the list and the chat take turns", () => {
    vi.spyOn(link("pane"), "getClientRects").mockReturnValue([] as unknown as DOMRectList);
    void turnChat(vi.fn());
    expect(link("main")).toHaveAttribute("data-swap-surface");
  });

  it("opens at once on a page still sliding in, and away from the chat", async () => {
    const change = vi.fn();
    click("card");
    void turnChat(change);
    link("pane").remove();
    void turnChat(change);
    expect(change).toHaveBeenCalledTimes(2);
    expect(swaps).toHaveLength(1);
  });

  it("passes on a refusal", async () => {
    link("pane").remove();
    await expect(turnChat(() => Promise.reject(new Error("gone")))).rejects.toThrow("gone");
  });
});

describe("messages that come after their placeholder", () => {
  const animate = vi.fn();
  const node = Object.assign(document.createElement("div"), { animate });
  afterEach(() => animate.mockClear());

  it("fade in", () => {
    fadeIn(node);
    fadeIn(document.createElement("div"));
    fadeIn(null);
    expect(animate).toHaveBeenCalledOnce();
  });

  it("leave it to a swap about to show them, and to reduced motion", async () => {
    crossfade(link("button"), () => fadeIn(node));
    await swaps[0]!.update;
    root.dataset.motion = "reduce";
    fadeIn(node);
    delete root.dataset.motion;
    expect(animate).not.toHaveBeenCalled();
  });
});
