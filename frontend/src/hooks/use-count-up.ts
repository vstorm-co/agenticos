"use client";

import { useEffect, useState } from "react";

const DURATION_MS = 900;

/** A number that counts up to `target` once, and simply is it for a reader who asked for no motion. */
export function useCountUp(target: number): number {
  const [share, setShare] = useState(0);
  useEffect(() => {
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const started = performance.now();
    let frame = requestAnimationFrame(function step(now) {
      const passed = still ? 1 : Math.min(1, Math.max(0, now - started) / DURATION_MS);
      setShare(1 - (1 - passed) ** 3);
      if (passed < 1) frame = requestAnimationFrame(step);
    });
    return () => cancelAnimationFrame(frame);
  }, []);
  return target * share;
}
