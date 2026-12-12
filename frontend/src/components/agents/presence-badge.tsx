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
 * it stopped, and ink while an answer waits unopened; where asked, a soft green
 * for one ready and idle, and a hollow ring for a draft. Nothing turns or pulses:
 * the face stays calm and the line beside it carries the detail. `label` is the
 * state in words, for a screen reader.
 */
export function PresenceBadge({
  state,
  label,
  draft = false,
  idleDot = false,
  children,
  className,
}: {
  state: PresenceState;
  label: string;
  /** Never published: a hollow dot while nothing runs, the face greyed. */
  draft?: boolean;
  /** Draw an idle, published agent's dot too - a soft green "ready" - where a
   * list of agents should say each one's state, not only the busy ones'. */
  idleDot?: boolean;
  children: ReactNode;
  className?: string;
}) {
  const quietDraft = draft && state === "idle";
  const dot = quietDraft
    ? "bg-sidebar-secondary border-muted-foreground border-[1.5px]"
    : (DOT[state] ?? (idleDot ? "bg-success/45" : undefined));
  const spoken = state !== "idle" || draft || idleDot;
  return (
    <span
      data-presence={quietDraft ? "draft" : state}
      className={cn("relative inline-flex shrink-0", className)}
    >
      <span className={cn("inline-flex", quietDraft && "opacity-60 grayscale")}>{children}</span>
      {dot && (
        <span
          aria-hidden
          className={cn(
            "ring-sidebar-secondary absolute -right-0.5 -bottom-0.5 size-2.5 rounded-full ring-2",
            dot,
          )}
        />
      )}
      {spoken && <span className="sr-only">{label}</span>}
    </span>
  );
}
