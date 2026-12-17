import type { ReactNode } from "react";
import { Check } from "lucide-react";

import { cn } from "@/lib/utils";
import type { PresenceState } from "@/lib/agent-presence-api";

/**
 * What an agent is doing for the reader, drawn around its face.
 *
 * An arc in the agent's own colour turns while it thinks or works, an amber
 * ring breathes while it waits on the reader, a red ring stays once it stopped,
 * and a green tick sits on its corner while an answer waits unopened. An idle
 * agent has nothing around it; a draft that never ran is greyed. With less
 * motion asked for, the arc stands still as a full ring. `label` is the state in
 * words, for a screen reader - an idle one's "Ready" too, as a list of agents says
 * each one's state.
 */
export function PresenceRing({
  state,
  label,
  color,
  draft = false,
  children,
  className,
}: {
  state: PresenceState;
  label: string;
  /** The agent's own colour - its face's body - for the turning arc. */
  color: string;
  /** Never published: the face greyed while nothing runs. */
  draft?: boolean;
  children: ReactNode;
  className?: string;
}) {
  const quietDraft = draft && state === "idle";
  const busy = state === "thinking" || state === "working";
  return (
    <span
      data-presence={quietDraft ? "draft" : state}
      className={cn("relative inline-flex shrink-0 rounded-full p-[3px]", className)}
    >
      <span className={cn("inline-flex", quietDraft && "opacity-60 grayscale")}>{children}</span>
      {busy && (
        <>
          <span
            aria-hidden
            className="presence-track absolute inset-0 rounded-full"
            style={{ color }}
          />
          <span
            aria-hidden
            className="presence-arc absolute inset-0 rounded-full"
            style={{ color }}
          />
        </>
      )}
      {state === "waiting" && (
        <span aria-hidden className="presence-wait absolute inset-0 rounded-full" />
      )}
      {state === "stopped" && (
        <span
          aria-hidden
          className="ring-destructive absolute inset-0 rounded-full ring-2 ring-inset"
        />
      )}
      {state === "done" && (
        <span
          aria-hidden
          className="bg-success ring-sidebar-secondary absolute -right-0.5 -bottom-0.5 grid size-3.5 place-items-center rounded-full ring-2"
        >
          <Check className="size-2.5 text-white" strokeWidth={4} />
        </span>
      )}
      {label && <span className="sr-only">{label}</span>}
    </span>
  );
}
