import { cn } from "@/lib/utils";

import styles from "./run-ring.module.css";

/**
 * Work under way, and work finished: a ring that turns, then closes and is ticked.
 *
 * One shape for both, so the end of the work is seen where its running was.
 * Decorative: whatever stands beside it says the same in words.
 */
export function RunRing({ done = false, className }: { done?: boolean; className?: string }) {
  return (
    <svg
      viewBox="0 0 20 20"
      aria-hidden
      data-run-ring={done ? "done" : "running"}
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={cn(styles.ring, done && styles.done, className)}
    >
      <circle className={styles.track} cx="10" cy="10" r="8" />
      <circle className={styles.arc} cx="10" cy="10" r="8" pathLength={100} />
      <path className={styles.tick} d="M6.4 10.3l2.4 2.4 4.8-5" pathLength={100} />
    </svg>
  );
}
