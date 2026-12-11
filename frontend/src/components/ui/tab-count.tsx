import type { ReactNode } from "react";

/**
 * A figure on a tab: how many runs, how much spent, how many are waiting.
 *
 * Its own pill rather than a bare number, because a bare one reads as part of
 * the tab's label - "Runs 189" is a tab called Runs 189 - and its own ground
 * rather than `bg-secondary`, which is the *active* tab's background too and so
 * disappeared on whichever tab was open. Tabular figures so switching windows
 * does not shuffle the strip sideways.
 */
export function TabCount({ children }: { children: ReactNode }) {
  return (
    <span className="bg-foreground/10 text-foreground/80 ml-2 rounded-full px-2 py-0.5 text-xs font-medium tabular-nums">
      {children}
    </span>
  );
}
