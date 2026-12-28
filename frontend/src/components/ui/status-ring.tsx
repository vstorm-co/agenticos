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
 *
 * The colour alone has to be learnt, so the word also shows, on the ring's
 * lower edge, on hover-capable desktops (`.status-ring-word`
 * in `globals.css`). Not a tooltip: a gallery card is covered by its own link,
 * and a tooltip trigger above it would take the card's click.
 */
export function StatusRing({
  tone,
  label,
  shape = "circle",
  quietLive = false,
  children,
  className,
}: {
  tone: RingTone;
  /** The status in words, read out in place of the colour. */
  label: string;
  /** Follows the picture inside: a round avatar or a rounded icon tile. */
  shape?: "circle" | "tile";
  /** In a list where nearly everything is in use, only the exceptions get a ring. */
  quietLive?: boolean;
  children: ReactNode;
  className?: string;
}) {
  return (
    <span
      data-status-ring={tone}
      className={cn(
        "relative inline-flex shrink-0 outline-2 outline-offset-2",
        shape === "circle" ? "rounded-full" : "rounded-xl",
        quietLive && tone === "live" ? "outline-transparent" : TONE[tone],
        className,
      )}
    >
      {children}
      {/* One element for both: what a screen reader reads, and the word
          that shows under the pointer. Transparent is not hidden. */}
      <span className="status-ring-word">{label}</span>
    </span>
  );
}
