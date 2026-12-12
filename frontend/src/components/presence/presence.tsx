"use client";

import { useId, type ReactNode } from "react";

import { PresenceBadge } from "@/components/agents/presence-badge";
import type { PresenceState as AgentState } from "@/lib/agent-presence-api";
import { PersonCardTrigger } from "@/components/people/person-card-trigger";
import { PresenceDot, type PresenceSurface } from "@/components/presence/presence-dot";
import { usePresenceLabel } from "@/components/presence/use-presence-label";
import { usePresence } from "@/hooks/use-presence";
import { cn } from "@/lib/utils";

type PresenceProps = { children: ReactNode; className?: string } & (
  | {
      kind: "person";
      userId: string;
      surface?: PresenceSurface;
      /** Make the face open the person's card. Not inside a control of its own, such as a menu row. */
      card?: { name: string };
    }
  | { kind: "agent"; state: AgentState; label: string }
);

/**
 * Whether somebody can be reached, drawn the same way wherever a face is (#3902).
 *
 * A person keeps their face and gets a dot at its corner: green available, dark
 * in focus, a hollow ring away, nothing offline. An agent keeps its own face and
 * the dot `PresenceBadge` gives it for what it is doing. The state also stays in
 * words for a screen reader, with the time a status ends and its line of text.
 * With `card`, clicking a person's face opens their card.
 */
export function Presence(props: PresenceProps) {
  if (props.kind === "agent") {
    return (
      <PresenceBadge state={props.state} label={props.label} className={props.className}>
        {props.children}
      </PresenceBadge>
    );
  }
  return (
    <PersonPresenceDot
      userId={props.userId}
      surface={props.surface}
      card={props.card}
      className={props.className}
    >
      {props.children}
    </PersonPresenceDot>
  );
}

function PersonPresenceDot({
  userId,
  surface,
  card,
  className,
  children,
}: {
  userId: string;
  surface?: PresenceSurface;
  card?: { name: string };
  className?: string;
  children: ReactNode;
}) {
  const presence = usePresence(userId);
  const label = usePresenceLabel(presence);
  const labelId = useId();
  const dotMark = <PresenceDot presence={presence} surface={surface} />;
  return (
    <span
      data-presence={presence?.state ?? "unknown"}
      className={cn("relative inline-flex shrink-0", className)}
    >
      {card ? (
        <PersonCardTrigger
          userId={userId}
          name={card.name}
          describedBy={label ? labelId : undefined}
        >
          {children}
          {dotMark}
        </PersonCardTrigger>
      ) : (
        <>
          {children}
          {dotMark}
        </>
      )}
      {label && (
        <span id={labelId} className="sr-only">
          {label}
        </span>
      )}
    </span>
  );
}
