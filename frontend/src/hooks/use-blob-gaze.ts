"use client";

import { useEffect, useRef, type RefObject } from "react";

import { useReducedMotion } from "@/hooks/use-reduced-motion";

/** How far the eyes travel, in the face's 100-unit box: enough to read as looking, not as sliding. */
const REACH_X = 3.2;
const REACH_Y = 2.2;
/** Beyond this distance from the face, in CSS pixels, the eyes are at their full reach. */
const FULL_REACH_PX = 240;

/**
 * Points a face's eyes at the pointer, wherever it is on the page.
 *
 * Writes `--gaze-x` and `--gaze-y` (face units) on the element; the face's
 * stylesheet turns them into a translation of the eyes. One listener, read in
 * an animation frame, and nothing at all under reduced motion - the eyes then
 * stay where they are drawn.
 */
export function useBlobGaze<T extends Element>(enabled: boolean): RefObject<T | null> {
  const ref = useRef<T>(null);
  const reduced = useReducedMotion();
  useEffect(() => {
    const element = ref.current;
    if (!enabled || reduced || !(element instanceof SVGElement || element instanceof HTMLElement))
      return;
    let frame = 0;
    let pointer: { x: number; y: number } | null = null;
    const aim = () => {
      frame = 0;
      if (!pointer) return;
      const box = element.getBoundingClientRect();
      const dx = pointer.x - (box.left + box.width / 2);
      const dy = pointer.y - (box.top + box.height / 2);
      const distance = Math.hypot(dx, dy);
      const reach = Math.min(1, distance / FULL_REACH_PX);
      const scale = distance === 0 ? 0 : reach / distance;
      element.style.setProperty("--gaze-x", (dx * scale * REACH_X).toFixed(2));
      element.style.setProperty("--gaze-y", (dy * scale * REACH_Y).toFixed(2));
    };
    const move = (event: PointerEvent) => {
      pointer = { x: event.clientX, y: event.clientY };
      if (!frame) frame = window.requestAnimationFrame(aim);
    };
    const rest = () => {
      pointer = null;
      element.style.setProperty("--gaze-x", "0");
      element.style.setProperty("--gaze-y", "0");
    };
    window.addEventListener("pointermove", move, { passive: true });
    document.documentElement.addEventListener("pointerleave", rest);
    return () => {
      window.removeEventListener("pointermove", move);
      document.documentElement.removeEventListener("pointerleave", rest);
      if (frame) window.cancelAnimationFrame(frame);
    };
  }, [enabled, reduced]);
  return ref;
}
