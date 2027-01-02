import type { ComponentProps } from "react";

import { cn } from "@/lib/utils";

/** A count beside the word it counts. Its own ground, so it does not read as part of the label. */
export function CountPill({ className, ...props }: ComponentProps<"span">) {
  return (
    <span
      className={cn(
        "bg-foreground/10 text-foreground/80 shrink-0 rounded-full px-2 py-0.5 text-xs font-medium tabular-nums",
        className,
      )}
      {...props}
    />
  );
}
