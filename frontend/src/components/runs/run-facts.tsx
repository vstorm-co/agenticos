import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/** The numbers somebody opens a row of Activity to check, on one filled strip. */
export function RunFacts({
  columns,
  className,
  children,
}: {
  columns: 2 | 3;
  className?: string;
  children: ReactNode;
}) {
  return (
    <dl
      className={cn(
        "bg-muted/50 divide-foreground/[0.06] grid divide-x rounded-xl",
        columns === 3 ? "grid-cols-3" : "grid-cols-2",
        className,
      )}
    >
      {children}
    </dl>
  );
}

export function RunFact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0 space-y-0.5 px-3 py-3">
      <dt className="text-muted-foreground text-xs">{label}</dt>
      <dd className="text-foreground truncate text-sm font-medium tabular-nums">{children}</dd>
    </div>
  );
}
