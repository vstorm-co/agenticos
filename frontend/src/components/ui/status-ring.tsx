import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/** Whether a resource is in use, waiting to be, or put away. */
export type RingTone = "live" | "draft" | "off";

const TONE: Record<RingTone, string> = {
  live: "outline-success",
  draft: "outline-warning",
  off: "outline-muted-foreground/40 outline-dashed",
};

/**
 * A resource's state as a ring round its picture, instead of a labelled badge.
 *
 * A gallery card already names the thing, says who can reach it and what it
 * does; a status word beside all that was one more line to read for a fact the
 * colour of the ring gives at a glance - green in use, amber a draft, dashed
 * put away. The word stays for a screen reader, and the page's status filter
 * shows the same colours as its legend.
 */
export function StatusRing({
  tone,
  label,
  shape = "circle",
  children,
  className,
}: {
  tone: RingTone;
  /** The status in words, read out in place of the colour. */
  label: string;
  /** Follows the picture inside: a round avatar or a rounded icon tile. */
  shape?: "circle" | "tile";
  children: ReactNode;
  className?: string;
}) {
  return (
    <span
      data-status-ring={tone}
      className={cn(
        "relative inline-flex shrink-0 outline-2 outline-offset-2",
        shape === "circle" ? "rounded-full" : "rounded-xl",
        TONE[tone],
        className,
      )}
    >
      {children}
      <span className="sr-only">{label}</span>
    </span>
  );
}
