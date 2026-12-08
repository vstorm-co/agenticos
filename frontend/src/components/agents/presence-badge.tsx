import type { ReactNode } from "react";

import { cn } from "@/lib/utils";
import type { PresenceState } from "@/lib/agent-presence-api";

/** The colour of each state's dot; an idle agent has none. */
const DOT: Partial<Record<PresenceState, string>> = {
  thinking: "bg-success",
  working: "bg-success",
  waiting: "bg-warning",
  stopped: "bg-destructive",
  done: "bg-foreground",
};

/**
 * What an agent is doing for the reader, as a small dot on its face's corner.
 *
 * Green while it thinks or works, amber while it waits on the reader, red once
 * it stopped, and ink while an answer waits unopened. Nothing turns or pulses:
 * the face stays calm and the line beside it carries the detail. `label` is the
 * state in words, for a screen reader.
 */
export function PresenceBadge({
  state,
  label,
  children,
  className,
}: {
  state: PresenceState;
  label: string;
  children: ReactNode;
  className?: string;
}) {
  const dot = DOT[state];
  return (
    <span data-presence={state} className={cn("relative inline-flex shrink-0", className)}>
      {children}
      {dot && (
        <span
          aria-hidden
          className={cn(
            "ring-sidebar-secondary absolute -right-0.5 -bottom-0.5 size-2.5 rounded-full ring-2",
            dot,
          )}
        />
      )}
      {state !== "idle" && <span className="sr-only">{label}</span>}
    </span>
  );
}
