import { flushSync } from "react-dom";

import { PHONE_QUERY } from "@/hooks/use-phone-layout";
import { stripLocale } from "@/lib/active-route";
import { navigationDestination } from "@/lib/navigation-progress";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";

/**
 * One page, or one tab, turning into the next.
 *
 * The App Router replaces a page within a frame or two, which reads as a cut. A
 * view transition keeps a picture of what is being left, so the two can overlap:
 * a page slides the way its entry lies in the menu, a tab crossfades in place.
 * Only the sheet the page lies on is captured - the navigation stays live and
 * clickable - and `globals.css` draws the motion.
 */

/** The browser paints nothing while a transition waits, so a slow page is not waited for. */
const MAX_HOLD_MS = 180;
/** A thumb expects an answer sooner than a pointer does. */
const PHONE_HOLD_MS = 100;
const SWAP = "data-page-swap";
const SURFACE = "data-swap-surface";

type Swap = "slide" | "fade" | "cut";

const maxHold = () => (window.matchMedia?.(PHONE_QUERY).matches ? PHONE_HOLD_MS : MAX_HOLD_MS);

let running: ViewTransition | null = null;
let arrived: (() => void) | null = null;
let replaying = false;
/** Updates whose result nobody sees yet: the page on screen is still the picture. */
let holding = 0;

function canSwap(surface: Element): boolean {
  const root = document.documentElement;
  // The picture lies over everything, so it would cover a dialog closing above it.
  const covered = [...document.querySelectorAll('[role="dialog"][data-state="open"]')].some(
    (dialog) => !dialog.contains(surface),
  );
  return (
    !covered &&
    typeof document.startViewTransition === "function" &&
    document.visibilityState === "visible" &&
    root.dataset.motion !== "reduce" &&
    !root.hasAttribute("data-phone-pop") &&
    !root.hasAttribute("data-edge-drawer") &&
    document.querySelector("[data-edge-drawer-panel]") === null
  );
}

function start(kind: Swap, surface: HTMLElement, update: () => void | Promise<void>): void {
  const root = document.documentElement;
  // A second click before the first swap ended: finish that one where it was going.
  running?.skipTransition();
  document.querySelector(`[${SURFACE}]`)?.removeAttribute(SURFACE);
  root.setAttribute(SWAP, kind);
  surface.setAttribute(SURFACE, "");
  const transition = document.startViewTransition(async () => {
    holding += 1;
    try {
      await update();
    } finally {
      holding -= 1;
    }
  });
  running = transition;
  // Skipping rejects `ready`; the page has changed all the same.
  transition.ready.catch(() => undefined);
  const settle = () => {
    if (running !== transition) return;
    running = null;
    root.removeAttribute(SWAP);
    surface.removeAttribute(SURFACE);
  };
  transition.finished.then(settle, settle);
}

const pause = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/**
 * Makes a change and waits for it to show in `surface`, no longer than a hold.
 *
 * A tab kept in the address changes nothing by itself: the router renders it a
 * moment later, and a picture taken before that is of the tab being left.
 */
async function shown(surface: Element, change: () => void): Promise<void> {
  let seen: (() => void) | undefined;
  const mutated = new Promise<void>((resolve) => (seen = resolve));
  const watch = new MutationObserver(() => seen!());
  watch.observe(surface, {
    subtree: true,
    childList: true,
    characterData: true,
    attributeFilter: ["aria-selected", "aria-pressed", "aria-checked", "aria-current", "hidden"],
  });
  flushSync(change);
  if (watch.takeRecords().length === 0) await Promise.race([mutated, pause(maxHold())]);
  watch.disconnect();
}

/**
 * Shows another tab of the sheet `from` lies on, crossfading the two.
 *
 * What floats changes at once and its new panel fades in by itself: a picture of a
 * dialog fades with its own surface, which let the page show through half-way.
 */
export function crossfade(from: Element | null, change: () => void): void {
  const surface = from?.closest<HTMLElement>('[role="dialog"], [data-chat-pane], #main');
  if (surface?.matches('[role="dialog"]')) {
    change();
    requestAnimationFrame(() => {
      for (const panel of surface.querySelectorAll<HTMLElement>('.tab-panel[data-state="active"]'))
        if (!panel.parentElement?.closest(".tab-panel")) fadeIn(panel);
    });
    return;
  }
  // What lies in the top layer is in no picture of the page; it turns its own views.
  if (!surface || from?.closest("[popover]") || !canSwap(surface)) {
    change();
    return;
  }
  start("fade", surface, () => shown(surface, change));
}

/**
 * Turns the open conversation into another, leaving the list beside it alone.
 *
 * Opening one empties the transcript before it reads the next, so the old one is
 * held until the new messages are in. A slow one lets go to its placeholder, and
 * `fadeIn` brings the messages when they come.
 *
 * A `"cut"` is held the same way and then simply changes: from one room to the next
 * the frame is the same, and only the name and the messages are not.
 */
export function turnChat<T>(
  change: () => T | Promise<T>,
  kind: "fade" | "cut" = "fade",
): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const run = () => void Promise.resolve(change()).then(resolve, reject);
    const pane = document.querySelector<HTMLElement>("[data-chat-pane]");
    // On a phone the pane is not there while its list is; and a page still sliding
    // in is turning already.
    const surface = pane?.getClientRects().length ? pane : document.getElementById("main");
    const sliding = document.documentElement.getAttribute(SWAP) === "slide";
    if (!pane || !surface || sliding || !canSwap(surface)) return run();
    start(kind, surface, async () => {
      const until = performance.now() + maxHold();
      await shown(surface, run);
      while (surface.querySelector('[aria-busy="true"]') && performance.now() < until)
        await pause(8);
    });
  });
}

/** Brings in what a placeholder stood for, unless a held swap is about to show it. */
export function fadeIn(node: HTMLElement | null): void {
  if (holding > 0 || document.documentElement.dataset.motion === "reduce") return;
  node?.animate?.([{ opacity: 0 }, { opacity: 1 }], { duration: 200, easing: "ease" });
}

/** Whether a page swap is already drawing the page that just arrived. */
export function isSwapping(): boolean {
  return document.documentElement.hasAttribute(SWAP);
}

/** The page asked for is on screen; `PageTransition` says so as it commits. */
export function pageArrived(): void {
  arrived?.();
}

/** Which way the next page lies: along the menu it was picked from, or onward. */
function offset(anchor: Element): [x: number, y: number] {
  const current = anchor.closest("nav, aside")?.querySelector('[aria-current="page"]');
  if (!current) return anchor.matches("[data-phone-back]") ? [-1, 0] : [0, 1];
  const from = current.getBoundingClientRect();
  const to = anchor.getBoundingClientRect();
  if (Math.abs(from.top - to.top) > 4) return [0, Math.sign(to.top - from.top)];
  return [Math.sign(to.left - from.left), 0];
}

/**
 * Holds a click for the frame its page is captured in, then lets the same click
 * through, so the link's or button's own handlers do the work.
 *
 * Console links do this by themselves. Buttons do inside `data-view-switch`: views
 * of one thing, or with `"toggle"` a button that turns its own view on and off.
 */
export function swapOnClick(event: MouseEvent): void {
  if (replaying || event.defaultPrevented || event.button !== 0) return;
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  const clicked = event.target;
  if (!(clicked instanceof Element)) return;
  const anchor = clicked.closest("a[href]");
  const replay = () => {
    replaying = true;
    clicked.dispatchEvent(new MouseEvent(event.type, event));
    replaying = false;
  };
  if (!(anchor instanceof HTMLAnchorElement)) {
    const control = clicked.closest("button");
    const views = control?.closest("[data-view-switch]");
    if (!control || !views || control.hasAttribute("aria-haspopup")) return;
    // One of several, and already the one on screen.
    const chosen = control.matches(
      '[aria-pressed="true"], [aria-selected="true"], [aria-checked="true"]',
    );
    if (chosen && views.getAttribute("data-view-switch") !== "toggle") return;
    event.preventDefault();
    event.stopImmediatePropagation();
    crossfade(control, replay);
    return;
  }
  if ((anchor.target && anchor.target !== "_self") || anchor.hasAttribute("download")) return;
  const target = navigationDestination(anchor.href);
  if (!target) return;
  const tab = anchor.closest("[data-tab-indicator]") !== null;
  const samePage = stripLocale(target.pathname) === stripLocale(window.location.pathname);
  // Of the links within a page, only its tabs change what is on it.
  if (samePage && (!tab || anchor.getAttribute("aria-current") === "page")) return;
  const surface = document.getElementById("main");
  // An unsaved draft asks first, and the question must not wait under a picture.
  const drafts = Object.keys(useUnsavedChangesStore.getState().sources).length > 0;
  if (!surface || drafts || !canSwap(surface)) return;

  event.preventDefault();
  event.stopImmediatePropagation();
  if (samePage) {
    crossfade(anchor, replay);
    return;
  }
  const [x, y] = offset(anchor);
  surface.ownerDocument.documentElement.style.setProperty("--swap-x", `${x}`);
  surface.ownerDocument.documentElement.style.setProperty("--swap-y", `${y}`);
  // A strip of tabs stays where it is while the page under it changes.
  start(tab ? "fade" : "slide", surface, async () => {
    const landed = new Promise<boolean>((resolve) => {
      arrived = () => resolve(true);
      setTimeout(() => resolve(false), maxHold());
    });
    replay();
    const here = await landed;
    arrived = null;
    // Let go of a slow page: it gets the plain entrance when it comes.
    if (!here) {
      document.documentElement.removeAttribute(SWAP);
      running?.skipTransition();
    }
  });
}
