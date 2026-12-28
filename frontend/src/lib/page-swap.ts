import { flushSync } from "react-dom";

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
const SWAP = "data-page-swap";
const SURFACE = "data-swap-surface";

type Swap = "slide" | "fade";

let running: ViewTransition | null = null;
let arrived: (() => void) | null = null;
let replaying = false;

function canSwap(): boolean {
  const root = document.documentElement;
  return (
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
  const transition = document.startViewTransition(update);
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

/** Shows another tab of the sheet or dialog `from` sits in, crossfading the two. */
export function crossfade(from: Element | null, change: () => void): void {
  const surface = from?.closest<HTMLElement>('[role="dialog"], #main');
  if (!surface || !canSwap()) {
    change();
    return;
  }
  start("fade", surface, () => flushSync(change));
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
 * Holds a click on a console link for the frame its page is captured in, then
 * lets the same click through, so the link's own handlers do the navigating.
 */
export function swapOnClick(event: MouseEvent): void {
  if (replaying || event.defaultPrevented || event.button !== 0) return;
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  const clicked = event.target;
  const anchor = clicked instanceof Element ? clicked.closest("a[href]") : null;
  if (!clicked || !(anchor instanceof HTMLAnchorElement)) return;
  if ((anchor.target && anchor.target !== "_self") || anchor.hasAttribute("download")) return;
  const target = navigationDestination(anchor.href);
  if (!target || stripLocale(target.pathname) === stripLocale(window.location.pathname)) return;
  const surface = document.getElementById("main");
  // An unsaved draft asks first, and the question must not wait under a picture.
  const drafts = Object.keys(useUnsavedChangesStore.getState().sources).length > 0;
  if (!surface || drafts || !canSwap()) return;

  event.preventDefault();
  event.stopImmediatePropagation();
  const [x, y] = offset(anchor);
  surface.ownerDocument.documentElement.style.setProperty("--swap-x", `${x}`);
  surface.ownerDocument.documentElement.style.setProperty("--swap-y", `${y}`);
  // A strip of tabs stays where it is while the page under it changes.
  start(anchor.closest("[data-tab-indicator]") ? "fade" : "slide", surface, async () => {
    const landed = new Promise<boolean>((resolve) => {
      arrived = () => resolve(true);
      setTimeout(() => resolve(false), MAX_HOLD_MS);
    });
    replaying = true;
    clicked.dispatchEvent(new MouseEvent(event.type, event));
    replaying = false;
    const here = await landed;
    arrived = null;
    // Let go of a slow page: it gets the plain entrance when it comes.
    if (!here) {
      document.documentElement.removeAttribute(SWAP);
      running?.skipTransition();
    }
  });
}
