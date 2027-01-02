"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";

import { prefersReducedMotion } from "@/lib/motion";

/** How long a frame waits before painting more text: ~30 fps, enough to read as flow. */
const FRAME_MS = 32;
/** The share of what is waiting that each paint adds: a reply played back reads slower. */
const REPLAY_SHARE = 0.1;
const LIVE_SHARE = 0.25;
const LONGEST_WORD = 16;

export function wordCut(text: string, cut: number): number {
  let end = cut;
  while (end < text.length && end - cut < LONGEST_WORD && !/\s/.test(text.charAt(end))) end += 1;
  return end;
}

/** Never cut between the two halves of a surrogate pair - an emoji would flash as `�`. */
function safeCut(text: string, length: number): number {
  const code = text.charCodeAt(length - 1);
  return code >= 0xd800 && code <= 0xdbff ? length + 1 : length;
}

/**
 * Even out a live answer: a provider sends it in bursts, and each paint adds
 * whole words until it has caught up. A restored answer is visible immediately,
 * and a gap in the stream must never hide the last word or keep a timer alive.
 */
export function useSmoothText(text: string, streaming: boolean, replay = false): string {
  const [shown, setShown] = useState(() => (replay ? 0 : text.length));
  const target = useRef(text);
  const lastPaint = useRef(0);
  useLayoutEffect(() => {
    target.current = text;
  }, [text]);

  const animate = (streaming || replay) && shown < text.length && !prefersReducedMotion();
  useEffect(() => {
    if (!animate) return;
    let frame: number;
    const step = (now: number) => {
      if (now - lastPaint.current >= FRAME_MS) {
        lastPaint.current = now;
        const value = target.current;
        setShown((current) => {
          if (current >= value.length) return value.length;
          const share = replay ? REPLAY_SHARE : LIVE_SHARE;
          const next = current + Math.ceil((value.length - current) * share);
          return safeCut(value, wordCut(value, next));
        });
      }
      frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [animate, replay]);

  return animate ? text.slice(0, shown) : text;
}
