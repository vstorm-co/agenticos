"use client";

import { useEffect, useRef } from "react";

import { PHONE_QUERY } from "@/hooks/use-phone-layout";
import { haptic } from "@/lib/mobile/haptics";

/** How close to the left edge a drag has to start to pull the drawer out. */
export const EDGE = 64;
/** How far a finger travels sideways before the drawer takes the drag. */
export const SLOP = 8;
/** A release this fast (px/ms) finishes the gesture whichever way it was heading. */
export const FLING = 0.4;
/** A finger held still before release is no longer flinging the drawer. */
const FLING_WINDOW_MS = 80;
/** How long the drawer takes to settle after the finger lifts. */
export const SETTLE_MS = 220;
/** The drawer's width when it cannot be measured yet: `w-72`. */
const FALLBACK_WIDTH = 288;

/** Surfaces that own a horizontal drag of their own: the canvas pans, a code block scrolls. */
const OWNS_DRAG =
  ".react-flow, [data-no-edge-swipe], pre, table, input, textarea, [contenteditable='true']";

/** Whether something under the finger is scrolled sideways, so a swipe right scrolls it back first. */
function scrolledSideways(element: Element | null): boolean {
  for (let node = element; node !== null; node = node.parentElement) {
    if (node.scrollLeft !== 0) return true;
  }
  return false;
}

/**
 * Pull the navigation drawer out from the left edge, and push it back, with
 * the drawer under the finger the whole way, as a phone's own apps do.
 *
 * A drag belongs to the drawer once it has moved `SLOP` px and twice as far
 * sideways as up or down, so scrolling a page that happens to start near the
 * edge still scrolls. While it does, the drawer's offset and the overlay's
 * strength are written to the document root as `--edge-drawer-offset` and
 * `--edge-drawer-progress` under `data-edge-drawer="drag"` - no React render
 * per frame. On release it settles open or shut: past half way, or flung, it
 * finishes; otherwise it springs back. Listens on the document, passively: it
 * never blocks a scroll.
 */
export function useEdgeSwipe({
  isOpen,
  open,
  close,
  target = typeof document === "undefined" ? null : document,
}: {
  isOpen: boolean;
  open: () => void;
  close: () => void;
  target?: Document | null;
}): void {
  // Read through a ref: opening mid-drag flips `isOpen`, and resubscribing
  // then would drop the finger the drawer is following.
  const latest = useRef({ isOpen, open, close });
  useEffect(() => {
    latest.current = { isOpen, open, close };
  });
  useEffect(() => {
    if (target === null) return;
    const view = target.defaultView;
    const root = target.documentElement;
    let start: { x: number; y: number } | null = null;
    let opening = false;
    let engaged = false;
    let offset = 0;
    let releaseFrame: number | null = null;
    let last = { x: 0, t: 0 };
    let velocity = 0;
    let settling: ReturnType<typeof setTimeout> | null = null;

    // Opening mounts the panel mid-gesture. Measure it once it exists, before
    // writing the next transform, without forcing a layout on every move.
    let measuredWidth: number | undefined;
    const width = () => {
      measuredWidth ??= target
        .querySelector("[data-edge-drawer-panel]")
        ?.getBoundingClientRect().width;
      return measuredWidth || FALLBACK_WIDTH;
    };
    const paint = (next: number, drawer: number) => {
      offset = Math.min(0, Math.max(-drawer, next));
      root.style.setProperty("--edge-drawer-offset", `${offset}px`);
      root.style.setProperty("--edge-drawer-progress", String(1 + offset / drawer));
    };
    const release = () => {
      releaseFrame = null;
      root.removeAttribute("data-edge-drawer");
      root.style.removeProperty("--edge-drawer-offset");
      root.style.removeProperty("--edge-drawer-progress");
    };

    const onEnd = (event: TouchEvent) => {
      const was = engaged;
      start = null;
      engaged = false;
      if (!was) return;
      const drawer = width();
      const speed = event.timeStamp - last.t <= FLING_WINDOW_MS ? velocity : 0;
      const shut =
        event.type === "touchend"
          ? speed < -FLING || (speed <= FLING && offset < -drawer / 2)
          : opening;
      const still = root.getAttribute("data-motion") === "reduce";
      root.setAttribute("data-edge-drawer", "settle");
      paint(shut ? -drawer : 0, drawer);
      settling = setTimeout(
        () => {
          settling = null;
          if (shut) {
            // Shut while the drawer still sits off-screen with no animation,
            // so the sheet leaves at once rather than sliding out again; the
            // root is let go once it has.
            latest.current.close();
            if (view) releaseFrame = view.requestAnimationFrame(release);
            else release();
            return;
          }
          // Settled open: the sheet's own entrance has been played by the
          // finger, and must not run again once the root lets go of it.
          for (const part of target.querySelectorAll(
            "[data-edge-drawer-panel], [data-edge-drawer-overlay]",
          ))
            part.setAttribute("data-edge-settled", "");
          release();
        },
        still ? 0 : SETTLE_MS,
      );
    };

    const onStart = (event: TouchEvent) => {
      // A pinch cancels the drag just like a system interruption.
      if (engaged) {
        onEnd(event);
        return;
      }
      const touch = event.touches[0];
      start = null;
      engaged = false;
      if (touch === undefined || event.touches.length > 1 || settling !== null) return;
      if (view !== null && !view.matchMedia(PHONE_QUERY).matches) return;
      const under = event.target instanceof Element ? event.target : null;
      opening = !latest.current.isOpen;
      if (opening && (touch.clientX > EDGE || under?.closest(OWNS_DRAG) || scrolledSideways(under)))
        return;
      if (releaseFrame !== null) {
        view?.cancelAnimationFrame(releaseFrame);
        release();
      }
      measuredWidth = undefined;
      velocity = 0;
      start = { x: touch.clientX, y: touch.clientY };
      last = { x: touch.clientX, t: event.timeStamp };
    };
    const onMove = (event: TouchEvent) => {
      const touch = event.touches[0];
      if (start === null || touch === undefined) return;
      const dx = touch.clientX - start.x;
      if (!engaged) {
        const dy = Math.abs(touch.clientY - start.y);
        if (Math.abs(dx) < SLOP && dy < SLOP) return;
        // Decide once. A scroll that later curves towards the edge stays a scroll.
        if (Math.abs(dx) < dy * 2 || (opening ? dx < 0 : dx > 0)) {
          start = null;
          return;
        }
        engaged = true;
        root.setAttribute("data-edge-drawer", "drag");
        if (opening) {
          haptic("selection");
          latest.current.open();
        }
      }
      const elapsed = event.timeStamp - last.t;
      if (elapsed > 0) velocity = (touch.clientX - last.x) / elapsed;
      last = { x: touch.clientX, t: event.timeStamp };
      const drawer = width();
      // A thumb can start well inside the screen. Only its travel moves the panel.
      paint(opening ? dx - drawer : dx, drawer);
    };
    const options = { capture: true, passive: true };
    target.addEventListener("touchstart", onStart, options);
    target.addEventListener("touchmove", onMove, options);
    target.addEventListener("touchend", onEnd, options);
    target.addEventListener("touchcancel", onEnd, options);
    return () => {
      target.removeEventListener("touchstart", onStart, options);
      target.removeEventListener("touchmove", onMove, options);
      target.removeEventListener("touchend", onEnd, options);
      target.removeEventListener("touchcancel", onEnd, options);
      if (settling !== null) clearTimeout(settling);
      if (releaseFrame !== null) view?.cancelAnimationFrame(releaseFrame);
      release();
    };
  }, [target]);
}
