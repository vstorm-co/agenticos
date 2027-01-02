import { cn } from "@/lib/utils";

export type DayTone = "good" | "mixed" | "bad" | "other" | "quiet";

export interface DayTile {
  key: string;
  tone: DayTone;
  /** The whole tile in words: which day it is and what happened. */
  said: string;
}

const TONE: Record<DayTone, string> = {
  good: "bg-success/70",
  mixed: "bg-warning/80",
  bad: "bg-destructive/80",
  other: "bg-muted-foreground/50",
  quiet: "bg-foreground/8",
};

/** A period as a row of equal tiles, one a day, the way a status page shows uptime. */
export function DayTiles({ label, days }: { label: string; days: readonly DayTile[] }) {
  return (
    <ul aria-label={label} className="flex h-8 gap-0.5 sm:gap-1">
      {days.map((day) => (
        <li
          key={day.key}
          title={day.said}
          className={cn("flex-1 rounded-[3px] transition-opacity hover:opacity-75", TONE[day.tone])}
        >
          <span className="sr-only">{day.said}</span>
        </li>
      ))}
    </ul>
  );
}
