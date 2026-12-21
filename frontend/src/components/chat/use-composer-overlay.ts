"use client";

import { useEffect, useRef, useState } from "react";

/** A popover positioned against the shrinking keyboard moves twice on iOS.
 * Let the composer dock first. Hardware keyboards take the immediate path. */
export function useComposerOverlay() {
  const [open, show] = useState(false);
  const frame = useRef<number | null>(null);
  function cancel() {
    if (frame.current !== null) cancelAnimationFrame(frame.current);
    frame.current = null;
  }
  useEffect(() => cancel, []);

  function setOpen(next: boolean) {
    cancel();
    const root = document.documentElement;
    const rest = parseFloat(root.style.getPropertyValue("--keyboard-rest-height"));
    const viewport = window.visualViewport;
    const height = () =>
      root.dataset.shell === "ios" || !viewport
        ? window.innerHeight
        : viewport.height * viewport.scale;
    if (!next || !(rest > height() + 2)) {
      show(next);
      return;
    }
    const field = document.activeElement;
    if (field instanceof HTMLElement && field.closest("[data-chat-dock]")) field.blur();
    const start = performance.now();
    const settled = () => {
      if (root.hasAttribute("data-typing")) {
        frame.current = null;
        return;
      }
      // A keyboard change or rotation can make the original height unreachable.
      if (rest > height() + 2 && performance.now() - start < 450) {
        frame.current = requestAnimationFrame(settled);
        return;
      }
      frame.current = null;
      show(true);
    };
    frame.current = requestAnimationFrame(settled);
  }

  return [open, setOpen] as const;
}
