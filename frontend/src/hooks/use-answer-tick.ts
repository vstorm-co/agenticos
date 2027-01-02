"use client";

import { useEffect, useState } from "react";

import { useChanged } from "@/hooks/use-changed";

/** How long the tick stands where Stop was. */
export const ANSWER_TICK_MS = 1100;

/**
 * Whether to show, for a moment, that the answer has just come.
 *
 * `scope` is the conversation: opening a finished one while another was being
 * answered ends the work on screen without anything having been finished here.
 */
export function useAnswerTick(working: boolean, scope: string | undefined): boolean {
  const [before, setBefore] = useState(working);
  const [ticked, setTicked] = useState(false);
  const moved = useChanged(scope);
  if (moved || before !== working) {
    setBefore(working);
    setTicked(!moved && before && !working);
  }
  useEffect(() => {
    if (!ticked) return;
    const timer = setTimeout(() => setTicked(false), ANSWER_TICK_MS);
    return () => clearTimeout(timer);
  }, [ticked]);
  return ticked;
}
