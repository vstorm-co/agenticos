"use client";

import type { ReactNode } from "react";
import { useFormatter, useTranslations } from "next-intl";

import { PresenceBadge } from "@/components/agents/presence-badge";
import type { PresenceState as AgentState } from "@/lib/agent-presence-api";
import type { PersonPresence } from "@/lib/presence-api";
import { usePresence } from "@/hooks/use-presence";
import { cn } from "@/lib/utils";

/** What the face sits on, so the dot's outline and a hollow ring match it. */
export type PresenceSurface = "background" | "card" | "popover";

const SURFACE: Record<PresenceSurface, { ring: string; fill: string }> = {
  background: { ring: "ring-background", fill: "bg-background" },
  card: { ring: "ring-card", fill: "bg-card" },
  popover: { ring: "ring-popover", fill: "bg-popover" },
};

type PresenceProps = { children: ReactNode; className?: string } & (
  | { kind: "person"; userId: string; surface?: PresenceSurface }
  | { kind: "agent"; state: AgentState; label: string }
);

/**
 * Whether somebody can be reached, drawn the same way wherever a face is (#3902).
 *
 * A person keeps their face and gets a dot at its corner: green available, dark
 * in focus, a hollow ring away, nothing offline. An agent keeps its own face and
 * the dot `PresenceBadge` gives it for what it is doing. The state also stays in
 * words for a screen reader, with the time a status ends and its line of text.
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
    <PersonPresenceDot userId={props.userId} surface={props.surface} className={props.className}>
      {props.children}
    </PersonPresenceDot>
  );
}

function PersonPresenceDot({
  userId,
  surface = "background",
  className,
  children,
}: {
  userId: string;
  surface?: PresenceSurface;
  className?: string;
  children: ReactNode;
}) {
  const presence = usePresence(userId);
  const label = usePresenceLabel(presence);
  const { ring, fill } = SURFACE[surface];
  const dot =
    presence?.state === "available"
      ? "bg-success"
      : presence?.state === "focus"
        ? "bg-foreground"
        : presence?.state === "away"
          ? cn("border-muted-foreground border-[1.5px]", fill)
          : null;
  return (
    <span
      data-presence={presence?.state ?? "unknown"}
      className={cn("relative inline-flex shrink-0", className)}
    >
      {children}
      {dot && (
        <span
          data-presence-dot
          aria-hidden
          className={cn("absolute -right-px -bottom-px size-2 rounded-full ring-2", ring, dot)}
        />
      )}
      {label && <span className="sr-only">{label}</span>}
    </span>
  );
}

/** The state in words: when a status ends, today by the clock and later by the date. */
function usePresenceLabel(presence: PersonPresence | null): string | null {
  const t = useTranslations("presence");
  const format = useFormatter();
  if (presence === null) return null;
  if (!("until" in presence)) return t(presence.state);
  const until = new Date(presence.until);
  const today = until.toDateString() === new Date().toDateString();
  const status = t(presence.state, {
    until: format.dateTime(
      until,
      today
        ? { hour: "numeric", minute: "2-digit" }
        : { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" },
    ),
  });
  return presence.text ? t("withText", { status, text: presence.text }) : status;
}
