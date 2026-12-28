import type { ReactNode } from "react";

import type { RingTone } from "@/components/ui/status-ring";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

const DOT: Record<RingTone, string> = {
  live: "bg-success",
  draft: "bg-warning",
  off: "bg-muted-foreground/50",
};

/** The band's box: out to the card's own edges, above its text. */
const BAND =
  "bg-muted border-border pointer-events-none relative -mx-4 -mt-4 mb-4 h-31 max-w-none shrink-0 overflow-hidden rounded-t-[0.8125rem] border-b"; // i18n-exempt: class names, not copy

/**
 * The top of an app's card: its own page, small, with its state on the corner.
 * Other resources are told apart by an icon beside their name. The drawing
 * repeats the page the card opens, so it is hidden from assistive technology;
 * the chip is not.
 */
export function PreviewBand({ chip, children }: { chip?: ReactNode; children: ReactNode }) {
  return (
    <div data-slot="preview-band" className={BAND}>
      <div aria-hidden className="absolute inset-0">
        {children}
      </div>
      {chip}
    </div>
  );
}

/** The band's place while the list loads. */
export function PreviewBandLoading() {
  return <Skeleton data-slot="preview-band" className={cn(BAND, "rounded-b-none max-md:hidden")} />;
}

/** A state or a count on the band's corner; `tone` puts a dot before a state. */
export function PreviewChip({ tone, children }: { tone?: RingTone; children: ReactNode }) {
  return (
    <span
      data-preview-status={tone}
      className="bg-card/90 text-foreground absolute end-3 top-3 flex h-6.5 items-center gap-2 rounded-full px-3 text-xs font-medium first-letter:uppercase"
    >
      {tone && <span aria-hidden className={cn("size-2 shrink-0 rounded-full", DOT[tone])} />}
      <span className="first-letter:uppercase">{children}</span>
    </span>
  );
}
