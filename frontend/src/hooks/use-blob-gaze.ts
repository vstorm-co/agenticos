"use client";

import { useEffect, useRef, type RefObject } from "react";

import { useReducedMotion } from "@/hooks/use-reduced-motion";

/** How far the eyes travel, in the face's 100-unit box: enough to read as looking, not as sliding. */
const REACH_X = 3.2;
const REACH_Y = 2.2;
/** Beyond this distance from the face, in CSS pixels, the eyes are at their full reach. */
const FULL_REACH_PX = 240;

function isDrawn(element: unknown): element is SVGElement | HTMLElement {
  return element instanceof SVGElement || element instanceof HTMLElement;
}

/** Turns the eyes towards a point, or back to rest. */
function aimAt(element: SVGElement | HTMLElement, point: { x: number; y: number } | null) {
  let x = "0";
  let y = "0";
  if (point) {
    const box = element.getBoundingClientRect();
    const dx = point.x - (box.left + box.width / 2);
    const dy = point.y - (box.top + box.height / 2);
    const distance = Math.hypot(dx, dy);
    const scale = distance === 0 ? 0 : Math.min(1, distance / FULL_REACH_PX) / distance;
    x = (dx * scale * REACH_X).toFixed(2);
    y = (dy * scale * REACH_Y).toFixed(2);
  }
  element.style.setProperty("--gaze-x", x);
  element.style.setProperty("--gaze-y", y);
}

/**
 * Points a face's eyes at the pointer, wherever it is on the page.
 *
 * Writes `--gaze-x` and `--gaze-y` (face units) on the element; the face's
 * stylesheet turns them into a translation of the eyes. One listener, read in
 * an animation frame, and nothing at all under reduced motion - the eyes then
 * stay where they are drawn.
 *
 * `lookAt` replaces the pointer with a place the caller knows, in this page's
 * coordinates - blobby's window hears the cursor from the shell, wherever on the
 * desktop it is. `null` rests the eyes.
 */
export function useBlobGaze<T extends Element>(
  enabled: boolean,
  lookAt?: { x: number; y: number } | null,
): RefObject<T | null> {
  const ref = useRef<T>(null);
  const reduced = useReducedMotion();
  const told = lookAt !== undefined;
  const x = lookAt?.x;
  const y = lookAt?.y;
  useEffect(() => {
    const element = ref.current;
    if (!enabled || reduced || !told || !isDrawn(element)) return;
    aimAt(element, x === undefined || y === undefined ? null : { x, y });
  }, [enabled, reduced, told, x, y]);
  useEffect(() => {
    const element = ref.current;
    if (!enabled || told || reduced || !isDrawn(element)) return;
    let frame = 0;
    let pointer: { x: number; y: number } | null = null;
    const aim = () => {
      frame = 0;
      if (pointer) aimAt(element, pointer);
    };
    const move = (event: PointerEvent) => {
      pointer = { x: event.clientX, y: event.clientY };
      if (!frame) frame = window.requestAnimationFrame(aim);
    };
    const rest = () => {
      pointer = null;
      aimAt(element, null);
    };
    window.addEventListener("pointermove", move, { passive: true });
    document.documentElement.addEventListener("pointerleave", rest);
    return () => {
      window.removeEventListener("pointermove", move);
      document.documentElement.removeEventListener("pointerleave", rest);
      if (frame) window.cancelAnimationFrame(frame);
    };
  }, [enabled, reduced, told]);
  return ref;
}
