import type { ReactNode } from "react";

import { cn } from "@/lib/utils";
import type { PresenceState } from "@/lib/agent-presence-api";

import styles from "./presence-ring.module.css";

/** The stroke of each state's ring; idle and done draw none. */
const STROKE: Partial<Record<PresenceState, string>> = {
  thinking: "stroke-success",
  working: "stroke-success",
  waiting: "stroke-warning",
  stopped: "stroke-destructive",
};

/**
 * What an agent is doing for the reader, as a ring round its face.
 *
 * A green arc turns while it thinks or works, a whole amber ring waits on the
 * reader, a red one says it stopped, and a dot says an answer waits unopened.
 * The face inside moves with it (`AgentAvatar`'s `mood`); under reduced motion
 * the face holds still and the arc becomes a whole ring, so the colour alone
 * carries it. `label` is the state in words, for a screen reader.
 */
export function PresenceRing({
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
  const stroke = STROKE[state];
  const turning = state === "thinking" || state === "working";
  return (
    <span data-presence={state} className={cn("relative inline-flex shrink-0", className)}>
      {children}
      {stroke && (
        <svg aria-hidden viewBox="0 0 36 36" className={cn(styles.ring, turning && styles.spin)}>
          <circle cx="18" cy="18" r="17" pathLength={100} className={stroke} />
        </svg>
      )}
      {state === "done" && (
        <span
          aria-hidden
          className="bg-foreground ring-sidebar-secondary absolute -right-0.5 -bottom-0.5 size-2.5 rounded-full ring-2"
        />
      )}
      {state !== "idle" && <span className="sr-only">{label}</span>}
    </span>
  );
}
