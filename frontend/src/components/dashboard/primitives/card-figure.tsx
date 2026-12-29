import type { ReactNode } from "react";

/** The one number a card leads with, and in the same breath what it counts. */
export function CardFigure({ value, children }: { value: ReactNode; children?: ReactNode }) {
  return (
    <p className="text-muted-foreground flex min-w-0 flex-wrap items-baseline gap-x-2 text-sm">
      <span className="text-foreground text-[1.375rem] leading-7 font-semibold tracking-tight">
        {value}
      </span>
      {children}
    </p>
  );
}
