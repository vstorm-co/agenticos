import { useEffect, useRef } from "react";

/** How long to wait before each look; the last one repeats. */
export const RECOVERY_WAITS_MS = [1_000, 3_000, 6_000, 15_000] as const;

/**
 * Looks for a turn this tab lost sight of until it is back, by itself.
 *
 * Its live stream is asked for and its transcript read, further apart each time:
 * a turn ends when it ends, and nobody should have to press a button to see it.
 */
export function useTurnRecovery(waiting: boolean, look: () => Promise<unknown>): void {
  const latest = useRef(look);
  useEffect(() => {
    latest.current = look;
  });
  useEffect(() => {
    if (!waiting) return;
    let timer: ReturnType<typeof setTimeout>;
    let stopped = false;
    const next = (tried: number) => {
      const wait = RECOVERY_WAITS_MS[Math.min(tried, RECOVERY_WAITS_MS.length - 1)];
      timer = setTimeout(() => {
        void latest
          .current()
          .catch(() => undefined)
          .then(() => {
            if (!stopped) next(tried + 1);
          });
      }, wait);
    };
    next(0);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [waiting]);
}
