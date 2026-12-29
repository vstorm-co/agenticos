import type { PersonPresence } from "@/lib/presence-api";
import { cn } from "@/lib/utils";

/** What the face sits on, so the dot's outline and a hollow ring match it. */
export type PresenceSurface = "background" | "card" | "popover" | "sidebar";

const SURFACE: Record<PresenceSurface, { ring: string; fill: string }> = {
  background: { ring: "ring-background", fill: "bg-background" },
  card: { ring: "ring-card", fill: "bg-card" },
  popover: { ring: "ring-popover", fill: "bg-popover" },
  sidebar: { ring: "ring-sidebar", fill: "bg-sidebar" },
};

/**
 * The dot itself, at the corner of a face inside a `relative` box (#3902): green
 * available, dark in focus, red in a meeting, a hollow ring away, nothing offline
 * or unknown.
 *
 * Hidden from a screen reader, so a caller that has no words for the state nearby
 * goes through `Presence`, which adds them.
 */
export function PresenceDot({
  presence,
  surface = "background",
  className,
}: {
  presence: PersonPresence | null;
  surface?: PresenceSurface;
  className?: string;
}) {
  const { ring, fill } = SURFACE[surface];
  const dot =
    presence?.state === "available"
      ? "bg-success"
      : presence?.state === "focus"
        ? "bg-foreground"
        : presence?.state === "meeting"
          ? "bg-destructive"
          : presence?.state === "away"
            ? cn("border-muted-foreground border-[1.5px]", fill)
            : null;
  if (!dot) return null;
  return (
    <span
      data-presence-dot
      aria-hidden
      className={cn(
        "absolute -right-px -bottom-px size-2 rounded-full ring-2",
        ring,
        dot,
        className,
      )}
    />
  );
}
