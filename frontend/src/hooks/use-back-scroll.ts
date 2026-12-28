"use client";

import { useLayoutEffect, type RefObject } from "react";

import { directionFor } from "@/lib/navigation-direction";

/** How long a page may take to grow back to the height it was left at. */
const WAIT_MS = 2000;

/** Where each page was left, for as long as the console stays open. */
const left = new Map<string, number>();

/**
 * Going back shows a page where it was left, as a browser does for a document:
 * the console scrolls `main`, which the browser does not remember.
 *
 * Data arrives after the route commits, so it waits for the page to be tall enough
 * and gives way to the reader's own scroll. A list whose row was opened is
 * brought back by `usePhoneRowReturn`, which also follows a row that moved.
 */
export function useBackScroll(main: RefObject<HTMLElement | null>, pathname: string): void {
  useLayoutEffect(() => {
    const viewport = main.current;
    if (!viewport) return;
    const target = directionFor(pathname) === "back" ? (left.get(pathname) ?? 0) : 0;
    let waiting = target > 0;
    const remember = () => {
      if (!waiting) left.set(pathname, viewport.scrollTop);
    };
    const release = () => {
      waiting = false;
      observer.disconnect();
      clearTimeout(timer);
    };
    const restore = () => {
      if (viewport.querySelector("[data-resumed]")) return release();
      if (viewport.scrollHeight - viewport.clientHeight < target) return;
      release();
      viewport.scrollTo({ top: target, behavior: "instant" });
    };
    const observer = new MutationObserver(restore);
    const timer = setTimeout(release, WAIT_MS);
    if (waiting) {
      observer.observe(viewport, { childList: true, subtree: true });
      restore();
    } else release();
    viewport.addEventListener("scroll", remember, { passive: true });
    viewport.addEventListener("pointerdown", release, { passive: true });
    viewport.addEventListener("wheel", release, { passive: true });
    return () => {
      release();
      viewport.removeEventListener("scroll", remember);
      viewport.removeEventListener("pointerdown", release);
      viewport.removeEventListener("wheel", release);
    };
  }, [main, pathname]);
}
