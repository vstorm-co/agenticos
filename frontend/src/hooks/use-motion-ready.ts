"use client";

import { useEffect, useState } from "react";

/**
 * Whether the first painted frame has passed, so a size change now is
 * somebody's doing and may animate.
 *
 * A column's restored state - a collapse read from `localStorage`, the chat's
 * own default - arrives in the renders right after mount. Animating that would
 * replay a collapse on every reload; holding motion back until a frame has
 * been painted makes the arrival a jump and everything after it a transition.
 */
export function useMotionReady(): boolean {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const frame = window.requestAnimationFrame(() => setReady(true));
    return () => window.cancelAnimationFrame(frame);
  }, []);
  return ready;
}
