"use client";

import { useEffect, useState } from "react";

/** How long something that has just ended keeps its mark. */
export const JUST_ENDED_MS = 2400;

/**
 * Which of these were at work a moment ago and no longer are.
 *
 * `working` names what is at work now. One that leaves it is returned for a
 * short while, so its end can be drawn; one that comes back is not.
 */
export function useJustEnded(working: readonly string[]): ReadonlySet<string> {
  const key = working.join("\n");
  const [seen, setSeen] = useState(key);
  const [ended, setEnded] = useState<ReadonlySet<string>>(new Set());
  if (seen !== key) {
    const now = new Set(working);
    const left = seen.split("\n").filter((id) => id !== "" && !now.has(id));
    setSeen(key);
    setEnded(new Set([...ended, ...left].filter((id) => !now.has(id))));
  }
  useEffect(() => {
    if (ended.size === 0) return;
    const timer = setTimeout(() => setEnded(new Set()), JUST_ENDED_MS);
    return () => clearTimeout(timer);
  }, [ended]);
  return ended;
}
