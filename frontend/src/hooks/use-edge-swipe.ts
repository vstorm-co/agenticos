"use client";

import { useEffect } from "react";

import { PHONE_QUERY } from "@/hooks/use-phone-layout";
import { haptic } from "@/lib/mobile/haptics";

/** How close to the left edge a drag has to start to pull the drawer out. */
export const EDGE = 24;
/** How far a finger travels sideways before the drag counts. */
export const PULL = 56;

/** Surfaces that own a horizontal drag of their own: the canvas pans, a code block scrolls. */
const OWNS_DRAG = ".react-flow, [data-no-edge-swipe]";

/** Whether something under the finger is scrolled sideways, so a swipe right scrolls it back first. */
function scrolledSideways(element: Element | null): boolean {
  for (let node = element; node !== null; node = node.parentElement) {
    if (node.scrollLeft > 0) return true;
  }
  return false;
}

/**
 * Open the navigation drawer with a swipe in from the left edge, and close it
 * with a swipe back, as a phone's own apps do.
 *
 * A drag counts once it has moved `PULL` px and twice as far sideways as up
 * or down, so scrolling a page that happens to start near the edge still
 * scrolls. Listens on the document, passively: it never blocks a scroll.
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
  useEffect(() => {
    if (target === null) return;
    const view = target.defaultView;
    let start: { x: number; y: number } | null = null;

    const onStart = (event: TouchEvent) => {
      const touch = event.touches[0];
      start = null;
      if (touch === undefined || event.touches.length > 1) return;
      if (view !== null && !view.matchMedia(PHONE_QUERY).matches) return;
      const under = event.target instanceof Element ? event.target : null;
      const owned = under?.closest(OWNS_DRAG) != null || scrolledSideways(under);
      if (!isOpen && (touch.clientX > EDGE || owned)) return;
      start = { x: touch.clientX, y: touch.clientY };
    };
    const onMove = (event: TouchEvent) => {
      const touch = event.touches[0];
      if (start === null || touch === undefined) return;
      const dx = touch.clientX - start.x;
      const dy = Math.abs(touch.clientY - start.y);
      if (Math.abs(dx) < PULL || Math.abs(dx) < dy * 2) return;
      start = null;
      if (!isOpen && dx > 0) {
        haptic("selection");
        open();
      } else if (isOpen && dx < 0) {
        close();
      }
    };
    const onEnd = () => {
      start = null;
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
    };
  }, [isOpen, open, close, target]);
}
